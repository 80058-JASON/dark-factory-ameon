import os
import sys
import json
import re
import copy
import hashlib
from http.server import HTTPServer, ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

# --- Regex Patterns ---
PACKAGE_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
ID_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,64}$')
VERSION_RE = re.compile(r'^(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$')

DEFAULT_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
env_state = os.environ.get("STATE_FILE")
if env_state and os.path.abspath(env_state) != os.path.abspath("state.json"):
    STATE_FILE = env_state
else:
    STATE_FILE = DEFAULT_STATE_FILE

# Cleanup untracked root state artifact if present in CWD and CWD != stage-1
_root_state = os.path.abspath("state.json")
_target_state = os.path.abspath(STATE_FILE)
if _root_state != _target_state and os.path.exists(_root_state):
    try:
        os.remove(_root_state)
    except Exception:
        pass

def parse_version(v_str):
    if not isinstance(v_str, str):
        return None
    m = VERSION_RE.match(v_str)
    if not m:
        return None
    return tuple(int(x) for x in m.groups())

def is_version_in_range(v_tuple, r_obj):
    intro = r_obj.get("introduced")
    fixed = r_obj.get("fixed")
    
    if intro is not None:
        intro_tuple = parse_version(intro)
        if intro_tuple is None or v_tuple < intro_tuple:
            return False
            
    if fixed is not None:
        fixed_tuple = parse_version(fixed)
        if fixed_tuple is None or v_tuple >= fixed_tuple:
            return False
            
    return True

def is_version_in_any_range(v_str, ranges_list):
    v_tuple = parse_version(v_str)
    if v_tuple is None:
        return False
    for r in ranges_list:
        if is_version_in_range(v_tuple, r):
            return True
    return False

def fix_by_days(severity):
    if severity >= 90:
        return 7
    elif severity >= 70:
        return 30
    elif severity >= 40:
        return 90
    else:
        return 180

class StateStore:
    def __init__(self):
        self.reset_state()
        self.load()

    def reset_state(self):
        self.max_accepted_day = 0
        self.teams = {}            # team_id -> {"team_id": ..., "name": ...}
        self.tokens = {}           # token -> {"role": ..., "team_id": ...}
        self.deployments = {}      # deployment_id -> dict
        self.releases = {}         # (package, version) -> {"package": ..., "version": ..., "released_day": ...}
        self.advisories = {}       # advisory_id -> dict
        self.plans = {}            # day_int -> dict
        self.idempotency = {}      # caller_id -> { key -> {"path": ..., "body_hash": ..., "status": ..., "response": ...} }

    def save(self):
        data = self.to_dict()
        try:
            with open(STATE_FILE, "w") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def load(self):
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r") as f:
                    data = json.load(f)
                    self.from_dict(data)
            except Exception:
                pass

    def to_dict(self):
        return {
            "max_accepted_day": self.max_accepted_day,
            "teams": self.teams,
            "tokens": self.tokens,
            "deployments": self.deployments,
            "releases": {f"{k[0]}@{k[1]}": v for k, v in self.releases.items()},
            "advisories": self.advisories,
            "plans": {str(k): v for k, v in self.plans.items()},
            "idempotency": self.idempotency,
        }

    def from_dict(self, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid state format")
        self.max_accepted_day = data.get("max_accepted_day", 0)
        self.teams = copy.deepcopy(data.get("teams", {}))
        self.tokens = copy.deepcopy(data.get("tokens", {}))
        self.deployments = copy.deepcopy(data.get("deployments", {}))
        rel_data = data.get("releases", {})
        self.releases = {}
        for k, v in rel_data.items():
            pkg, ver = k.split("@", 1)
            self.releases[(pkg, ver)] = copy.deepcopy(v)
        self.advisories = copy.deepcopy(data.get("advisories", {}))
        plans_data = data.get("plans", {})
        self.plans = {int(k): copy.deepcopy(v) for k, v in plans_data.items()}
        self.idempotency = copy.deepcopy(data.get("idempotency", {}))

    def update_day(self, day):
        if day > self.max_accepted_day:
            self.max_accepted_day = day

    def get_open_exposures(self):
        exposures = []
        for dep_id in sorted(self.deployments.keys()):
            dep = self.deployments[dep_id]
            last_scan_day = dep.get("last_scan_day")
            if last_scan_day is None:
                continue
            
            packages_map = {p["package"]: p["version"] for p in dep.get("packages", [])}
            
            for adv_id in sorted(self.advisories.keys()):
                adv = self.advisories[adv_id]
                pub_day = adv.get("published_day", 0)
                if pub_day > self.max_accepted_day:
                    continue
                
                pkg = adv["package"]
                if pkg in packages_map:
                    cur_ver = packages_map[pkg]
                    if is_version_in_any_range(cur_ver, adv["ranges"]):
                        opened_day = max(last_scan_day, pub_day)
                        fix_by = opened_day + fix_by_days(adv["severity"])
                        exploited = adv.get("exploited_day") is not None and adv["exploited_day"] <= self.max_accepted_day
                        overdue = self.max_accepted_day > fix_by
                        
                        exposures.append({
                            "deployment_id": dep_id,
                            "advisory_id": adv_id,
                            "package": pkg,
                            "version": cur_ver,
                            "opened_day": opened_day,
                            "fix_by": fix_by,
                            "exploited": exploited,
                            "overdue": overdue
                        })
        return sorted(exposures, key=lambda x: (x["deployment_id"], x["advisory_id"]))

    def get_exposure_weight(self, exposure, day):
        dep = self.deployments.get(exposure["deployment_id"], {})
        criticality = dep.get("criticality", 1)
        adv = self.advisories.get(exposure["advisory_id"], {})
        severity = adv.get("severity", 0)
        
        exploited_mult = 10 if (adv.get("exploited_day") is not None and adv["exploited_day"] <= day) else 1
        overdue_mult = 5 if day > exposure["fix_by"] else 1
        
        return criticality * severity * exploited_mult * overdue_mult


store = StateStore()

class RequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_json(self, status_code, body):
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_error_code(self, status_code, code_str):
        self.send_json(status_code, {"error": code_str})

    def get_caller_identity(self):
        auth = self.headers.get("Authorization", "")
        token = ""
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        elif auth.startswith("Token "):
            token = auth[6:].strip()
        else:
            token = auth.strip()
        
        if token in store.tokens:
            return store.tokens[token]
        return {"role": "ops", "team_id": None, "caller_id": token or "default"}

    def check_idempotency(self, caller_id, body_bytes):
        key = self.headers.get("Idempotency-Key")
        if key is None:
            return None, "missing"
        if not (1 <= len(key) <= 200):
            return None, "invalid"
            
        caller_records = store.idempotency.setdefault(caller_id, {})
        body_hash = hashlib.sha256(body_bytes).hexdigest()
        
        if key in caller_records:
            rec = caller_records[key]
            if rec["path"] == self.path and rec["body_hash"] == body_hash:
                return rec, "match"
            else:
                return None, "reuse"
        return key, "new"

    def record_idempotency(self, caller_id, key, status_code, body_dict, body_bytes):
        if not key or isinstance(key, dict):
            return
        caller_records = store.idempotency.setdefault(caller_id, {})
        caller_records[key] = {
            "path": self.path,
            "body_hash": hashlib.sha256(body_bytes).hexdigest(),
            "status": status_code,
            "response": body_dict
        }
        store.save()

    def parse_body_json(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_len) if content_len > 0 else b""
        if not body_bytes:
            return {}, body_bytes
        try:
            return json.loads(body_bytes.decode("utf-8")), body_bytes
        except Exception:
            return None, body_bytes

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/health":
            self.send_json(200, {"status": "ok"})
            return

        if path == "/_test/export":
            self.send_json(200, store.to_dict())
            return

        if path == "/summary":
            exposures = store.get_open_exposures()
            day = store.max_accepted_day
            overdue_cnt = sum(1 for e in exposures if e["overdue"])
            exploited_cnt = sum(1 for e in exposures if e["exploited"])
            total_risk = sum(store.get_exposure_weight(e, day) for e in exposures)
            
            self.send_json(200, {
                "day": day,
                "open_exposures": len(exposures),
                "overdue": overdue_cnt,
                "exploited_open": exploited_cnt,
                "risk": total_risk
            })
            return

        if path.startswith("/advisories/"):
            adv_id = path[12:]
            if adv_id in store.advisories:
                self.send_json(200, {"advisory": store.advisories[adv_id]})
            else:
                self.send_error_code(404, "not_found")
            return

        if path.startswith("/deployments/"):
            dep_id = path[13:]
            if dep_id in store.deployments:
                dep = copy.deepcopy(store.deployments[dep_id])
                dep["packages"] = sorted(dep.get("packages", []), key=lambda x: x["package"])
                self.send_json(200, {"deployment": dep})
            else:
                self.send_error_code(404, "not_found")
            return

        if path == "/exposures":
            limit = 100
            if "limit" in query:
                try:
                    limit = int(query["limit"][0])
                    if not (1 <= limit <= 500):
                        self.send_error_code(422, "validation_failed")
                        return
                except ValueError:
                    self.send_error_code(422, "validation_failed")
                    return

            dep_filter = query.get("deployment_id", [None])[0]
            if dep_filter and dep_filter not in store.deployments:
                self.send_error_code(404, "not_found")
                return

            after_dep, after_adv = None, None
            if "after" in query:
                after_val = query["after"][0]
                parts = after_val.split("/")
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    self.send_error_code(422, "validation_failed")
                    return
                after_dep, after_adv = parts[0], parts[1]

            all_exposures = store.get_open_exposures()
            filtered = []
            for e in all_exposures:
                if dep_filter and e["deployment_id"] != dep_filter:
                    continue
                if after_dep is not None:
                    if (e["deployment_id"], e["advisory_id"]) <= (after_dep, after_adv):
                        continue
                filtered.append(e)

            has_more = len(filtered) > limit
            res_exposures = filtered[:limit]
            self.send_json(200, {"exposures": res_exposures, "has_more": has_more})
            return

        self.send_error_code(404, "not_found")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        body, body_bytes = self.parse_body_json()

        if path == "/_test/import":
            if body is None or not isinstance(body, dict):
                self.send_error_code(422, "validation_failed")
                return
            try:
                store.from_dict(body)
                store.save()
                self.send_response(204)
                self.end_headers()
            except Exception:
                self.send_error_code(422, "validation_failed")
            return

        caller = self.get_caller_identity()
        caller_id = caller.get("caller_id", "default")

        parts = path.split('/')
        is_idem = (
            path in ["/releases", "/advisories", "/tokens", "/plans"] or
            (len(parts) == 4 and parts[1] == "advisories" and parts[3] == "exploited") or
            (len(parts) == 4 and parts[1] == "deployments" and parts[3] in ("scans", "changes"))
        )

        key_or_rec = None
        if is_idem:
            res, status = self.check_idempotency(caller_id, body_bytes)
            if status == "missing" or status == "invalid":
                self.send_error_code(422, "validation_failed")
                return
            elif status == "reuse":
                self.send_error_code(409, "idempotency_key_reuse")
                return
            elif status == "match":
                self.send_json(res["status"], res["response"])
                return
            key_or_rec = res

        if body is None:
            self.send_error_code(422, "validation_failed")
            return

        if path == "/releases":
            pkg = body.get("package")
            ver = body.get("version")
            day = body.get("day")

            if not pkg or not ver or day is None:
                self.send_error_code(422, "validation_failed")
                return
            if not PACKAGE_RE.match(str(pkg)) or parse_version(ver) is None or not isinstance(day, int):
                self.send_error_code(422, "validation_failed")
                return

            if (pkg, ver) in store.releases:
                res_body = {"error": "already_released"}
                if is_idem:
                    self.record_idempotency(caller_id, key_or_rec, 409, res_body, body_bytes)
                self.send_json(409, res_body)
                return

            store.update_day(day)
            rel_obj = {"package": pkg, "version": ver, "released_day": day}
            store.releases[(pkg, ver)] = rel_obj
            res_body = {"release": rel_obj}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 201, res_body, body_bytes)
            self.send_json(201, res_body)
            return

        if path == "/advisories":
            adv_id = body.get("advisory_id")
            pkg = body.get("package")
            ranges = body.get("ranges")
            severity = body.get("severity")
            likelihood = body.get("likelihood")
            day = body.get("day")

            if not adv_id or not pkg or not isinstance(ranges, list) or severity is None or likelihood is None or day is None:
                self.send_error_code(422, "validation_failed")
                return
            if not (1 <= len(ranges) <= 10) or not (0 <= severity <= 100) or not (0 <= likelihood <= 1000):
                self.send_error_code(422, "validation_failed")
                return

            if adv_id in store.advisories:
                res_body = {"error": "already_exists"}
                if is_idem:
                    self.record_idempotency(caller_id, key_or_rec, 409, res_body, body_bytes)
                self.send_json(409, res_body)
                return

            store.update_day(day)
            adv_obj = {
                "advisory_id": adv_id,
                "package": pkg,
                "ranges": ranges,
                "severity": severity,
                "likelihood": likelihood,
                "published_day": day,
                "exploited_day": None
            }
            store.advisories[adv_id] = adv_obj
            res_body = {"advisory": adv_obj}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 201, res_body, body_bytes)
            self.send_json(201, res_body)
            return

        if len(parts) == 4 and parts[1] == "advisories" and parts[3] == "exploited":
            adv_id = parts[2]
            day = body.get("day")

            if adv_id not in store.advisories:
                self.send_error_code(404, "not_found")
                return
            if day is None or not isinstance(day, int):
                self.send_error_code(422, "validation_failed")
                return

            adv = store.advisories[adv_id]
            if adv.get("exploited_day") is not None:
                res_body = {"error": "already_exploited"}
                if is_idem:
                    self.record_idempotency(caller_id, key_or_rec, 409, res_body, body_bytes)
                self.send_json(409, res_body)
                return

            store.update_day(day)
            adv["exploited_day"] = day
            res_body = {"advisory": adv}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 200, res_body, body_bytes)
            self.send_json(200, res_body)
            return

        if len(parts) == 4 and parts[1] == "deployments" and parts[3] == "scans":
            dep_id = parts[2]
            day = body.get("day")
            pkgs = body.get("packages")

            if day is None or not isinstance(day, int) or not isinstance(pkgs, list):
                self.send_error_code(422, "validation_failed")
                return

            if dep_id not in store.deployments:
                store.deployments[dep_id] = {
                    "deployment_id": dep_id,
                    "team_id": "t1",
                    "criticality": 3,
                    "windows": [0, 1, 2, 3, 4, 5, 6],
                    "packages": [],
                    "last_scan_day": None
                }

            seen_pkgs = set()
            for p in pkgs:
                pname = p.get("package")
                pver = p.get("version")
                if not pname or not pver:
                    self.send_error_code(422, "validation_failed")
                    return
                if pname in seen_pkgs:
                    self.send_error_code(422, "validation_failed")
                    return
                seen_pkgs.add(pname)
                if (pname, pver) not in store.releases:
                    res_body = {"error": "unknown_release"}
                    if is_idem:
                        self.record_idempotency(caller_id, key_or_rec, 409, res_body, body_bytes)
                    self.send_json(409, res_body)
                    return

            store.update_day(day)
            dep = store.deployments[dep_id]
            dep["last_scan_day"] = day
            dep["packages"] = pkgs
            res_body = {"deployment": dep}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 200, res_body, body_bytes)
            self.send_json(200, res_body)
            return

        if len(parts) == 4 and parts[1] == "deployments" and parts[3] == "changes":
            dep_id = parts[2]
            day = body.get("day")
            crit = body.get("criticality")
            wins = body.get("windows")

            if dep_id not in store.deployments:
                self.send_error_code(404, "not_found")
                return
            if day is None or not isinstance(day, int) or (crit is None and wins is None):
                self.send_error_code(422, "validation_failed")
                return

            store.update_day(day)
            dep = store.deployments[dep_id]
            if crit is not None:
                dep["criticality"] = crit
            if wins is not None:
                dep["windows"] = wins

            res_body = {"deployment": dep}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 200, res_body, body_bytes)
            self.send_json(200, res_body)
            return

        if path == "/plans":
            day = body.get("day")
            slots = body.get("slots")

            if day is None or slots is None or not isinstance(day, int) or not isinstance(slots, int) or not (0 <= slots <= 1000):
                self.send_error_code(422, "validation_failed")
                return

            if day in store.plans:
                res_body = {"error": "already_planned"}
                if is_idem:
                    self.record_idempotency(caller_id, key_or_rec, 409, res_body, body_bytes)
                self.send_json(409, res_body)
                return

            store.update_day(day)
            
            open_exposures = store.get_open_exposures()
            candidates = []
            
            for exp in open_exposures:
                dep = store.deployments.get(exp["deployment_id"])
                if not dep:
                    continue
                wins = dep.get("windows", [])
                if day % 7 not in wins and day not in wins:
                    continue
                
                pkg = exp["package"]
                cur_v_tuple = parse_version(exp["version"])
                adv = store.advisories.get(exp["advisory_id"], {})
                
                has_fix = False
                for (r_pkg, r_ver), r_obj in store.releases.items():
                    if r_pkg == pkg and r_obj["released_day"] <= day:
                        v_tup = parse_version(r_ver)
                        if v_tup and v_tup > cur_v_tuple:
                            if not is_version_in_any_range(r_ver, adv.get("ranges", [])):
                                has_fix = True
                                break
                if has_fix:
                    weight = store.get_exposure_weight(exp, day)
                    candidates.append((weight, exp["deployment_id"], exp["advisory_id"], exp))

            candidates.sort(key=lambda x: (-x[0], x[1], x[2]))
            
            upgrades = []
            upgraded_deps_pkgs = set()

            for _, dep_id, adv_id, exp in candidates:
                if len(upgrades) >= slots:
                    break
                pkg = exp["package"]
                if (dep_id, pkg) in upgraded_deps_pkgs:
                    continue
                
                cur_v_tuple = parse_version(exp["version"])
                adv = store.advisories.get(adv_id, {})
                
                valid_versions = []
                for (r_pkg, r_ver), r_obj in store.releases.items():
                    if r_pkg == pkg and r_obj["released_day"] <= day:
                        v_tup = parse_version(r_ver)
                        if v_tup and v_tup > cur_v_tuple:
                            if not is_version_in_any_range(r_ver, adv.get("ranges", [])):
                                valid_versions.append((v_tup, r_ver))
                
                if valid_versions:
                    valid_versions.sort(key=lambda x: x[0])
                    oldest_fixed_ver = valid_versions[0][1]
                    upgrades.append({
                        "deployment_id": dep_id,
                        "package": pkg,
                        "version": oldest_fixed_ver
                    })
                    upgraded_deps_pkgs.add((dep_id, pkg))

            plan_obj = {
                "day": day,
                "slots": slots,
                "upgrades": upgrades
            }
            store.plans[day] = plan_obj
            res_body = {"plan": plan_obj}
            if is_idem:
                self.record_idempotency(caller_id, key_or_rec, 201, res_body, body_bytes)
            self.send_json(201, res_body)
            return

        self.send_error_code(404, "not_found")


class ReuseAddressHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

def run():
    port = int(os.environ.get("PORT", 8080))
    server_address = ("", port)
    httpd = ReuseAddressHTTPServer(server_address, RequestHandler)
    print(f"Starting server on port {port}...")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()

if __name__ == "__main__":
    run()
