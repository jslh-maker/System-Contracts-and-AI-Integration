import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

class DummyCRMHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length).decode("utf-8")
        payload = json.loads(raw_body) if raw_body else {}

        parsed_url = urlparse(self.path)
        query_status = parse_qs(parsed_url.query).get("mock_status", [None])[0]
        header_status = self.headers.get("X-Mock-Status")
        raw_override = header_status or query_status

        forced_status: int | None = None
        if raw_override is not None:
            try:
                candidate = int(raw_override.strip())
                if candidate in (429, 500, 502, 503):
                    forced_status = candidate
            except ValueError:
                forced_status = None

        if forced_status is not None:
            error_body = json.dumps(
                {
                    "error": f"Simulated CRM HTTP {forced_status}",
                    "inquiry_id": payload.get("inquiry_id"),
                }
            ).encode("utf-8")
            print(f"\n--- Dummy CRM Simulating HTTP {forced_status} ---")
            self.send_response(forced_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(error_body)))
            if forced_status == 429:
                self.send_header("Retry-After", "1")
            self.end_headers()
            self.wfile.write(error_body)
            return

        print("\n--- Dummy CRM Received Lead ---")
        print("Idempotency-Key:", self.headers.get("Idempotency-Key"))
        print("Authorization:", self.headers.get("Authorization"))
        print("Payload:", json.dumps(payload, indent=2))

        response_body = json.dumps(
            {
                "id": f"dummy_{payload.get('inquiry_id', 'lead')}",
                "status": "created",
            }
        ).encode("utf-8")

        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 8000), DummyCRMHandler)
    print("Dummy CRM listening on http://127.0.0.1:8000/api/v1/leads (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDummy CRM stopped.")