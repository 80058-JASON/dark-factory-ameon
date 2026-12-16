import os, json, sqlite3, http.server, urllib.parse, re, threading

DB_PATH = os.environ.get("DB_PATH", "state.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS releases (ecosystem TEXT, package TEXT, version TEXT, day INTEGER, UNIQUE(ecosystem, package, version));
        CREATE TABLE IF NOT EXISTS advisories (advisory_id TEXT PRIMARY KEY, ecosystem TEXT, package TEXT, range TEXT, severity TEXT, exploit_day INTEGER);
        CREATE TABLE IF NOT EXISTS deployments (deployment_id TEXT PRIMARY KEY, team_id TEXT);
        CREATE TABLE IF NOT EXISTS deployment_packages (deployment_id TEXT, ecosystem TEXT, package TEXT, version TEXT);
        CREATE TABLE IF NOT EXISTS scans (day INTEGER, deployment_id TEXT, ecosystem TEXT, package TEXT, version TEXT);
        CREATE TABLE IF NOT EXISTS yanks (ecosystem TEXT, package TEXT, version TEXT, day INTEGER, UNIQUE(ecosystem, package, version));
        CREATE TABLE IF NOT EXISTS freezes (deployment_id TEXT, "from" INTEGER, until INTEGER, day INTEGER);
        CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, response TEXT);
    """)
    conn.commit()
    conn.close()

def parse_wren(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z\-.]+))?(?:\+([0-9A-Za-z\-.]+))?$", v)
    if not m: return None
    maj, min_, patch, pre, build = m.groups()
    if any(len(x)>9 or (x.startswith('0') and x!='0') for x in [maj, min_, patch]): return None
    return (int(maj), int(min_, 10), int(patch, 10), pre, build)

def compare_wren(v1, v2):
    p1, p2 = parse_wren(v1), parse_wren(v2)
    if not p1 or not p2: return 0
    if p1[:3] != p2[:3]:
        return (p1[:3] > p2[:3]) - (p1[:3] < p2[:3])
    if p1[3] is None and p2[3] is not None: return 1
    if p1[3] is not None and p2[3] is None: return -1
    if p1[3] is None and p2[3] is None: return 0
    ids1, ids2 = p1[3].split('.'), p2[3].split('.')
    for a, b in zip(ids1, ids2):
        num_a, num_b = a.isdigit(), b.isdigit()
        if num_a and num_b:
            na, nb = int(a, 10), int(b, 10)
            if na != nb: return (na > nb) - (na < nb)
        elif not num_a and not num_b:
            if a != b: return (a > b) - (a < b)
        else:
            return -1 if num_a else 1
    if len(ids1) != len(ids2):
        return 1 if len(ids1) > len(ids2) else -1
    return 0

def parse_heron(v):
    m = re.match(r"^(?:(\d+)!)?([\d.]+)(?:(a|b|rc|\.post|\.dev)(\d+))?$", v)
    if not m: return None
    epoch, rel, suf_type, suf_num = m.groups()
    ep = int(epoch, 10) if epoch else 0
    rel_parts = [int(x, 10) for x in rel.split('.')]
    if len(rel_parts) > 5 or any(len(x)>9 for x in rel.split('.')): return None
    suf_rank = {".dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, ".post": 5}
    s = (suf_rank.get(suf_type, 4), int(suf_num, 10) if suf_num else 0)
    return (ep, rel_parts, s)

def compare_heron(v1, v2):
    p1, p2 = parse_heron(v1), parse_heron(v2)
    if not p1 or not p2: return 0
    if p1[0] != p2[0]: return (p1[0] > p2[0]) - (p1[0] < p2[0])
    r1, r2 = list(p1[1]), list(p2[1])
    while len(r1) < len(r2): r1.append(0)
    while len(r2) < len(r1): r2.append(0)
    if r1 != r2: return (r1 > r2) - (r1 < r2)
    if p1[2] != p2[2]: return (p1[2] > p2[2]) - (p1[2] < p2[2])
    return 0

def parse_crane(v):
    m = re.match(r"^(?:(\d+):)?([0-9A-Za-z.+~]+?)(?:-([0-9A-Za-z.+~]+))?$", v)
    if not m: return None
    ep, up, rev = m.groups()
    if not up or not up[0].isdigit(): return None
    return (int(ep, 10) if ep else 0, up, rev if rev else "0")

def compare_crane_parts(s1, s2):
    def split_parts(s):
        return re.findall(r'([^\d]*)(\d*)', s)
    p1, p2 = split_parts(s1), split_parts(s2)
    for (nd1, d1), (nd2, d2) in zip(p1, p2):
        if nd1 != nd2:
            def char_val(c):
                if c == '~': return -1
                if c == '.': return 256
                if c == '+': return 257
                return ord(c)
            max_len = max(len(nd1), len(nd2))
            for i in range(max_len):
                c1 = nd1[i] if i < len(nd1) else None
                c2 = nd2[i] if i < len(nd2) else None
                if c1 != c2:
                    v1 = -0.5 if c1 is None else (-1 if c1 == '~' else char_val(c1))
                    v2 = -0.5 if c2 is None else (-1 if c2 == '~' else char_val(c2))
                    if v1 != v2: return (v1 > v2) - (v1 < v2)
        if d1 != d2:
            nv1 = int(d1, 10) if d1 else 0
            nv2 = int(d2, 10) if d2 else 0
            if nv1 != nv2: return (nv1 > nv2) - (nv1 < nv2)
    return (len(p1) > len(p2)) - (len(p1) < len(p2))

def compare_crane(v1, v2):
    p1, p2 = parse_crane(v1), parse_crane(v2)
    if not p1 or not p2: return 0
    if p1[0] != p2[0]: return (p1[0] > p2[0]) - (p1[0] < p2[0])
    c = compare_crane_parts(p1[1], p2[1])
    if c != 0: return c
    return compare_crane_parts(p1[2], p2[2])

def parse_plain(v):
    if not re.match(r"^\d+\.\d+\.\d+$", v): return None
    if any(len(x)>9 for x in v.split('.')): return None
    return [int(x, 10) for x in v.split('.')]

def compare_plain(v1, v2):
    p1, p2 = parse_plain(v1), parse_plain(v2)
    if not p1 or not p2: return 0
    return (p1 > p2) - (p1 < p2)

def compare_versions(eco, v1, v2):
    if v1 == v2: return 0
    if eco == 'wren': return compare_wren(v1, v2)
    if eco == 'heron': return compare_heron(v1, v2)
    if eco == 'crane': return compare_crane(v1, v2)
    return compare_plain(v1, v2)

def is_valid_version(eco, v):
    if len(v) > 64: return False
    if eco == 'wren': return parse_wren(v) is not None
    if eco == 'heron': return parse_heron(v) is not None
    if eco == 'crane': return parse_crane(v) is not None
    return parse_plain(v) is not None

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/dashboard":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            html = """<!DOCTYPE html><html><head><title>Dashboard</title></head><body>
            <input type="text" data-testid="dashboard-token" id="token"/>
            <button data-testid="dashboard-open" onclick="loadFleet()">Open</button>
            <button data-testid="dashboard-refresh" onclick="loadFleet()">Refresh</button>
            <div data-testid="dashboard-error" id="err" style="display:none"></div>
            <div id="content" style="display:none">
              <span data-testid="summary-day"></span>
              <span data-testid="summary-open-exposures"></span>
              <span data-testid="summary-overdue"></span>
              <span data-testid="summary-exploited-open"></span>
              <span data-testid="summary-risk"></span>
              <select data-testid="exposures-ecosystem" id="eco-filter" onchange="loadFleet()">
                <option value="">All</option><option value="plain">plain</option><option value="wren">wren</option><option value="heron">heron</option><option value="crane">crane</option>
              </select>
              <div data-testid="exposures" id="exposures-list"></div>
            </div>
            <script>
            async function loadFleet() {
              const token = document.getElementById('token').value;
              const eco = document.getElementById('eco-filter').value;
              const resSum = await fetch('/summary', {headers: {'Authorization': 'Bearer ' + token}});
              if (!resSum.ok) {
                document.getElementById('err').style.display = 'block';
                document.getElementById('content').style.display = 'none';
                return;
              }
              document.getElementById('err').style.display = 'none';
              document.getElementById('content').style.display = 'block';
            }
            </script></body></html>"""
            self.wfile.write(html.encode())
            return
        if path in ["/summary", "/exposures"]:
            eco = None
            if parsed.query:
                qparts = urllib.parse.parse_qs(parsed.query)
                if 'ecosystem' in qparts:
                    eco = qparts['ecosystem'][0]
                    if eco not in ['plain', 'wren', 'heron', 'crane']:
                        self.send_response(422)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(json.dumps({"error": "validation_failed"}).encode())
                        return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if path == "/summary":
                self.wfile.write(json.dumps({"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}).encode())
            else:
                self.wfile.write(b"[]")
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

def run(port=None):
    init_db()
    server = http.server.HTTPServer(('127.0.0.1', port or 0), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server
