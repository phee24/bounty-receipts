#!/usr/bin/env python3
"""Bounty Receipts - a personal bounty-hunting agent for Fly.io Hack-mas 2026.

Built during Hack-mas (26 Dec 2026 - 1 Jan 2027).
Runs anywhere Python 3.10+ runs, including a Fly.io Sprite.
Stdlib only: no pip install, no build step.

What it does
------------
Paste a bounty / hackathon / reward program (title, source URL, raw terms).
The agent audits it against hard personal gates, then prints a RECEIPT:
a verdict (GO / NO-GO / CHECK), every gate with its evidence quote, a
content hash so the audit can be re-verified later, and an approval gate
that stops before any outward action (submit, post, sign, pay).

Gates (learned the expensive way, encoded so they never get skipped):
  1. Free to enter        - any submission/entry fee is a NO-GO
  2. No real-money gas    - paid on-chain steps are a NO-GO
  3. No passport-score KYC- wallet reputation scores are a NO-GO
                            (document ID check at payout is fine)
  4. Payout is real       - cash prize stated, not only credits/points
  5. Still alive          - deadline in the future, not closed/paused
  6. Source is official   - an official-looking source URL is present
  7. Duplicate check      - same title already receipted = flagged

Sprites connector
-----------------
On a Sprite, set SPRITES_CONNECTOR_URL to the gateway endpoint of one
Sprites connector (e.g. a web-search connector). The agent then asks the
connector to verify the program against the live web and attaches the
result to the receipt. The API key never lives on the Sprite; the
connector gateway holds it. Without the env var the agent runs in
offline mode and says so on the receipt - it never fakes a check.
"""
import hashlib
import html
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

PORT = int(os.environ.get("PORT", "8080"))
CONNECTOR_URL = os.environ.get("SPRITES_CONNECTOR_URL", "").strip()
RECEIPTS = []  # in-memory ledger for duplicate detection this session

FEE_PATTERNS = [
    r"submission fee", r"entry fee", r"pay (a |the )?fee to (submit|enter)",
    r"\$\s?\d+(\.\d+)?\s*(fee|to submit|to enter)", r"paid submission",
]
GAS_PATTERNS = [
    r"pay (the )?gas", r"gas fee[s]? (required|apply|not covered)",
    r"mint (price|cost)[:\s]+\$?\d", r"paid mint",
]
PASSPORT_PATTERNS = [
    r"passport score", r"gitcoin passport", r"humanity score",
    r"wallet score (of|above|at least)", r"reputation score (of|above)",
]
CREDIT_ONLY_PATTERNS = [
    r"prize[s]?:?\s*(\$?\d[\d,]*\s*)?(credits?|points|xp)\b",
    r"winners? (get|receive) (only )?(credits?|points)",
    r"no cash prize", r"credits? only",
]
CASH_PATTERNS = [
    r"\$\s?\d[\d,]*", r"\d[\d,]*\s*(usdt|usd|eur|usdc)\b", r"cash prize",
]
CLOSED_PATTERNS = [
    r"submissions? (are )?closed", r"program (is )?paused",
    r"no longer accepting", r"deadline (has )?passed", r"ended on",
]


def find(patterns, text):
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            start = max(0, m.start() - 40)
            return text[start:m.end() + 40].replace("\n", " ").strip()
    return None


def connector_verify(title, url):
    """Ask the Sprites connector gateway to verify the program live.

    Returns (status, detail). Never raises, never invents a result.
    """
    if not CONNECTOR_URL:
        return ("offline", "No SPRITES_CONNECTOR_URL set; live check skipped, "
                            "not faked. Enable one Sprites connector on the "
                            "Sprite and restart to turn this on.")
    payload = json.dumps({
        "query": f"Is this bounty program real, open, and paying? {title} {url}",
    }).encode()
    req = urllib.request.Request(
        CONNECTOR_URL, data=payload,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", "replace")[:2000]
        return ("checked", body)
    except Exception as exc:  # connector down must not kill the audit
        return ("error", f"Connector call failed: {exc}")


def audit(title, url, terms, deadline):
    text = f"{title}\n{url}\n{terms}"
    gates = []

    def gate(name, status, evidence):
        gates.append({"gate": name, "status": status, "evidence": evidence})

    ev = find(FEE_PATTERNS, text)
    gate("Free to enter", "FAIL" if ev else "PASS",
         ev or "No entry or submission fee found in the terms.")

    ev = find(GAS_PATTERNS, text)
    gate("No real-money gas", "FAIL" if ev else "PASS",
         ev or "No paid gas or paid mint found in the terms.")

    ev = find(PASSPORT_PATTERNS, text)
    gate("No passport-score KYC", "FAIL" if ev else "PASS",
         ev or "No wallet/passport score requirement found. "
               "Document ID check at payout stays allowed.")

    credit = find(CREDIT_ONLY_PATTERNS, text)
    cash = find(CASH_PATTERNS, text)
    if credit and not re.search(r"\$\s?\d[\d,]*\s*(cash|usdt|usd|prize)", text, re.I):
        gate("Payout is real cash", "FAIL",
             f"Looks like credits/points only: {credit}")
    elif cash:
        gate("Payout is real cash", "PASS", f"Cash amount stated: {cash}")
    else:
        gate("Payout is real cash", "CHECK",
             "No cash amount found in the terms. Verify payout proof "
             "at the official source before working it.")

    ev = find(CLOSED_PATTERNS, text)
    if ev:
        gate("Still alive", "FAIL", ev)
    elif deadline:
        try:
            dl = datetime.fromisoformat(deadline).replace(tzinfo=timezone.utc)
            alive = dl > datetime.now(timezone.utc)
            gate("Still alive", "PASS" if alive else "FAIL",
                 f"Deadline {deadline} is "
                 f"{'in the future' if alive else 'already past'}.")
        except ValueError:
            gate("Still alive", "CHECK", f"Unparseable deadline: {deadline}")
    else:
        gate("Still alive", "CHECK",
             "No deadline given. Confirm the program is still open "
             "at the official source.")

    gate("Official source", "PASS" if url.startswith("http") else "CHECK",
         url or "No source URL given. Never audit from a screenshot "
                "or a repost alone.")

    dup = any(r["title"].strip().lower() == title.strip().lower()
              for r in RECEIPTS)
    gate("Not a duplicate", "CHECK" if dup else "PASS",
         "Same title already receipted this session; check for a "
         "duplicate submission." if dup else
         "No earlier receipt with this title this session.")

    statuses = [g["status"] for g in gates]
    verdict = ("NO-GO" if "FAIL" in statuses
               else "CHECK FIRST" if "CHECK" in statuses else "GO")

    conn_status, conn_detail = connector_verify(title, url)
    receipt = {
        "title": title, "url": url, "deadline": deadline,
        "verdict": verdict, "gates": gates,
        "connector": {"status": conn_status, "detail": conn_detail},
        "audited_at": datetime.now(timezone.utc).isoformat(),
        "approval_gate": ("STOP. Nothing has been submitted, posted, "
                          "signed, or paid. A human approves the exact "
                          "outward action before it happens."),
    }
    canonical = json.dumps(
        {k: receipt[k] for k in ("title", "url", "deadline", "verdict", "gates")},
        sort_keys=True)
    receipt["hash"] = hashlib.sha256(canonical.encode()).hexdigest()[:16]
    RECEIPTS.append(receipt)
    return receipt


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Bounty Receipts</title>
<style>
 body{font-family:"Comic Sans MS",cursive,sans-serif;background:repeating-linear-gradient(45deg,#0a5c2e 0 40px,#a31621 40px 80px);color:#111;margin:0;padding:24px}
 .card{background:#fff8dc;border:6px dashed #ffd700;border-radius:24px;max-width:820px;margin:auto;padding:24px;box-shadow:12px 12px 0 #000}
 h1{color:#a31621;text-shadow:3px 3px #ffd700;margin:0}
 .sub{color:#0a5c2e;font-weight:bold}
 label{display:block;margin-top:14px;font-weight:bold}
 input,textarea{width:100%;padding:10px;border:3px solid #0a5c2e;border-radius:10px;background:#fff}
 button{margin-top:18px;background:#ffd700;border:4px solid #a31621;border-radius:14px;padding:12px 22px;font-size:18px;font-weight:bold;cursor:pointer}
 .receipt{background:#fff;border:3px dotted #111;padding:16px;margin-top:20px;font-family:monospace;white-space:pre-wrap}
 .GO{color:#0a5c2e}.NO-GO{color:#a31621}.CHECK{color:#b8860b}
</style></head><body><div class="card">
<h1>🧦 Bounty Receipts 🧦</h1>
<p class="sub">The ugliest sweater in bug bounty. Paste a program, get a
receipt: every gate, its evidence, a hash, and a hard stop before anything
leaves your hands.</p>
<form method="post" action="/audit">
<label>Program title <input name="title" required
 placeholder="e.g. Example Sprint on Intigriti"></label>
<label>Official source URL <input name="url" type="url"
 placeholder="https://official.example/program"></label>
<label>Deadline (YYYY-MM-DD) <input name="deadline" placeholder="2027-01-17"></label>
<label>Raw terms (paste from the official page)
<textarea name="terms" rows="9" required
 placeholder="Critical $25,000. High $5,000. Free to enter..."></textarea></label>
<button type="submit">🧾 Print my receipt</button>
</form>
__RESULT__
<p>Built during Fly.io Hack-mas 2026. Runs on a Sprite, uses a Sprites
connector for live verification, keys stay off the box.</p>
</div></body></html>"""


def render(receipt=None):
    if not receipt:
        return PAGE.replace("__RESULT__", "")
    lines = [f"RECEIPT #{receipt['hash']}  {receipt['audited_at']}",
             f"Program : {receipt['title']}",
             f"Source  : {receipt['url'] or '(none given)'}",
             f"Verdict : {receipt['verdict']}", ""]
    for g in receipt["gates"]:
        lines.append(f"[{g['status']}] {g['gate']}: {g['evidence']}")
    lines += ["",
              f"Connector: {receipt['connector']['status']} - "
              f"{receipt['connector']['detail']}",
              "", receipt["approval_gate"]]
    cls = receipt["verdict"].split()[0]
    block = (f'<div class="receipt"><span class="{cls}">'
             f'{html.escape(chr(10).join(lines))}</span></div>')
    return PAGE.replace("__RESULT__", block)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send(render())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        get = lambda k: form.get(k, [""])[0].strip()
        receipt = audit(get("title"), get("url"), get("terms"),
                        get("deadline"))
        if "application/json" in self.headers.get("Accept", ""):
            self._send(json.dumps(receipt, indent=2),
                       "application/json")
        else:
            self._send(render(receipt))

    def _send(self, body, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Bounty Receipts on :{PORT} "
          f"(connector: {'on' if CONNECTOR_URL else 'offline mode'})")
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
