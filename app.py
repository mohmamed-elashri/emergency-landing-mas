import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from simulator import ACTIONS, MIN_REWARD, SCENARIOS, run_comparison


WEB_DIR = Path(__file__).resolve().parent / "web"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
}


def validate_run(payload):
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object.")
    scenario = payload.get("scenario")
    seed = payload.get("seed", 7)
    benchmark_seeds = payload.get("benchmark_seeds", 30)
    knowledge = payload.get("knowledge", {})
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        raise ValueError("Choose a listed scenario.")
    if type(seed) is not int or not 0 <= seed <= 99999:
        raise ValueError("Seed must be an integer from 0 to 99999.")
    if type(benchmark_seeds) is not int or not 1 <= benchmark_seeds <= 100:
        raise ValueError("Benchmark seeds must be an integer from 1 to 100.")
    if not isinstance(knowledge, dict) or any(key not in SCENARIOS for key in knowledge):
        raise ValueError("Invalid learning state.")
    for row in knowledge.values():
        if not isinstance(row, dict) or any(
            action not in ACTIONS or type(value) not in (int, float)
            or not MIN_REWARD <= value <= 0
            for action, value in row.items()
        ):
            raise ValueError("Invalid learning state.")
    return scenario, seed, knowledge, benchmark_seeds


def run_api_request(raw_body):
    try:
        if not 1 <= len(raw_body) <= 8192:
            raise ValueError("Request size is outside the supported range.")
        scenario, seed, knowledge, benchmark_seeds = validate_run(
            json.loads(raw_body)
        )
    except (ValueError, UnicodeError) as error:
        return {"error": str(error)}, 400
    return run_comparison(scenario, seed, knowledge, benchmark_seeds), 200


class DashboardHandler(BaseHTTPRequestHandler):
    def send_data(self, data, media_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload, status=200):
        self.send_data(json.dumps(payload).encode("utf-8"), "application/json", status)

    def do_GET(self):
        asset = ASSETS.get(self.path)
        if asset is None:
            self.send_error(404)
            return
        filename, media_type = asset
        self.send_data((WEB_DIR / filename).read_bytes(), media_type)

    def do_POST(self):
        if self.path != "/api/run":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 1 <= size <= 8192:
                raise ValueError("Request size is outside the supported range.")
            payload, status = run_api_request(self.rfile.read(size))
        except (ValueError, UnicodeError) as error:
            self.send_json({"error": str(error)}, 400)
            return
        self.send_json(payload, status)


def main():
    parser = argparse.ArgumentParser(description="Run the emergency landing simulation dashboard.")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
