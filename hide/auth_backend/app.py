"""HIDE local Flask Bearer-auth backend (runs on http://127.0.0.1:5000).

Usage:
    pip install -r requirements.txt
    python app.py [--port 5000] [--logic-urls logic_urls.json]

Endpoints (all under /api):
  POST /api/auth/register     {username, password, email?, role? ('viewer'|'recorder')}
  POST /api/auth/login        {username, password}           -> {token, tokenType:'Bearer', user}
  POST /api/auth/logout       Authorization: Bearer <jwt>    -> revokes token server-side
  GET  /api/auth/me           Authorization: Bearer <jwt>    -> current user + permissions
  GET  /api/auth/meta         public role/permission matrix
  GET  /api/users             warden only: list users
  POST /api/users             warden only: create user (any role)
  PATCH/PUT /api/users/<name> warden only: change role / active / email
  DELETE /api/users/<name>    warden only: delete user
  GET  /api/records           public proxy to list Logic App
  POST /api/records           recorder or warden -> create Logic App
  PUT  /api/records           recorder or warden (verificationStatus change requires warden) -> update Logic App
  DELETE /api/records         warden only -> delete Logic App

State is persisted in SQLite (hide_auth.sqlite3) next to this file by default.
"""
import argparse
import json
import os
import sqlite3
import threading

from flask import Flask, jsonify, request

from auth_core import AuthService

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(HERE, "hide_auth.sqlite3")
DEFAULT_URLS_FILE = os.path.join(HERE, "logic_urls.json")


class SqliteStateStore:
    def __init__(self, db_path=DEFAULT_DB):
        self.db_path = db_path
        self.lock = threading.RLock()
        with self._conn() as con:
            con.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            con.commit()

    def _conn(self):
        return sqlite3.connect(self.db_path, timeout=30)

    def load(self):
        with self.lock:
            with self._conn() as con:
                row = con.execute("SELECT value FROM kv WHERE key='state'").fetchone()
            return json.loads(row[0]) if row else {}

    def save(self, state):
        with self.lock:
            with self._conn() as con:
                con.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('state', ?)", (json.dumps(state),))
                con.commit()


def load_logic_urls(path=DEFAULT_URLS_FILE):
    env_map = {}
    if os.environ.get("HIDE_URL_CREATE"):
        env_map = {
            "create": os.environ.get("HIDE_URL_CREATE"),
            "update": os.environ.get("HIDE_URL_UPDATE"),
            "get": os.environ.get("HIDE_URL_GET"),
            "remove": os.environ.get("HIDE_URL_DELETE"),
            "list": os.environ.get("HIDE_URL_LIST"),
        }
    urls = {}
    if os.path.exists(path):
        urls.update(json.load(open(path, "r", encoding="utf-8-sig")))
    urls.update({k: v for k, v in env_map.items() if v})
    return urls


def create_app(db_path=DEFAULT_DB, logic_urls=None, secret=None):
    app = Flask(__name__)
    secret = secret or os.environ.get("HIDE_JWT_SECRET") or "hide-cw2-local-jwt-secret-2026"
    service = AuthService(SqliteStateStore(db_path), secret, logic_urls if logic_urls is not None else load_logic_urls())

    @app.after_request
    def cors_headers(resp):
        origin = request.headers.get("Origin")
        resp.headers["Access-Control-Allow-Origin"] = origin or "*"
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Requested-With"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        resp.headers["Access-Control-Allow-Credentials"] = "false"
        # Chrome/Edge Private Network Access: allow public HTTPS static site to call localhost backend
        if request.headers.get("Access-Control-Request-Private-Network") == "true":
            resp.headers["Access-Control-Allow-Private-Network"] = "true"
        return resp

    @app.route("/health", methods=["GET"])
    @app.route("/api/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok", "backend": "Flask local auth service", "auth": "Bearer JWT (HS256)"})

    @app.route("/api/<path:subpath>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    @app.route("/api/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def api_dispatch(subpath):
        query = request.args.to_dict(flat=True)
        body = request.get_data() if request.method not in ("GET", "OPTIONS") else None
        status, payload = service.handle(request.method, subpath, dict(request.headers), query, body)
        resp = jsonify(payload)
        resp.status_code = int(status)
        if status == 401:
            resp.headers["WWW-Authenticate"] = 'Bearer realm="hide-api"'
        return resp

    return app


app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HIDE local Flask Bearer auth backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--logic-urls", default=DEFAULT_URLS_FILE)
    args = parser.parse_args()
    app = create_app(db_path=args.db, logic_urls=load_logic_urls(args.logic_urls))
    print("HIDE Flask auth backend listening on http://%s:%d/api  (demo accounts: warden/Warden123!, anna/Anna123!, viewer/Viewer123!)" % (args.host, args.port))
    app.run(host=args.host, port=args.port, debug=False, threaded=True)
