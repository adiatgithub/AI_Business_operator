"""Local CRM and prospect booking API. Python 3.10+."""
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from intent import classify

DB = os.getenv("CRM_DB", "operator.db")
PORT = int(os.getenv("PORT", "8787"))
BASE = os.getenv("BOOKING_URL", f"http://127.0.0.1:{PORT}").rstrip("/")
MIN = int(os.getenv("MIN_BUDGET", "10000"))
WINDOW = int(os.getenv("MAX_DAYS", "30"))
DELAY = int(os.getenv("REMINDER_SECONDS", "86400"))
IST = timezone(timedelta(hours=5, minutes=30))
LIVE = os.getenv("DELIVERY") == "smtp"


def setup():
    with closing(sqlite3.connect(DB)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS leads(
          id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, message TEXT,
          budget INTEGER, days INTEGER, consent INTEGER, intent TEXT, stage TEXT,
          token TEXT UNIQUE, created INTEGER, slot TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS mail(
          id INTEGER PRIMARY KEY, lead INTEGER, kind TEXT, due INTEGER,
          status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
          body TEXT, channel TEXT, UNIQUE(lead, kind));
        """)


class Problem(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def slots():
    now = datetime.now(IST)
    return [day.replace(hour=h, minute=0, second=0, microsecond=0).isoformat()
            for n in range(1, 9) if (day := now + timedelta(days=n)).weekday() < 5
            for h in (10, 14, 16)][:12]


def intake(db, data, now):
    for field, limit in (("name", 80), ("email", 254), ("message", 2000)):
        value = data.get(field)
        if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or not value.isprintable():
            raise Problem(400, f"Check {field}")
    name, email = data["name"].strip(), data["email"].strip().lower()
    if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
        raise Problem(400, "Check email address")
    for key, maximum in (("budget", 10**10), ("days", 3650)):
        if type(data.get(key)) is not int or not 0 <= data[key] <= maximum:
            raise Problem(400, f"Check {key}")
    if type(data.get("consent")) is not bool:
        raise Problem(400, "Consent must be true or false")
    message = data["message"]
    intent = classify(message)
    if not data["consent"] or re.search(r"\b(unsubscribe|stop|remove me|do not contact|don't contact|opt out)\b", message, re.I):
        stage = "Suppressed"
    elif intent != "sales" or re.search(r"\b(no|not|never|don't)\b", message, re.I):
        stage = "Review"
    elif data["budget"] < MIN or data["days"] > WINDOW:
        stage = "Nurture"
    else:
        stage = "Qualified"
    old = db.execute("SELECT id,stage FROM leads WHERE email=?", (email,)).fetchone()
    if old:
        if stage == "Suppressed":
            suppress(db, old["id"])
            return dict(id=old["id"], stage="Booked" if old["stage"] == "Booked" else stage, duplicate=True)
        return dict(old, duplicate=True)
    lead = db.execute("INSERT INTO leads VALUES(NULL,?,?,?,?,?,?,?,?,?,?,NULL)",
                      (name, email, message, data["budget"], data["days"], data["consent"],
                       intent, stage, secrets.token_urlsafe(24), now)).lastrowid
    if stage == "Qualified":
        for kind, due in (("Invitation", now), ("Reminder", now + DELAY)):
            db.execute("INSERT INTO mail(lead,kind,due,channel) VALUES(?,?,?,?)",
                       (lead, kind, due, "smtp" if LIVE else "preview"))
    return dict(id=lead, stage=stage, duplicate=False)


def suppress(db, lead):
    db.execute("UPDATE leads SET consent=0,stage=CASE WHEN slot IS NULL THEN 'Suppressed' ELSE stage END WHERE id=?", (lead,))
    db.execute("UPDATE mail SET status='cancelled' WHERE lead=? AND status='pending'", (lead,))


def deliver(row, body):
    if row["channel"] == "preview":
        return "preview"
    if not LIVE or not BASE.startswith("https://"):
        raise ValueError("SMTP requires an HTTPS booking URL and explicit activation")
    msg = EmailMessage()
    msg["To"], msg["From"] = row["email"], os.environ["SMTP_FROM"]
    msg["Subject"] = row["kind"] + " | 30-minute consultation"
    msg.set_content(body)
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], 465, context=ssl.create_default_context(), timeout=5) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)
    return "sent"


def tick(db, now):
    row = db.execute("""SELECT m.*,l.name,l.email,l.token FROM mail m JOIN leads l ON l.id=m.lead
        WHERE m.status='pending' AND m.due<=? AND l.stage='Qualified'
        AND (m.kind='Invitation' OR EXISTS(
            SELECT 1 FROM mail i WHERE i.lead=m.lead AND i.kind='Invitation'
            AND i.status IN ('sent','preview'))) ORDER BY m.due,m.id LIMIT 1""", (now,)).fetchone()
    if not row:
        return {}
    intro = "Thanks for your inquiry." if row["kind"] == "Invitation" else "Still interested in a consultation?"
    body = f"Hi {row['name']}, {intro} Choose a 30-minute call or opt out here:\n{BASE}/meet/{row['token']}"
    try:
        status = deliver(row, body)
    except (OSError, smtplib.SMTPException, ValueError, KeyError):
        status = "failed" if row["attempts"] >= 2 else "pending"
    db.execute("UPDATE mail SET status=?, attempts=attempts+1, body=?, due=? WHERE id=?",
               (status, body, now + 60 * 2**row["attempts"], row["id"]))
    if row["kind"] == "Invitation":
        if status == "failed":
            db.execute("UPDATE mail SET status='cancelled' WHERE lead=? AND kind='Reminder'", (row["lead"],))
        elif status != "pending":
            db.execute("UPDATE mail SET due=? WHERE lead=? AND kind='Reminder'", (now + DELAY, row["lead"]))
    return dict(status=status)


def route(db, method, path, data, now):
    if path == "/tick":
        return tick(db, now)
    if method == "POST" and path == "/api/leads":
        return intake(db, data, now)
    if method == "GET" and path == "/api/crm":
        return dict(leads=[dict(r) for r in db.execute("SELECT id,name,email,intent,stage,budget,days,slot,message FROM leads ORDER BY id DESC")],
                    mail=[dict(r) for r in db.execute("""SELECT m.*,l.name FROM mail m JOIN leads l ON l.id=m.lead ORDER BY m.id DESC""")],
                    live=LIVE, delay=DELAY)
    if re.fullmatch(r"/api/meet/[\w-]+", path):
        row = db.execute("SELECT * FROM leads WHERE token=?", (path.split("/")[-1],)).fetchone()
        if not row:
            raise Problem(404, "Invalid invitation")
        if method == "GET":
            taken = {r[0] for r in db.execute("SELECT slot FROM leads WHERE slot IS NOT NULL")}
            return dict(stage=row["stage"], slot=row["slot"], available=[s for s in slots() if s not in taken] if row["stage"] == "Qualified" else [])
        if data.get("unsubscribe") is True:
            suppress(db, row["id"])
            return dict(ok=True)
        elif row["slot"] and row["slot"] == data.get("slot"):
            return dict(slot=row["slot"])
        elif row["stage"] != "Qualified" or data.get("slot") not in slots():
            raise Problem(409, "Invitation inactive or time unavailable")
        else:
            try:
                db.execute("UPDATE leads SET slot=?,stage='Booked' WHERE id=?", (data["slot"], row["id"]))
            except sqlite3.IntegrityError:
                raise Problem(409, "Time just taken. Select another slot.")
        db.execute("UPDATE mail SET status='cancelled' WHERE lead=? AND status='pending'", (row["id"],))
        return dict(ok=True)
    raise Problem(404, "Unknown route")


def run(method, path, data=None, now=None):
    with closing(sqlite3.connect(DB, timeout=15)) as db, db:
        db.row_factory = sqlite3.Row
        if method != "GET":
            db.execute("BEGIN IMMEDIATE")
        return route(db, method, path, data or {}, int(time.time()) if now is None else now)


def worker():
    while True:
        try:
            if run("WORK", "/tick"):
                continue
        except Exception as exc:
            print("Worker error", type(exc).__name__, flush=True)
        time.sleep(1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # booking links contain bearer tokens

    def handle_request(self):
        code, mime = 200, "application/json"
        try:
            if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
                raise Problem(403, "Invalid host")
            if self.command == "GET" and (self.path == "/" or self.path.startswith("/meet/")):
                raw = Path(__file__).with_name("index.html").read_bytes()
                mime = "text/html"
            else:
                data = {}
                if self.path == "/tick":
                    raise Problem(404, "Unknown route")
                if self.command == "POST":
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 16384 or self.headers.get_content_type() != "application/json":
                        raise Problem(400, "Expected JSON up to 16 KB")
                    data = json.loads(self.rfile.read(size))
                    if not isinstance(data, dict):
                        raise ValueError
                raw = json.dumps(run(self.command, self.path, data)).encode()
        except Problem as exc:
            code, raw = exc.code, json.dumps(dict(error=str(exc))).encode()
        except (ValueError, RecursionError):
            code, raw = 400, b'{"error":"Invalid JSON"}'
        except sqlite3.Error:
            code, raw = 503, b'{"error":"Database unavailable. Retry later."}'
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = handle_request


if __name__ == "__main__":
    setup()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=worker, daemon=True).start()
    print(f"CRM at http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
