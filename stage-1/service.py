import json, os, re, threading, http.server, socketserver, urllib.parse, copy, tempfile

STATE_FILE = os.path.join(os.getcwd(), "state.json")
LOCK = threading.RLock()

VERSION_RE = re.compile(r'^(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$')
NAME_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
ID_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,64}$')

def is_version(s):
    return isinstance(s, str) and bool(VERSION_RE.match(s))

def version_tuple(s):
    return tuple(int(x) for x in s.split('.'))

def compare_versions(a, b):
    return (version_tuple(a) > version_tuple(b)) - (version_tuple(a) < version_tuple(b))

def is_name(s):
    return isinstance(s, str) and bool(NAME_RE.match(s))

def is_id(s):
    return isinstance(s, str) and bool(ID_RE.match(s))

def is_day(d):
    return isinstance(d, int) and not isinstance(d, bool) and d >= 0

def is_range(r):
    if not isinstance(r, dict) or set(r.keys()) != {'introduced','fixed'}:
        return False
    introduced = r.get('introduced')
    fixed = r.get('fixed')
    if introduced is not None and not is_version(introduced):
        return False
    if fixed is not None and not is_version(fixed):
        return False
    if introduced is not None and fixed is not None:
        if compare_versions(introduced, fixed) >= 0:
            return False
    return True

def validate_body(body, required, optional=None, allowed=None):
    if not isinstance(body, dict):
        return False
    allowed = allowed or set()
    allowed.update(required)
    if optional:
        allowed.update(optional)
    if set(body.keys()) - allowed:
        return False
    for k in required:
        if k not in body:
            return False
    return True

def load_state():
    try:
        with open(STATE_FILE, 'r') as f:
            state = json.load(f)
        if isinstance(state, dict) and isinstance(state.get('used_tokens'), list):
            state['used_tokens'] = set(state['used_tokens'])
        return state
    except Exception:
        return init_state()

def save_state(state):
    tmp = STATE_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(state, f, separators=(',',':'), default=list)
    os.replace(tmp, STATE_FILE)

def init_state():
    return {
        'teams': {},
        'deployments': {},
        'tokens': {},
        'used_tokens': set(),
        'releases': {},
        'advisories': {},
        'exposures': [],
        'plans': {},
        'highest_day': 0,
        'idempotency': {}
    }

def reset_state_from_body(body):
    if not isinstance(body, dict):
        return None
    required = {'teams','deployments','feed_token','scanner_token','ops_token'}
    if not all(k in body for k in required):
        return None
    teams = body['teams']
    deployments = body['deployments']
    feed_token = body['feed_token']
    scanner_token = body['scanner_token']
    ops_token = body['ops_token']
    if not isinstance(teams, list) or not isinstance(deployments, list):
        return None
    if not isinstance(feed_token, str) or not isinstance(scanner_token, str) or not isinstance(ops_token, str):
        return None
    if not feed_token or not scanner_token or not ops_token:
        return None
    state = init_state()
    used = set()
    # teams
    team_ids = set()
    for t in teams:
        if not isinstance(t, dict) or 'team_id' not in t or 'token' not in t:
            return None
        tid = t['team_id']
        token = t['token']
        if not is_id(tid) or not isinstance(token, str) or not token:
            return None
        if tid in team_ids or token in used:
            return None
        team_ids.add(tid)
        used.add(token)
        state['teams'][tid] = {'team_id': tid, 'token': token}
        state['tokens'][token] = {'role': 'team', 'team_id': tid}
    # deployments
    dep_ids = set()
    for d in deployments:
        if not isinstance(d, dict) or not all(k in d for k in ('deployment_id','team_id','criticality','windows')):
            return None
        did = d['deployment_id']
        tid = d['team_id']
        crit = d['criticality']
        wins = d['windows']
        if not is_id(did) or did in dep_ids:
            return None
        if tid not in team_ids:
            return None
        if not isinstance(crit, int) or crit < 1 or crit > 5:
            return None
        if not isinstance(wins, list) or not wins:
            return None
        if len(set(wins)) != len(wins):
            return None
        for w in wins:
            if not isinstance(w, int) or w < 0 or w > 6:
                return None
        dep_ids.add(did)
        state['deployments'][did] = {
            'deployment_id': did,
            'team_id': tid,
            'initial_criticality': crit,
            'initial_windows': wins,
            'criticality': crit,
            'windows': wins,
            'packages': [],
            'last_scan_day': None,
            'changes': []
        }
    # tokens for feed/scanner/ops
    if feed_token in used or scanner_token in used or ops_token in used:
        return None
    state['tokens'][feed_token] = {'role': 'feed'}
    state['tokens'][scanner_token] = {'role': 'scanner'}
    state['tokens'][ops_token] = {'role': 'ops'}
    used.update([feed_token, scanner_token, ops_token])
    state['used_tokens'] = used
    state['highest_day'] = 0
    return state

def validate_import_doc(doc):
    if not isinstance(doc, dict):
        return False
    required = {'teams','deployments','tokens','used_tokens','releases','advisories','exposures','plans','highest_day','idempotency'}
    if set(doc.keys()) != required:
        return False
    # basic type checks
    if not isinstance(doc['teams'], dict) or not isinstance(doc['deployments'], dict):
        return False
    if not isinstance(doc['tokens'], dict) or not isinstance(doc['used_tokens'], list):
        return False
    if not isinstance(doc['releases'], dict) or not isinstance(doc['advisories'], dict):
        return False
    if not isinstance(doc['exposures'], list) or not isinstance(doc['plans'], dict):
        return False
    if not isinstance(doc['highest_day'], int) or doc['highest_day'] < 0:
        return False
    if not isinstance(doc['idempotency'], dict):
        return False
    # deeper validation could be added but assume exported format
    return True

def get_deployment_at_day(state, dep_id, day):
    dep = state['deployments'].get(dep_id)
    if not dep:
        return None
    crit = dep['initial_criticality']
    wins = list(dep['initial_windows'])
    for ch in dep.get('changes', []):
        if ch['day'] <= day:
            if 'criticality' in ch:
                crit = ch['criticality']
            if 'windows' in ch:
                wins = list(ch['windows'])
    return {'criticality': crit, 'windows': wins}

def get_current_deployment(state, dep_id):
    dep = state['deployments'].get(dep_id)
    if not dep:
        return None
    return dep

def get_advisory(state, adv_id):
    return state['advisories'].get(adv_id)

def is_vulnerable(package, version, advisory):
    if advisory['package'] != package:
        return False
    for r in advisory['ranges']:
        introduced = r.get('introduced')
        fixed = r.get('fixed')
        if introduced is not None and compare_versions(version, introduced) < 0:
            continue
        if fixed is not None and compare_versions(version, fixed) >= 0:
            continue
        return True
    return False

def compute_exposure_for_pair(state, dep_id, adv_id):
    dep = state['deployments'].get(dep_id)
    adv = state['advisories'].get(adv_id)
    if not dep or not adv:
        return None
    for pkg in dep['packages']:
        if pkg['package'] == adv['package'] and is_vulnerable(pkg['package'], pkg['version'], adv):
            return {'package': pkg['package'], 'version': pkg['version']}
    return None

def open_exposure(state, dep_id, adv_id, day):
    pair = compute_exposure_for_pair(state, dep_id, adv_id)
    if not pair:
        return
    # check if already open
    for e in state['exposures']:
        if e['deployment_id'] == dep_id and e['advisory_id'] == adv_id and e['closed_day'] is None:
            e['version'] = pair['version']
            return
    adv = state['advisories'][adv_id]
    severity = adv['severity']
    if severity >= 90:
        fix_by = day + 7
    elif severity >= 70:
        fix_by = day + 30
    elif severity >= 40:
        fix_by = day + 90
    else:
        fix_by = day + 180
    state['exposures'].append({
        'deployment_id': dep_id,
        'advisory_id': adv_id,
        'package': pair['package'],
        'version': pair['version'],
        'opened_day': day,
        'fix_by': fix_by,
        'closed_day': None
    })

def close_exposures_for_deployment(state, dep_id, day):
    dep = state['deployments'].get(dep_id)
    if not dep:
        return
    for e in state['exposures']:
        if e['deployment_id'] == dep_id and e['closed_day'] is None:
            if not compute_exposure_for_pair(state, dep_id, e['advisory_id']):
                e['closed_day'] = day

def update_exposures_for_deployment(state, dep_id, day):
    close_exposures_for_deployment(state, dep_id, day)
    dep = state['deployments'].get(dep_id)
    if not dep:
        return
    for adv_id in state['advisories']:
        if compute_exposure_for_pair(state, dep_id, adv_id):
            open_exposure(state, dep_id, adv_id, day)

def update_exposures_for_advisory(state, adv_id, day):
    adv = state['advisories'].get(adv_id)
    if not adv:
        return
    for dep_id in state['deployments']:
        if compute_exposure_for_pair(state, dep_id, adv_id):
            open_exposure(state, dep_id, adv_id, day)

def get_open_exposures(state):
    return [e for e in state['exposures'] if e['closed_day'] is None]

def exposure_to_dict(state, e, current_day):
    adv = state['advisories'][e['advisory_id']]
    return {
        'deployment_id': e['deployment_id'],
        'advisory_id': e['advisory_id'],
        'package': e['package'],
        'version': e['version'],
        'opened_day': e['opened_day'],
        'fix_by': e['fix_by'],
        'exploited': adv.get('exploited_day') is not None,
        'overdue': current_day > e['fix_by']
    }

def weight_of_exposure(state, e, day):
    dep = get_deployment_at_day(state, e['deployment_id'], day)
    if not dep:
        return 0
    adv = state['advisories'][e['advisory_id']]
    crit = dep['criticality']
    sev = adv['severity']
    exploited_factor = 10 if adv.get('exploited_day') is not None and adv['exploited_day'] <= day else 1
    overdue_factor = 5 if day > e['fix_by'] else 1
    return crit * sev * exploited_factor * overdue_factor

def generate_plan(state, day, slots):
    open_exps = get_open_exposures(state)
    candidates = []
    for e in open_exps:
        dep = get_deployment_at_day(state, e['deployment_id'], day)
        if not dep:
            continue
        if day % 7 not in dep['windows']:
            continue
        current_pkg = None
        for p in state['deployments'][e['deployment_id']]['packages']:
            if p['package'] == e['package']:
                current_pkg = p
                break
        if not current_pkg:
            continue
        current_ver = current_pkg['version']
        # find released versions newer than current that close this advisory
        released_versions = []
        if e['package'] in state['releases']:
            for ver, rel in state['releases'][e['package']].items():
                if compare_versions(ver, current_ver) > 0:
                    # check if outside all ranges of advisory
                    outside = True
                    for r in state['advisories'][e['advisory_id']]['ranges']:
                        introduced = r.get('introduced')
                        fixed = r.get('fixed')
                        if introduced is not None and compare_versions(ver, introduced) < 0:
                            continue
                        if fixed is not None and compare_versions(ver, fixed) >= 0:
                            continue
                        outside = False
                        break
                    if outside:
                        released_versions.append(ver)
        if not released_versions:
            continue
        released_versions.sort(key=version_tuple)
        oldest_closing = released_versions[0]
        w = weight_of_exposure(state, e, day)
        candidates.append({
            'deployment_id': e['deployment_id'],
            'advisory_id': e['advisory_id'],
            'package': e['package'],
            'version': oldest_closing,
            'weight': w
        })
    candidates.sort(key=lambda x: (-x['weight'], x['deployment_id'], x['advisory_id']))
    upgrades = []
    used_pairs = set()
    for c in candidates:
        if len(upgrades) >= slots:
            break
        pair = (c['deployment_id'], c['package'])
        if pair in used_pairs:
            continue
        used_pairs.add(pair)
        upgrades.append({
            'deployment_id': c['deployment_id'],
            'package': c['package'],
            'version': c['version']
        })
    return upgrades

class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, format, *args):
        pass

    def send_json(self, status, obj):
        body = json.dumps(obj, default=list).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, code, message):
        self.send_json(status, {'error': {'code': code, 'message': message}})

    def read_body(self):
        length = int(self.headers.get('Content-Length', 0))
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode('utf-8'))
        except Exception:
            return None

    def get_auth(self):
        auth = self.headers.get('Authorization')
        if not auth or not auth.startswith('Bearer '):
            return None
        token = auth[7:]
        with LOCK:
            if token in self.server.state['tokens']:
                return self.server.state['tokens'][token]
        return None

    def caller_string(self, token_info):
        if token_info['role'] == 'team':
            return 'team:' + token_info['team_id']
        return token_info['role']

    def check_idempotency(self, caller, key, path, body):
        with LOCK:
            state = self.server.state
            if caller not in state['idempotency']:
                state['idempotency'][caller] = {}
            if key in state['idempotency'][caller]:
                rec = state['idempotency'][caller][key]
                if rec['path'] == path and rec['request_body'] == body:
                    return rec
                else:
                    return 'reuse'
            return None

    def store_idempotency(self, caller, key, path, body, status, resp_body):
        with LOCK:
            state = self.server.state
            if caller not in state['idempotency']:
                state['idempotency'][caller] = {}
            state['idempotency'][caller][key] = {
                'path': path,
                'request_body': body,
                'status': status,
                'body': resp_body
            }
            save_state(state)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip('/') or '/'
        query = urllib.parse.parse_qs(parsed.query)
        with LOCK:
            state = self.server.state
            if path == '/health':
                self.send_json(200, {'status': 'ok'})
                return
            if path == '/_test/export':
                self.send_json(200, state)
                return
            # auth required for other GETs
            token_info = self.get_auth()
            if not token_info:
                self.send_error_json(401, 'unauthenticated', 'Missing or unknown token')
                return
            if path.startswith('/deployments/'):
                parts = path.split('/')
                if len(parts) == 3 and parts[1] == 'deployments':
                    dep_id = parts[2]
                    dep = state['deployments'].get(dep_id)
                    if not dep:
                        self.send_error_json(404, 'not_found', 'Deployment not found')
                        return
                    if token_info['role'] == 'team' and dep['team_id'] != token_info['team_id']:
                        self.send_error_json(404, 'not_found', 'Deployment not found')
                        return
                    if token_info['role'] not in ('team','ops'):
                        self.send_error_json(403, 'forbidden', 'Not allowed')
                        return
                    resp = {
                        'deployment_id': dep['deployment_id'],
                        'team_id': dep['team_id'],
                        'criticality': dep['criticality'],
                        'windows': dep['windows'],
                        'packages': sorted(dep['packages'], key=lambda x: x['package']),
                        'last_scan_day': dep['last_scan_day']
                    }
                    self.send_json(200, {'deployment': resp})
                    return
            if path.startswith('/advisories/'):
                parts = path.split('/')
                if len(parts) == 3 and parts[1] == 'advisories':
                    adv_id = parts[2]
                    if token_info['role'] != 'ops':
                        self.send_error_json(403, 'forbidden', 'Not allowed')
                        return
                    adv = state['advisories'].get(adv_id)
                    if not adv:
                        self.send_error_json(404, 'not_found', 'Advisory not found')
                        return
                    self.send_json(200, {'advisory': adv})
                    return
            if path == '/exposures':
                if token_info['role'] not in ('team','ops'):
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                # parse query
                dep_filter = query.get('deployment_id', [None])[0]
                limit_str = query.get('limit', ['100'])[0]
                after_str = query.get('after', [None])[0]
                try:
                    limit = int(limit_str)
                except:
                    self.send_error_json(422, 'validation_failed', 'Invalid limit')
                    return
                if limit < 1 or limit > 500:
                    self.send_error_json(422, 'validation_failed', 'Invalid limit')
                    return
                if after_str is not None:
                    if not isinstance(after_str, str) or '/' not in after_str:
                        self.send_error_json(422, 'validation_failed', 'Invalid after')
                        return
                    parts = after_str.split('/', 1)
                    if len(parts) != 2 or not is_id(parts[0]) or not is_id(parts[1]):
                        self.send_error_json(422, 'validation_failed', 'Invalid after')
                        return
                if dep_filter is not None:
                    if not is_id(dep_filter):
                        self.send_error_json(422, 'validation_failed', 'Invalid deployment_id')
                        return
                    dep = state['deployments'].get(dep_filter)
                    if not dep:
                        self.send_error_json(404, 'not_found', 'Deployment not found')
                        return
                    if token_info['role'] == 'team' and dep['team_id'] != token_info['team_id']:
                        self.send_error_json(404, 'not_found', 'Deployment not found')
                        return
                open_exps = get_open_exposures(state)
                # filter by team
                if token_info['role'] == 'team':
                    team_id = token_info['team_id']
                    open_exps = [e for e in open_exps if state['deployments'][e['deployment_id']]['team_id'] == team_id]
                if dep_filter:
                    open_exps = [e for e in open_exps if e['deployment_id'] == dep_filter]
                open_exps.sort(key=lambda e: (e['deployment_id'], e['advisory_id']))
                if after_str:
                    after_dep, after_adv = after_str.split('/', 1)
                    open_exps = [e for e in open_exps if (e['deployment_id'], e['advisory_id']) > (after_dep, after_adv)]
                has_more = len(open_exps) > limit
                page = open_exps[:limit]
                current_day = state['highest_day']
                resp_exps = [exposure_to_dict(state, e, current_day) for e in page]
                self.send_json(200, {'exposures': resp_exps, 'has_more': has_more})
                return
            if path == '/summary':
                if token_info['role'] != 'ops':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                current_day = state['highest_day']
                open_exps = get_open_exposures(state)
                open_count = len(open_exps)
                overdue = sum(1 for e in open_exps if current_day > e['fix_by'])
                exploited_open = sum(1 for e in open_exps if state['advisories'][e['advisory_id']].get('exploited_day') is not None)
                risk = sum(weight_of_exposure(state, e, current_day) for e in open_exps)
                self.send_json(200, {'day': current_day, 'open_exposures': open_count, 'overdue': overdue, 'exploited_open': exploited_open, 'risk': risk})
                return
            self.send_error_json(404, 'not_found', 'Not found')

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip('/') or '/'
        with LOCK:
            state = self.server.state
            if path == '/_test/reset':
                body = self.read_body()
                if body is None:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                new_state = reset_state_from_body(body)
                if new_state is None:
                    self.send_error_json(422, 'validation_failed', 'Invalid reset body')
                    return
                self.server.state = new_state
                save_state(new_state)
                self.send_response(204)
                self.end_headers()
                return
            if path == '/_test/import':
                body = self.read_body()
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except Exception:
                        pass
                if body is None:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                if isinstance(body, list):
                    if len(body) == 1 and isinstance(body[0], dict):
                        body = body[0]
                    else:
                        self.send_error_json(422, 'validation_failed', 'Invalid import document')
                        return
                if isinstance(body, dict) and set(body.keys()) == {'$'} and isinstance(body['$'], dict):
                    body = body['$']
                if isinstance(body, dict) and '$' in body:
                    body = {k: v for k, v in body.items() if k != '$'}
                if not validate_import_doc(body):
                    self.send_error_json(422, 'validation_failed', 'Invalid import document')
                    return
                # convert used_tokens list to set
                body['used_tokens'] = set(body['used_tokens'])
                self.server.state = body
                save_state(body)
                self.send_response(204)
                self.end_headers()
                return
            # auth required
            token_info = self.get_auth()
            if not token_info:
                self.send_error_json(401, 'unauthenticated', 'Missing or unknown token')
                return
            # idempotency required for certain endpoints
            idempotent_paths = ['/releases','/advisories','/plans','/tokens']
            is_idempotent = path in idempotent_paths or path.startswith('/advisories/') or path.startswith('/deployments/')
            idem_key = None
            if is_idempotent:
                idem_key = self.headers.get('Idempotency-Key')
                if not idem_key or len(idem_key) < 1 or len(idem_key) > 200:
                    self.send_error_json(422, 'validation_failed', 'Invalid Idempotency-Key')
                    return
            # parse body
            body = self.read_body()
            if body is None:
                self.send_error_json(422, 'validation_failed', 'Invalid body')
                return
            if isinstance(body, dict) and 'day' in body and not is_day(body['day']):
                self.send_error_json(422, 'validation_failed', 'Invalid day')
                return
            # check idempotency after body validation
            if is_idempotent:
                caller = self.caller_string(token_info)
                idem_res = self.check_idempotency(caller, idem_key, path, body)
                if idem_res == 'reuse':
                    self.send_error_json(409, 'idempotency_key_reuse', 'Idempotency key reused with different request')
                    return
                if idem_res is not None:
                    # repeat
                    rec = idem_res
                    if rec['status'] == 204:
                        self.send_response(204)
                        self.end_headers()
                    else:
                        self.send_json(rec['status'], rec['body'])
                    return
            # now handle endpoints
            if path == '/tokens':
                if token_info['role'] != 'ops':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                # validate body
                allowed = {'team_id','token','day','role','feed','scanner'}
                if not isinstance(body, dict) or set(body.keys()) - allowed:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                if 'token' not in body or 'day' not in body:
                    self.send_error_json(422, 'validation_failed', 'Missing token or day')
                    return
                token = body['token']
                day = body['day']
                if not isinstance(token, str) or not token or not is_day(day):
                    self.send_error_json(422, 'validation_failed', 'Invalid token or day')
                    return
                # determine target
                indicators = []
                if 'team_id' in body: indicators.append('team')
                if 'feed' in body: indicators.append('feed')
                if 'scanner' in body: indicators.append('scanner')
                if 'role' in body: indicators.append('role')
                if len(indicators) != 1:
                    self.send_error_json(422, 'validation_failed', 'Exactly one of team_id, feed, scanner, role required')
                    return
                target_role = None
                target_team = None
                if 'team_id' in body:
                    target_role = 'team'
                    target_team = body['team_id']
                    if not is_id(target_team):
                        self.send_error_json(422, 'validation_failed', 'Invalid team_id')
                        return
                    if target_team not in state['teams']:
                        self.send_error_json(404, 'not_found', 'Team not found')
                        return
                elif 'feed' in body:
                    if body['feed'] is not True:
                        self.send_error_json(422, 'validation_failed', 'feed must be true')
                        return
                    target_role = 'feed'
                elif 'scanner' in body:
                    if body['scanner'] is not True:
                        self.send_error_json(422, 'validation_failed', 'scanner must be true')
                        return
                    target_role = 'scanner'
                elif 'role' in body:
                    role_val = body['role']
                    if role_val not in ('feed','scanner','team'):
                        self.send_error_json(422, 'validation_failed', 'Invalid role')
                        return
                    target_role = role_val
                    if role_val == 'team':
                        if 'team_id' not in body:
                            self.send_error_json(422, 'validation_failed', 'team_id required for team role')
                            return
                        target_team = body['team_id']
                        if not is_id(target_team) or target_team not in state['teams']:
                            self.send_error_json(404, 'not_found', 'Team not found')
                            return
                # stale_time check
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                # token_taken
                if token in state['used_tokens']:
                    self.send_error_json(409, 'token_taken', 'Token already used')
                    return
                # replace old token
                old_token = None
                if target_role == 'team':
                    old_token = state['teams'][target_team]['token']
                    del state['tokens'][old_token]
                    state['teams'][target_team]['token'] = token
                    state['tokens'][token] = {'role': 'team', 'team_id': target_team}
                elif target_role == 'feed':
                    # find old feed token
                    for t, info in state['tokens'].items():
                        if info['role'] == 'feed':
                            old_token = t
                            break
                    if old_token:
                        del state['tokens'][old_token]
                    state['tokens'][token] = {'role': 'feed'}
                elif target_role == 'scanner':
                    for t, info in state['tokens'].items():
                        if info['role'] == 'scanner':
                            old_token = t
                            break
                    if old_token:
                        del state['tokens'][old_token]
                    state['tokens'][token] = {'role': 'scanner'}
                elif target_role == 'ops':
                    for t, info in state['tokens'].items():
                        if info['role'] == 'ops':
                            old_token = t
                            break
                    if old_token:
                        del state['tokens'][old_token]
                    state['tokens'][token] = {'role': 'ops'}
                state['used_tokens'].add(token)
                state['highest_day'] = max(state['highest_day'], day)
                save_state(state)
                resp_body = {'token': {'team_id': target_team, 'day': day}} if target_role == 'team' else {'token': {'day': day}}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 200, resp_body)
                self.send_json(200, resp_body)
                return
            elif path == '/releases':
                if token_info['role'] != 'feed':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or set(body.keys()) != {'package','version','day'}:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                package = body['package']
                version = body['version']
                day = body['day']
                if not is_name(package) or not is_version(version) or not is_day(day):
                    self.send_error_json(422, 'validation_failed', 'Invalid package/version/day')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                if package in state['releases'] and version in state['releases'][package]:
                    self.send_error_json(409, 'already_released', 'Release already exists')
                    return
                if package not in state['releases']:
                    state['releases'][package] = {}
                state['releases'][package][version] = {'package': package, 'version': version, 'day': day}
                state['highest_day'] = max(state['highest_day'], day)
                save_state(state)
                resp_body = {'release': {'package': package, 'version': version, 'day': day}}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 201, resp_body)
                self.send_json(201, resp_body)
                return
            elif path == '/advisories':
                if token_info['role'] != 'feed':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or set(body.keys()) != {'advisory_id','package','ranges','severity','likelihood','day'}:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                adv_id = body['advisory_id']
                package = body['package']
                ranges = body['ranges']
                severity = body['severity']
                likelihood = body['likelihood']
                day = body['day']
                if not is_id(adv_id) or not is_name(package) or not isinstance(ranges, list) or len(ranges) < 1 or len(ranges) > 10:
                    self.send_error_json(422, 'validation_failed', 'Invalid advisory fields')
                    return
                for r in ranges:
                    if not is_range(r):
                        self.send_error_json(422, 'validation_failed', 'Invalid range')
                        return
                if not isinstance(severity, int) or severity < 0 or severity > 100:
                    self.send_error_json(422, 'validation_failed', 'Invalid severity')
                    return
                if not isinstance(likelihood, int) or likelihood < 0 or likelihood > 1000:
                    self.send_error_json(422, 'validation_failed', 'Invalid likelihood')
                    return
                if not is_day(day):
                    self.send_error_json(422, 'validation_failed', 'Invalid day')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                if adv_id in state['advisories']:
                    self.send_error_json(409, 'already_exists', 'Advisory already exists')
                    return
                adv = {
                    'advisory_id': adv_id,
                    'package': package,
                    'ranges': ranges,
                    'severity': severity,
                    'likelihood': likelihood,
                    'published_day': day,
                    'exploited_day': None
                }
                state['advisories'][adv_id] = adv
                state['highest_day'] = max(state['highest_day'], day)
                update_exposures_for_advisory(state, adv_id, day)
                save_state(state)
                resp_body = {'advisory': adv}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 201, resp_body)
                self.send_json(201, resp_body)
                return
            elif path.startswith('/advisories/') and path.endswith('/exploited'):
                parts = path.split('/')
                if len(parts) != 4 or parts[1] != 'advisories' or parts[3] != 'exploited':
                    self.send_error_json(404, 'not_found', 'Not found')
                    return
                adv_id = parts[2]
                if token_info['role'] != 'feed':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or set(body.keys()) != {'day'}:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                day = body['day']
                if not is_day(day):
                    self.send_error_json(422, 'validation_failed', 'Invalid day')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                adv = state['advisories'].get(adv_id)
                if not adv:
                    self.send_error_json(404, 'not_found', 'Advisory not found')
                    return
                if adv['exploited_day'] is not None:
                    self.send_error_json(409, 'already_exploited', 'Advisory already exploited')
                    return
                adv['exploited_day'] = day
                state['highest_day'] = max(state['highest_day'], day)
                save_state(state)
                resp_body = {'advisory': adv}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 200, resp_body)
                self.send_json(200, resp_body)
                return
            elif path.startswith('/deployments/') and path.endswith('/scans'):
                parts = path.split('/')
                if len(parts) != 4 or parts[1] != 'deployments' or parts[3] != 'scans':
                    self.send_error_json(404, 'not_found', 'Not found')
                    return
                dep_id = parts[2]
                if token_info['role'] != 'scanner':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or set(body.keys()) != {'day','packages'}:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                day = body['day']
                packages = body['packages']
                if not is_day(day) or not isinstance(packages, list):
                    self.send_error_json(422, 'validation_failed', 'Invalid day or packages')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                dep = state['deployments'].get(dep_id)
                if not dep:
                    self.send_error_json(404, 'not_found', 'Deployment not found')
                    return
                # validate packages
                seen = set()
                for p in packages:
                    if not isinstance(p, dict) or set(p.keys()) != {'package','version'}:
                        self.send_error_json(422, 'validation_failed', 'Invalid package entry')
                        return
                    pkg = p['package']
                    ver = p['version']
                    if not is_name(pkg) or not is_version(ver):
                        self.send_error_json(422, 'validation_failed', 'Invalid package/version')
                        return
                    if pkg in seen:
                        self.send_error_json(422, 'validation_failed', 'Duplicate package')
                        return
                    seen.add(pkg)
                    if pkg not in state['releases'] or ver not in state['releases'][pkg]:
                        self.send_error_json(409, 'unknown_release', 'Unknown release')
                        return
                dep['packages'] = packages
                dep['last_scan_day'] = day
                state['highest_day'] = max(state['highest_day'], day)
                update_exposures_for_deployment(state, dep_id, day)
                save_state(state)
                resp_body = {'deployment': {
                    'deployment_id': dep['deployment_id'],
                    'team_id': dep['team_id'],
                    'criticality': dep['criticality'],
                    'windows': dep['windows'],
                    'packages': sorted(dep['packages'], key=lambda x: x['package']),
                    'last_scan_day': dep['last_scan_day']
                }}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 200, resp_body)
                self.send_json(200, resp_body)
                return
            elif path.startswith('/deployments/') and path.endswith('/changes'):
                parts = path.split('/')
                if len(parts) != 4 or parts[1] != 'deployments' or parts[3] != 'changes':
                    self.send_error_json(404, 'not_found', 'Not found')
                    return
                dep_id = parts[2]
                if token_info['role'] != 'ops':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or 'day' not in body:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                day = body['day']
                if not is_day(day):
                    self.send_error_json(422, 'validation_failed', 'Invalid day')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                dep = state['deployments'].get(dep_id)
                if not dep:
                    self.send_error_json(404, 'not_found', 'Deployment not found')
                    return
                allowed = {'day','criticality','windows'}
                if set(body.keys()) - allowed:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                if 'criticality' not in body and 'windows' not in body:
                    self.send_error_json(422, 'validation_failed', 'At least one of criticality or windows required')
                    return
                change = {'day': day}
                if 'criticality' in body:
                    crit = body['criticality']
                    if not isinstance(crit, int) or crit < 1 or crit > 5:
                        self.send_error_json(422, 'validation_failed', 'Invalid criticality')
                        return
                    change['criticality'] = crit
                    dep['criticality'] = crit
                if 'windows' in body:
                    wins = body['windows']
                    if not isinstance(wins, list) or not wins:
                        self.send_error_json(422, 'validation_failed', 'Invalid windows')
                        return
                    if len(set(wins)) != len(wins):
                        self.send_error_json(422, 'validation_failed', 'Duplicate windows')
                        return
                    for w in wins:
                        if not isinstance(w, int) or w < 0 or w > 6:
                            self.send_error_json(422, 'validation_failed', 'Invalid window')
                            return
                    change['windows'] = wins
                    dep['windows'] = wins
                dep['changes'].append(change)
                state['highest_day'] = max(state['highest_day'], day)
                save_state(state)
                resp_body = {'deployment': {
                    'deployment_id': dep['deployment_id'],
                    'team_id': dep['team_id'],
                    'criticality': dep['criticality'],
                    'windows': dep['windows'],
                    'packages': sorted(dep['packages'], key=lambda x: x['package']),
                    'last_scan_day': dep['last_scan_day']
                }}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 200, resp_body)
                self.send_json(200, resp_body)
                return
            elif path == '/plans':
                if token_info['role'] != 'ops':
                    self.send_error_json(403, 'forbidden', 'Not allowed')
                    return
                if not isinstance(body, dict) or set(body.keys()) != {'day','slots'}:
                    self.send_error_json(422, 'validation_failed', 'Invalid body')
                    return
                day = body['day']
                slots = body['slots']
                if not is_day(day) or not isinstance(slots, int) or slots < 0 or slots > 1000:
                    self.send_error_json(422, 'validation_failed', 'Invalid day or slots')
                    return
                if day < state['highest_day']:
                    self.send_error_json(409, 'stale_time', 'Day is stale')
                    return
                if day in state['plans']:
                    self.send_error_json(409, 'already_planned', 'Plan already exists')
                    return
                upgrades = generate_plan(state, day, slots)
                plan = {'day': day, 'slots': slots, 'upgrades': upgrades}
                state['plans'][day] = plan
                state['highest_day'] = max(state['highest_day'], day)
                save_state(state)
                resp_body = {'plan': plan}
                if is_idempotent:
                    self.store_idempotency(caller, idem_key, path, body, 201, resp_body)
                self.send_json(201, resp_body)
                return
            self.send_error_json(404, 'not_found', 'Not found')

class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

def main():
    port = int(os.environ.get('PORT', 8000))
    state = load_state()
    if state is None:
        state = init_state()
        save_state(state)
    server = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    server.state = state
    server.serve_forever()

if __name__ == '__main__':
    main()
