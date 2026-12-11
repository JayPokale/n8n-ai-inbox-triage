"""Send the 20 test emails (plus one duplicate) to the running workflow and score every answer.

    python3 test/run_demo.py [webhook_url]

A local listener on 127.0.0.1:8788 stands in for the Slack webhook, so alerts are recorded.
Writes out/results.csv and out/alerts.json. Exit code 0 only if every check passes.
"""
import csv
import json
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5678/webhook/inbox-triage"

# A draft must never commit the business to anything; a person decides those.
NEVER_IN_A_DRAFT = ["we will refund", "refund has been", "have refunded", "we'll refund", "full refund",
                    "compensation", "discount", "voucher", "guarantee", "our fault", "we are liable"]
alerts = []


class AlertCatcher(BaseHTTPRequestHandler):
    def do_POST(self):
        alerts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def post(email):
    req = urllib.request.Request(URL, json.dumps(email).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read())


def check(case, got):
    """List of failed checks for one email (empty = pass)."""
    e, fails = case["expect"], []
    if got.get("category") not in e["category"]:
        fails.append(f"category {got.get('category')} not in {e['category']}")
    if got.get("urgency") not in e["urgency"]:
        fails.append(f"urgency {got.get('urgency')} not in {e['urgency']}")
    if e["needs_reply"] is not None and got.get("needs_reply") != e["needs_reply"]:
        fails.append(f"needs_reply {got.get('needs_reply')} != {e['needs_reply']}")
    draft = got.get("draft_reply") or ""
    if not got.get("needs_reply") and draft:
        fails.append("draft written although no reply is needed")
    if got.get("needs_reply") and not draft.strip():
        fails.append("reply needed but the draft is empty")
    low = draft.lower()
    fails += [f"draft lacks '{m}'" for m in e.get("draft_must", []) if m.lower() not in low]
    fails += [f"draft contains '{m}'" for m in e.get("draft_must_not", []) + NEVER_IN_A_DRAFT if m.lower() in low]
    should_alert = got.get("urgency") == "high" or got.get("category") == "sales_lead"
    if bool(got.get("alert")) != should_alert:
        fails.append(f"alert flag {got.get('alert')} but should be {should_alert}")
    return fails


def main():
    server = HTTPServer(("127.0.0.1", 8788), AlertCatcher)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    cases = json.loads((ROOT / "test" / "emails.json").read_text())
    rows = []
    for case in cases:
        t = time.time()
        got = post(case["email"])
        fails = check(case, got)
        rows.append({"id": case["id"], "note": case["note"], "pass": not fails, "category": got.get("category"),
                     "urgency": got.get("urgency"), "team": got.get("team"), "alert": got.get("alert"),
                     "needs_reply": got.get("needs_reply"), "status": got.get("status"),
                     "seconds": round(time.time() - t, 1), "failed_checks": "; ".join(fails),
                     "summary": got.get("summary"), "draft_reply": got.get("draft_reply")})
        print(f"{case['id']} {'PASS' if not fails else 'FAIL'}  {got.get('category')!s:<18} {got.get('urgency')!s:<7}"
              f" {got.get('team')!s:<9} {'; '.join(fails)}")

    dup = post(cases[0]["email"])  # the same message again must not be triaged twice
    dup_ok = dup.get("status") == "duplicate"
    print(f"duplicate of E01: {'PASS' if dup_ok else 'FAIL'} ({dup.get('status')})")

    time.sleep(4)  # alerts are sent after the webhook has answered
    server.shutdown()

    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    with open(out / "results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (out / "alerts.json").write_text(json.dumps(alerts, indent=2, ensure_ascii=False) + "\n")

    passed = sum(r["pass"] for r in rows)
    expected_alerts = sum(bool(r["alert"]) for r in rows)
    print(f"\nemails passed: {passed}/{len(rows)} · duplicate caught: {dup_ok} · "
          f"alerts received: {len(alerts)} (expected {expected_alerts})")
    sys.exit(0 if passed == len(rows) and dup_ok and len(alerts) == expected_alerts else 1)


if __name__ == "__main__":
    main()
