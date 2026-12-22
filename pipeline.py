"""Local CRM and prospect booking API. Python 3.10+."""

import hashlib
import os
import re
import secrets
import smtplib
import ssl
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import sqlalchemy as sa

import storage
from intent import classify

DB = os.getenv("RELAY_DATABASE_URL") or os.getenv("CRM_DB", "operator.db")
PORT = int(os.getenv("PORT", "8787"))
BASE = os.getenv("BOOKING_URL", f"http://127.0.0.1:{PORT}").rstrip("/")
MIN = int(os.getenv("MIN_BUDGET", "10000"))
WINDOW = int(os.getenv("MAX_DAYS", "30"))
DELAY = int(os.getenv("REMINDER_SECONDS", "86400"))
IST = timezone(timedelta(hours=5, minutes=30))
LIVE = os.getenv("DELIVERY") == "smtp"


def setup():
    storage.initialize(DB)


class Problem(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def slots():
    now = datetime.now(IST)
    return [day.replace(hour=h, minute=0, second=0, microsecond=0).isoformat()
            for n in range(1, 9) if (day := now + timedelta(days=n)).weekday() < 5
            for h in (10, 14, 16)][:12]


def assess(data):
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
    return dict(name=name, email=email, message=message, budget=data["budget"], days=data["days"],
                consent=int(stage != "Suppressed"), intent=intent, stage=stage)


def intake(db, leads, mail, scope, workspace, data, now):
    values = assess(data)
    email, stage = values["email"], values["stage"]
    old = db.execute(sa.select(leads.c.id, leads.c.stage).where(
        scope, leads.c.email == email).with_for_update()).mappings().first()
    if old:
        if stage == "Suppressed":
            suppress(db, leads, mail, old["id"])
            return dict(id=old["id"], stage="Booked" if old["stage"] == "Booked" else stage, duplicate=True)
        return dict(old, duplicate=True)
    values.update(token=secrets.token_urlsafe(24), created=now)
    if workspace:
        values["workspace_id"] = workspace
    lead = db.execute(leads.insert().values(**values)).inserted_primary_key[0]
    if stage == "Qualified":
        queue(db, mail, lead, now)
    return dict(id=lead, stage=stage, duplicate=False)


def queue(db, mail, lead, now):
    existing = dict(db.execute(sa.select(mail.c.kind, mail.c.status).where(mail.c.lead == lead)).all())
    for kind, due in (("Invitation", now), ("Reminder", now + DELAY)):
        if kind not in existing:
            db.execute(mail.insert().values(lead=lead, kind=kind, due=due,
                                            channel="smtp" if LIVE else "preview"))
        elif existing[kind] == "cancelled" and existing.get("Invitation") != "failed":
            db.execute(mail.update().where(mail.c.lead == lead, mail.c.kind == kind)
                       .values(status="pending", due=due))


VISIBLE = ("id", "name", "email", "intent", "stage", "budget", "days", "slot", "message", "consent", "created")


def revision(row):
    return hashlib.sha256(repr(tuple(row[k] for k in VISIBLE)).encode()).hexdigest()


def edit(db, leads, mail, row, data, now):
    if revision(row) != data["revision"]:
        raise Problem(409, "Lead changed. Close and reopen the editor.")
    values = assess(data)
    target = data["stage"]
    address_changed = values["email"] != row["email"]
    locked = row["stage"] == "Suppressed" or not row["consent"]
    if locked and (address_changed or target == "Qualified"):
        raise Problem(409, "This contact has opted out. Outreach is disabled.")
    if row["slot"] and target != "Keep":
        raise Problem(409, "Booked appointments must be managed from Appointments.")
    if locked or values["stage"] == "Suppressed":
        if target == "Qualified":
            raise Problem(409, "Qualification requires consent and no opt-out request.")
        values.update(consent=0, stage="Booked" if row["slot"] else "Suppressed")
    elif target != "Automatic":
        values["stage"] = row["stage"] if target == "Keep" else target
    lead = row["id"]
    if address_changed:
        if db.scalar(sa.select(mail.c.id).where(mail.c.lead == lead, mail.c.status == "sent")):
            raise Problem(409, "An invitation was sent. Use a separate lead for the new address.")
        values["token"] = secrets.token_urlsafe(24)
        # Old previews contain the previous recipient's private booking link.
        db.execute(mail.delete().where(mail.c.lead == lead))
    try:
        db.execute(leads.update().where(leads.c.id == lead).values(**values))
    except sa.exc.IntegrityError:
        raise Problem(409, "This email is already assigned to another lead.")
    if values["stage"] != "Qualified":
        cancel(db, mail, lead)
    elif row["stage"] != "Qualified" or address_changed:
        queue(db, mail, lead, now)
    return dict(id=lead, stage=values["stage"])


def cancel(db, mail, lead):
    db.execute(mail.update().where(mail.c.lead == lead, mail.c.status == "pending")
               .values(status="cancelled"))


def suppress(db, leads, mail, lead):
    db.execute(leads.update().where(leads.c.id == lead).values(
        consent=0, stage=sa.case((leads.c.slot.is_(None), "Suppressed"), else_=leads.c.stage)))
    cancel(db, mail, lead)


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


def tick(db, leads, mail, now):
    invitation = mail.alias()
    delivered = sa.exists().where(invitation.c.lead == mail.c.lead,
                                  invitation.c.kind == "Invitation",
                                  invitation.c.status.in_(["sent", "preview"]))
    stmt = (sa.select(mail, leads.c.name, leads.c.email, leads.c.token)
            .join(leads, leads.c.id == mail.c.lead)
            .where(mail.c.status == "pending", mail.c.due <= now, leads.c.stage == "Qualified",
                   sa.or_(mail.c.kind == "Invitation", delivered))
            .order_by(mail.c.due, mail.c.id).limit(1).with_for_update(skip_locked=True))
    row = db.execute(stmt).mappings().first()
    if not row:
        return {}
    intro = "Thanks for your inquiry." if row["kind"] == "Invitation" else "Still interested in a consultation?"
    body = f"Hi {row['name']}, {intro} Choose a 30-minute call or opt out here:\n{BASE}/meet/{row['token']}"
    try:
        status = deliver(row, body)
    except (OSError, smtplib.SMTPException, ValueError, KeyError):
        status = "failed" if row["attempts"] >= 2 else "pending"
    db.execute(mail.update().where(mail.c.id == row["id"]).values(
        status=status, attempts=row["attempts"] + 1, body=body, due=now + 60 * 2**row["attempts"]))
    if row["kind"] == "Invitation":
        if status == "failed":
            cancel(db, mail, row["lead"])
        elif status != "pending":
            db.execute(mail.update().where(mail.c.lead == row["lead"], mail.c.kind == "Reminder")
                       .values(due=now + DELAY))
    return dict(status=status)


def available(db, leads, scope):
    taken = set(db.scalars(sa.select(leads.c.slot).where(scope, leads.c.slot.is_not(None))))
    return [s for s in slots() if s not in taken]


def booking(db, leads, mail, method, token, data):
    stmt = sa.select(leads).where(leads.c.token == token)
    row = db.execute(stmt if method == "GET" else stmt.with_for_update()).mappings().first()
    if not row:
        raise Problem(404, "Invalid invitation")
    if method == "GET":
        scope = leads.c.workspace_id == row["workspace_id"] if "workspace_id" in row else sa.true()
        return dict(stage=row["stage"], slot=row["slot"],
                    available=available(db, leads, scope) if row["stage"] in ("Qualified", "Booked") else [])
    if data.get("unsubscribe") is True:
        suppress(db, leads, mail, row["id"])
        return dict(ok=True)
    return reserve(db, leads, mail, row, data)


def reserve(db, leads, mail, row, data):
    if row["slot"] and row["slot"] == data.get("slot"):
        return dict(slot=row["slot"])
    if row["slot"]:
        if row["slot"] != data.get("previous") or datetime.fromisoformat(row["slot"]) <= datetime.now(IST):
            raise Problem(409, "Appointment changed or already started. Refresh and check the current time.")
    elif row["stage"] != "Qualified" or data.get("previous") is not None:
        raise Problem(409, "Invitation inactive or appointment changed")
    if data.get("slot") not in slots():
        raise Problem(409, "Invitation inactive or time unavailable")
    try:
        db.execute(leads.update().where(leads.c.id == row["id"]).values(slot=data["slot"], stage="Booked"))
    except sa.exc.IntegrityError:
        raise Problem(409, "Time just taken. Select another slot.")
    cancel(db, mail, row["id"])
    return dict(ok=True)


def run(method, path, data=None, now=None, *, workspace=None, owner="operator"):
    now = int(time.time()) if now is None else now
    data = data or {}
    with storage.transaction(DB, method != "GET") as (db, leads, mail):
        if method == "WORK" and path == "/tick":
            return tick(db, leads, mail, now)
        if re.fullmatch(r"/api/meet/[a-zA-Z0-9_-]+", path):
            return booking(db, leads, mail, method, path.split("/")[-1], data)
        shared = "workspace_id" in leads.c
        ws = storage.workspaces
        if path == "/api/workspaces" and method == "POST":
            if not shared:
                raise Problem(409, "Workspace creation requires PostgreSQL")
            name = data["name"].strip()
            if not name or len(name) > 80 or not name.isprintable():
                raise Problem(400, "Enter a workspace name of up to 80 characters")
            try:
                key = db.execute(ws.insert().values(owner=owner, name=name)).inserted_primary_key[0]
            except sa.exc.IntegrityError:
                raise Problem(409, "Workspace already exists")
            return dict(id=key, name=name)
        if path == "/api/workspaces" and method == "GET":
            choices = [dict(r) for r in db.execute(sa.select(ws.c.id, ws.c.name)
                       .where(ws.c.owner == owner).order_by(ws.c.id)).mappings()] if shared else [
                           dict(id=0, name="Local CRM")]
            return dict(workspaces=choices, shared=shared)
        scope = sa.true()
        if shared:
            authorized = sa.select(ws.c.id).where(ws.c.owner == owner).order_by(ws.c.id).limit(1)
            if workspace is not None:
                authorized = authorized.where(ws.c.id == workspace)
            if method == "POST":
                authorized = authorized.with_for_update()
            workspace = db.scalar(authorized)
            if workspace is None:
                raise Problem(404, "Workspace unavailable")
            scope = leads.c.workspace_id == workspace
        elif workspace not in (None, 0):
            raise Problem(404, "Workspace unavailable")
        if method == "POST" and path == "/api/leads":
            return intake(db, leads, mail, scope, workspace, data, now)
        match = re.fullmatch(r"/api/leads/(\d+)(/reschedule)?", path)
        if method == "POST" and match:
            row = db.execute(sa.select(leads).where(scope, leads.c.id == int(match[1]))
                             .with_for_update()).mappings().first()
            if not row:
                raise Problem(404, "Lead unavailable")
            if match[2]:
                return reserve(db, leads, mail, row, data)
            return edit(db, leads, mail, row, data, now)
        if method == "GET" and path == "/api/crm":
            contacts = sa.select(*(leads.c[k] for k in VISIBLE)).where(scope).order_by(leads.c.id.desc())
            messages = sa.select(mail, leads.c.name).join(leads).where(scope).order_by(mail.c.id.desc())
            return dict(leads=[dict(r, revision=revision(r)) for r in db.execute(contacts).mappings()],
                        available=available(db, leads, scope),
                        mail=[dict(r) for r in db.execute(messages).mappings()], live=LIVE, delay=DELAY)
        raise Problem(404, "Unknown route")


def worker(stop):
    while not stop.is_set():
        try:
            if run("WORK", "/tick"):
                continue
        except Exception as exc:
            print("Worker error", type(exc).__name__, flush=True)
        stop.wait(1)
