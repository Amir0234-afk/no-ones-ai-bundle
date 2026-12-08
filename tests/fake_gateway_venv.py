"""A real venv without pip that holds stand-ins for the packages the gateway launcher imports.

The shipped launcher runs in it unchanged.
"""

from venv import EnvBuilder

FAKE_SERVER = """import json, os, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200 if self.path == "/health/liveliness" else 404)

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Authorization") != "Bearer " + os.environ["LITELLM_MASTER_KEY"]:
            return self.reply(401)
        self.reply(200, json.dumps({"model": "fake-upstream", "choices": [{"message": {"content": "hi"}}],
                                    "usage": {"total_tokens": 3}}).encode())

    def log_message(self, *a):
        pass

def serve(sock):
    if os.path.exists("fail"):
        print("fake proxy: refusing to start")
        sys.exit(3)
    child = subprocess.Popen(["sleep", "300"])
    with open("seen.json", "w") as handle:
        json.dump({"env": dict(os.environ), "cwd": os.getcwd(), "args": sys.argv[1:], "child": child.pid,
                   "address": sock.getsockname()}, handle)
    if os.path.exists("close_listener"):  # like a server shutting down while its process lives on
        sock.close()
        time.sleep(300)
    server = HTTPServer(sock.getsockname(), Handler, bind_and_activate=False)
    server.socket.close()
    server.socket = sock
    server.serve_forever()
"""
FAKE_UVICORN = """import fake_server

class Config:
    def __init__(self, app, **kwargs):
        self.app = app

class Server:
    def __init__(self, config):
        self.config = config

    def run(self, sockets):
        fake_server.serve(sockets[0])
"""


def fake_venv(venv):
    EnvBuilder(symlinks=True, with_pip=False).create(venv)
    site = next(venv.glob("lib/python*/site-packages"))
    (site / "_virtualenv.pth").write_text("# what uv puts in a fresh venv\n")
    (site / "fake_server.py").write_text(FAKE_SERVER)
    (site / "uvicorn.py").write_text(FAKE_UVICORN)
    (site / "litellm" / "proxy").mkdir(parents=True)
    (site / "litellm" / "__init__.py").write_text("")
    (site / "litellm" / "proxy" / "__init__.py").write_text("")
    (site / "litellm" / "proxy" / "proxy_server.py").write_text("app = object()\n")
    (site / "litellm-1.110.1.dist-info").mkdir()
    (site / "litellm-1.110.1.dist-info" / "METADATA").write_text("Name: litellm\nVersion: 1.110.1\n")
