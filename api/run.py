import json
from http.server import BaseHTTPRequestHandler

from app import run_api_request


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 1 <= size <= 8192:
                raise ValueError("Request size is outside the supported range.")
            payload, status = run_api_request(self.rfile.read(size))
        except (ValueError, UnicodeError) as error:
            payload, status = {"error": str(error)}, 400

        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
