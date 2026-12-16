import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from dotenv import load_dotenv

from src.integration import run_pipeline

load_dotenv()

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Consulting Inquiry Triage UI</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 960px; margin: 2rem auto; padding: 0 1rem; background: #0f172a; color: #e2e8f0; }
    h1 { font-size: 1.4rem; margin-bottom: 0.25rem; }
    p.sub { color: #94a3b8; margin-top: 0; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-top: 1rem; }
    textarea { width: 100%; height: 340px; background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 0.75rem; font-family: monospace; font-size: 0.85rem; box-sizing: border-box; }
    .controls { display: flex; gap: 1rem; align-items: center; margin: 0.75rem 0; }
    button { background: #3b82f6; color: white; border: none; padding: 0.6rem 1.1rem; border-radius: 6px; cursor: pointer; font-weight: 600; }
    button.secondary { background: #334155; }
    button:disabled { opacity: 0.6; cursor: wait; }
    .badge { display: inline-block; padding: 0.2rem 0.6rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; background: #334155; }
  </style>
</head>
<body>
  <h1>Consulting Inquiry Triage Pipeline</h1>
  <p class="sub">Input Validation &rarr; PII-Minimized LLM &rarr; Deterministic Enrichment &rarr; CRM POST</p>

  <div class="controls">
    <button class="secondary" onclick="loadSample()">Load Valid Sample</button>
    <label><input type="checkbox" id="dryRun" checked /> Dry Run (skip CRM POST)</label>
    <button id="runBtn" onclick="runTriage()">Run Pipeline</button>
    <span id="statusBadge" class="badge">Ready</span>
  </div>

  <div class="grid">
    <div>
      <strong>1. Inbound Inquiry JSON</strong>
      <textarea id="inputJson"></textarea>
    </div>
    <div>
      <strong>2. Pipeline Result &amp; Contract Output</strong>
      <textarea id="outputJson" readonly></textarea>
    </div>
  </div>

  <script>
    async function loadSample() {
      const res = await fetch('/sample');
      document.getElementById('inputJson').value = await res.text();
    }
    async function runTriage() {
      const btn = document.getElementById('runBtn');
      const badge = document.getElementById('statusBadge');
      const out = document.getElementById('outputJson');
      btn.disabled = true;
      badge.textContent = 'Running...';
      out.value = 'Calling pipeline...';
      try {
        const res = await fetch('/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            dry_run: document.getElementById('dryRun').checked,
            payload: JSON.parse(document.getElementById('inputJson').value)
          })
        });
        const data = await res.json();
        badge.textContent = data.status || 'Done';
        out.value = JSON.stringify(data, null, 2);
      } catch (err) {
        badge.textContent = 'Error';
        out.value = String(err);
      } finally {
        btn.disabled = false;
      }
    }
    loadSample();
  </script>
</body>
</html>
"""


class TriageUIHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/sample":
            sample = Path("examples/input_valid.json").read_text(encoding="utf-8")
            body = sample.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/run":
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8")
            req = json.loads(raw_body) if raw_body else {}

            logs_dir = Path(os.getenv("LOGS_DIR", "logs"))
            logs_dir.mkdir(parents=True, exist_ok=True)
            ui_input_path = logs_dir / "ui_current_input.json"
            ui_input_path.write_text(
                json.dumps(req["payload"], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            _, result = run_pipeline(
                input_path=ui_input_path,
                evidence_log_path=logs_dir / "ui_evidence.jsonl",
                dry_run=req.get("dry_run", True),
            )
            body = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    url = "http://127.0.0.1:8080"
    server = HTTPServer(("127.0.0.1", 8080), TriageUIHandler)
    print(f"Triage UI running at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nTriage UI stopped.")
    finally:
        server.server_close()