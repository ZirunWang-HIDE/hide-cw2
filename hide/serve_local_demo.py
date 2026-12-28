#!/usr/bin/env python3
"""Serve the HIDE static front end on http://127.0.0.1:8080 for local-backend demos.

Loopback page (127.0.0.1:8080) -> loopback API (127.0.0.1:5000) avoids Chromium's
"Local network access" permission prompt that a public HTTPS origin triggers when
calling 127.0.0.1. All data still lives in the real Azure backend: write calls go
through Flask -> Logic Apps -> Cosmos DB, and GET list/get go straight to Logic Apps.

Usage (from the hide/ folder):
    python serve_local_demo.py                          # default: local Flask authBase + Azure endpoints
    python serve_local_demo.py --status path/status.json
    python serve_local_demo.py --port 8080

Reads status.json written by cloudshell/mkassets.py (kept private, never committed to Git).
"""
import argparse
import json
import os
import posixpath
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(HERE, "frontend")


def load_config(status_path, auth_base):
    with open(status_path, "r", encoding="utf-8-sig") as fh:
        s = json.load(fh)
    ep = s.get("endpoints", {})
    return {
        "endpoints": ep,
        "functionBase": s.get("functionBase", ""),
        "functionKey": s.get("functionKey", ""),
        "authBase": auth_base,
        "translator": {
            "endpoint": "https://api.cognitive.microsofttranslator.com",
            "key": s.get("translatorKey", ""),
            "region": s.get("translatorRegion", "francecentral"),
            "to": "zh-Hans",
        },
        "qna": {
            "endpoint": s.get("languageEndpoint", ""),
            "key": s.get("languageKey", ""),
            "projectName": "hide-helper",
            "deploymentName": "production",
        },
    }


def make_handler(cfg_dict):
    class LocalDemoHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=FRONTEND_DIR, **kwargs)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/config.js":
                body = ("window.HIDE_CONFIG = %s;\n" % json.dumps(cfg_dict, indent=2)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/":
                self.path = "/index.html"
            rel = posixpath.normpath(self.path).lstrip("/")
            if ".." in rel.split("/"):
                self.send_error(403)
                return
            super().do_GET()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, fmt, *args):
            pass

    return LocalDemoHandler


def main():
    here_cfg = os.path.join(os.path.dirname(HERE), "_deploy", "status_new.json")
    ap = argparse.ArgumentParser(description="HIDE local static demo server")
    ap.add_argument("--status", default=here_cfg if os.path.exists(here_cfg) else "", help="path to private status.json")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--cloud-auth", action="store_true", help="default authBase = cloud Function instead of local Flask")
    args = ap.parse_args()
    if not args.status or not os.path.exists(args.status):
        raise SystemExit("Private status.json not found. Pass --status <path> (produced by cloudshell/mkassets.py).")
    auth_base = ("https://func-hide-2612.azurewebsites.net/api" if args.cloud_auth else "http://127.0.0.1:5000/api")
    cfg_dict = load_config(args.status, auth_base)
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(cfg_dict))
    print("HIDE local demo front end: http://%s:%d/  (authBase=%s)" % (args.host, args.port, auth_base))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    main()
