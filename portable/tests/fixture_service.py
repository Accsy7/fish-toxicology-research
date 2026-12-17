"""Loopback test double for the launcher's startup and shutdown contract."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path


parser=argparse.ArgumentParser()
for name in ("port","token","run-id","stop-event"):
    parser.add_argument("--"+name,required=True)
args=parser.parse_args()
home=Path(__file__).resolve().parents[2]
(home/"runtime"/("discovery-"+args.run_id+".progress")).touch()


class Handler(BaseHTTPRequestHandler):
    def reply(self,shutdown):
        path="/api/portable-launch/"+("shutdown" if shutdown else "health")
        if self.path!=path or self.headers.get("X-Portable-Session")!=args.token:
            self.send_error(403)
            return
        body=json.dumps(dict(home=str(home),run_id=args.run_id,backend_pid=os.getpid(),
                             running=not shutdown)).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if shutdown:
            self.server.done=True

    def do_GET(self):
        self.reply(False)

    def do_POST(self):
        self.reply(True)


with HTTPServer(("127.0.0.1",int(args.port)),Handler) as server:
    server.done=False
    while not server.done:
        server.handle_request()
