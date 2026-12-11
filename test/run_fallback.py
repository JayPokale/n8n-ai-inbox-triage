"""Check the two failure paths with one fresh email each.

    python3 test/run_fallback.py ai-down      # stop the AI first: expect needs_review + an alert
    python3 test/run_fallback.py slack-down   # AI running, nothing on :8788: the alert fails, the email is still answered
"""
import json
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

URL = "http://127.0.0.1:5678/webhook/inbox-triage"
MODE = sys.argv[1] if len(sys.argv) > 1 else "ai-down"
alerts = []


class AlertCatcher(BaseHTTPRequestHandler):
    def do_POST(self):
        alerts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


# urgent on purpose (second chase + chargeback threat), so the Slack alert is attempted in both modes
email = {"message_id": f"<fallback-{MODE}-{int(time.time())}@mail.example>", "from_name": "Test Customer",
         "from": "test.customer@mail.example", "subject": "Second email: wrong colour delivered",
         "body": "This is my second email with no reply. Order HP-10999 arrived in walnut but I ordered oak. "
                 "If nobody answers by Friday I will dispute the payment with my bank."}

server = None
if MODE == "ai-down":
    server = HTTPServer(("127.0.0.1", 8788), AlertCatcher)
    threading.Thread(target=server.serve_forever, daemon=True).start()

t = time.time()
req = urllib.request.Request(URL, json.dumps(email).encode(), {"Content-Type": "application/json"})
got = json.loads(urllib.request.urlopen(req, timeout=600).read())
secs = round(time.time() - t)
time.sleep(4)
if server:
    server.shutdown()

print(json.dumps({k: got.get(k) for k in ("status", "category", "urgency", "team", "alert", "summary")}, ensure_ascii=False))
if MODE == "ai-down":
    ok = got.get("status") == "needs_review" and len(alerts) == 1 and "AI step failed" in alerts[0]["text"]
else:
    # the alert is attempted and fails (nothing listens on :8788); the email must still be triaged and answered
    ok = got.get("status") == "draft_ready" and got.get("alert") is True
print(f"{MODE}: {'PASS' if ok else 'FAIL'} in {secs} s, alerts received: {len(alerts)}")
sys.exit(0 if ok else 1)
