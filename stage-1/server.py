import os
import sys
import json
import sqlite3
import re
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

DB_PATH = os.environ.get("DB_PATH", "state.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            data TEXT
        )
    """)
    conn.commit()
    conn.close()

def get_state():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT data FROM state WHERE id = 1")
    row = c.fetchone()
    conn.close()
    if not row:
        return None
    return json.loads(row[0])

def save_state(data):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO state (id, data) VALUES (1, ?)", (json.dumps(data),))
    conn.commit()
    conn.close()

class ServerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_PUT(self):
        self.handle_request("PUT")

    def do_DELETE(self):
        self.handle_request("DELETE")

    def send_json(self, status, obj):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode("utf-8"))

    def send_error_resp(self, status, code, message):
        self.send_json(status, {"error": {"code": code, "message": message}})

    def handle_request(self, method):
        parsed = urlparse(self.path)
        path = parsed.path
        
        if path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        if method == "POST" and path == "/_test/reset":
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                data = json.loads(body)
            except Exception:
                self.send_error_resp(422, "validation_failed", "Invalid JSON")
                return

            if not isinstance(data, dict) or "teams" not in data or "deployments" not in data:
                self.send_error_resp(422, "validation_failed", "Missing fields")
                return

            state = {
                "teams": data["teams"],
                "deployments": data["deployments"],
                "feed_token": data.get("feed_token", ""),
                "scanner_token": data.get("scanner_token", ""),
                "ops_token": data.get("ops_token", ""),
                "highest_day": 0,
                "tokens_map": {}
            }
            for t in data["teams"]:
                state["tokens_map"][t["token"]] = {"role": "team", "team_id": t["team_id"]}
            if "feed_token" in data:
                state["tokens_map"][data["feed_token"]] = {"role": "feed"}
            if "scanner_token" in data:
                state["tokens_map"][data["scanner_token"]] = {"role": "scanner"}
            if "ops_token" in data:
                state["tokens_map"][data["ops_token"]] = {"role": "ops"}

            save_state(state)
            self.send_response(204)
            self.end_headers()
            return

        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self.send_error_resp(401, "unauthenticated", "Missing or invalid token")
            return
        token = auth[7:]

        state = get_state()
        if not state:
            self.send_error_resp(401, "unauthenticated", "Unknown token")
            return

        tokens_map = state.get("tokens_map", {})
        caller = tokens_map.get(token)
        if not caller:
            self.send_error_resp(401, "unauthenticated", "Unknown token")
            return

        if method == "POST" and path == "/tokens":
            if caller["role"] != "ops":
                self.send_error_resp(403, "forbidden", "Forbidden")
                return
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                bdata = json.loads(body)
            except Exception:
                self.send_error_resp(422, "validation_failed", "Invalid JSON")
                return

            if not isinstance(bdata, dict):
                self.send_error_resp(422, "validation_failed", "Invalid body")
                return

            team_id = bdata.get("team_id")
            new_token = bdata.get("token")
            day = bdata.get("day")
            role_arg = bdata.get("role")
            feed_arg = bdata.get("feed")
            scanner_arg = bdata.get("scanner")

            if not team_id or not new_token or day is None:
                self.send_error_resp(422, "validation_failed", "Missing fields")
                return

            roles_given = sum(1 for x in [role_arg, feed_arg, scanner_arg] if x is not None)
            if roles_given != 1:
                self.send_error_resp(422, "validation_failed", "Must name exactly one role/feed/scanner")
                return

            team_exists = any(t["team_id"] == team_id for t in state["teams"])
            if not team_exists:
                self.send_error_resp(404, "not_found", "Team not found")
                return

            if new_token in tokens_map:
                self.send_error_resp(409, "token_taken", "Token already taken")
                return

            if role_arg is not None:
                tokens_map[new_token] = {"role": "team", "team_id": team_id}
            elif feed_arg is not None:
                tokens_map[new_token] = {"role": "feed"}
            elif scanner_arg is not None:
                tokens_map[new_token] = {"role": "scanner"}

            save_state(state)
            self.send_json(200, {"token": {"team_id": team_id, "day": day}})
            return

        self.send_error_resp(404, "not_found", "Endpoint not found")

def run(port=None):
    init_db()
    if port is None:
        port = int(os.environ.get("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), ServerHandler)
    server.serve_forever()

if __name__ == "__main__":
    run()
