from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import string
import sqlite3
import time
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from db_compat import USE_POSTGRES, open_db

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

APP_NAME = os.getenv("APP_NAME", "RevenueSeal").strip() or "RevenueSeal"
APP_TAGLINE = os.getenv("APP_TAGLINE", "Seal the leaks. Recover the revenue.").strip()
DB_PATH = Path(os.getenv("REVENUESEAL_DB", ROOT / "data" / "revenueseal.db"))
STATIC = ROOT / "static"
DEMO_MODE = os.getenv("DEMO_MODE", "true").lower() in {"1", "true", "yes", "on"}
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "owner")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "demo" if DEMO_MODE else "")
INGEST_API_KEY = os.getenv("INGEST_API_KEY", "")
ENABLE_REVIEW_REQUESTS = os.getenv("ENABLE_REVIEW_REQUESTS", "true").lower() in {"1", "true", "yes", "on"}
TWILIO_VALIDATE_SIGNATURE = os.getenv("TWILIO_VALIDATE_SIGNATURE", "true").lower() in {"1", "true", "yes", "on"}
IS_VERCEL = bool(os.getenv("VERCEL"))
CRON_SECRET = os.getenv("CRON_SECRET", "")

security = HTTPBasic(auto_error=False)
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).replace(microsecond=0).isoformat()


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def db():
    return open_db(DB_PATH)


def ensure_column(conn: sqlite3.Connection, table: str, name: str, sql_type: str, default_sql: str = "") -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if name not in cols:
        suffix = f" DEFAULT {default_sql}" if default_sql else ""
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}{suffix}")


def init_db() -> None:
    defaults = {
        "business_name": os.getenv("BUSINESS_NAME", "Acme Service Co."),
        "booking_url": os.getenv("BOOKING_URL", "https://example.com/book"),
        "review_url": os.getenv("REVIEW_URL", "https://example.com/review"),
        "owner_email": os.getenv("OWNER_EMAIL", "owner@example.com"),
    }
    if USE_POSTGRES:
        with db() as conn:
            for k, v in defaults.items():
                conn.execute(
                    "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                    (k, v),
                )
        return

    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT,
                email TEXT,
                source TEXT NOT NULL DEFAULT 'website',
                need TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                estimated_value REAL NOT NULL DEFAULT 0,
                won_value REAL NOT NULL DEFAULT 0,
                recovered INTEGER NOT NULL DEFAULT 0,
                consent_sms INTEGER NOT NULL DEFAULT 0,
                consent_at TEXT,
                consent_source TEXT,
                opted_out INTEGER NOT NULL DEFAULT 0,
                last_inbound_at TEXT,
                last_outbound_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                due_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                direction TEXT NOT NULL DEFAULT 'outbound',
                task_kind TEXT,
                body TEXT NOT NULL,
                delivery TEXT NOT NULL,
                provider_id TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (lead_id) REFERENCES leads(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_name TEXT NOT NULL,
                admin_email TEXT NOT NULL UNIQUE,
                plan TEXT NOT NULL DEFAULT 'pilot',
                stripe_customer_id TEXT,
                stripe_subscription_id TEXT,
                billing_status TEXT NOT NULL DEFAULT 'unconfigured',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                detail TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stripe_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                processed_at TEXT NOT NULL
            );
            """
        )
        # Migrate databases created by the original MVP.
        ensure_column(conn, "leads", "recovered", "INTEGER", "0")
        ensure_column(conn, "leads", "consent_at", "TEXT")
        ensure_column(conn, "leads", "consent_source", "TEXT")
        ensure_column(conn, "leads", "last_inbound_at", "TEXT")
        ensure_column(conn, "leads", "last_outbound_at", "TEXT")
        ensure_column(conn, "messages", "task_kind", "TEXT")
        ensure_column(conn, "messages", "provider_id", "TEXT")

        for k, v in defaults.items():
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def audit(event_type: str, detail: str = "") -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO audit_events(event_type,detail,created_at) VALUES(?,?,?)",
            (event_type, detail[:2000], iso()),
        )


def get_setting(key: str, default: str = "") -> str:
    with db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def rate_limit(key: str, max_hits: int = 10, window_seconds: int = 600) -> None:
    now = time.time()
    bucket = _rate_buckets[key]
    while bucket and bucket[0] < now - window_seconds:
        bucket.popleft()
    if len(bucket) >= max_hits:
        raise HTTPException(429, "Too many requests. Please try again later.")
    bucket.append(now)


def require_admin(credentials: HTTPBasicCredentials | None = Depends(security)) -> str:
    if not credentials:
        raise HTTPException(401, "Admin sign-in required", headers={"WWW-Authenticate": "Basic"})
    good_user = secrets.compare_digest(credentials.username.encode(), ADMIN_USERNAME.encode())
    good_pass = secrets.compare_digest(credentials.password.encode(), ADMIN_PASSWORD.encode())
    if not (good_user and good_pass):
        raise HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": "Basic"})
    return credentials.username


def require_ingest_key(x_ingest_key: str | None = Header(default=None)) -> None:
    if DEMO_MODE and not INGEST_API_KEY:
        return
    if not INGEST_API_KEY:
        raise HTTPException(503, "INGEST_API_KEY is not configured")
    if not x_ingest_key or not secrets.compare_digest(x_ingest_key, INGEST_API_KEY):
        raise HTTPException(401, "Invalid ingest API key")


def normalize_phone(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    plus = raw.startswith("+")
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 10 and not plus:
        return "+1" + digits
    return ("+" if plus else "") + digits


def clean_text(value: str, max_len: int) -> str:
    return " ".join((value or "").strip().split())[:max_len]


def validate_contact(phone: str, email: str) -> None:
    if not phone and not email:
        raise HTTPException(400, "A phone number or email address is required")
    if email and ("@" not in email or len(email) > 254):
        raise HTTPException(400, "Enter a valid email address")


def lead_dict(row: sqlite3.Row) -> dict:
    return dict(row)


def find_recent_duplicate(phone: str, email: str, source: str) -> int | None:
    cutoff = iso(utcnow() - timedelta(minutes=10))
    with db() as conn:
        row = conn.execute(
            """
            SELECT id FROM leads
            WHERE created_at>=? AND source=? AND ((?<>'' AND phone=?) OR (?<>'' AND lower(email)=lower(?)))
            ORDER BY id DESC LIMIT 1
            """,
            (cutoff, source, phone, phone, email, email),
        ).fetchone()
    return int(row["id"]) if row else None


def create_lead_record(payload: dict) -> int:
    name = clean_text(payload.get("name") or "Unknown caller", 100) or "Unknown caller"
    phone = normalize_phone(payload.get("phone") or "")
    email = clean_text(payload.get("email") or "", 254).lower()
    source = clean_text(payload.get("source") or "website", 50) or "website"
    need = clean_text(payload.get("need") or "", 1000)
    validate_contact(phone, email)

    dup = find_recent_duplicate(phone, email, source)
    if dup:
        return dup

    now = iso()
    consent = bool(payload.get("consent_sms"))
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO leads(
              name,phone,email,source,need,status,estimated_value,recovered,
              consent_sms,consent_at,consent_source,created_at,updated_at
            ) VALUES(?,?,?,?,?,'new',?,0,?,?,?,?,?)
            """,
            (
                name,
                phone,
                email,
                source,
                need,
                max(0, float(payload.get("estimated_value") or 0)),
                1 if consent else 0,
                now if consent else None,
                clean_text(payload.get("consent_source") or source, 100) if consent else None,
                now,
                now,
            ),
        )
        lead_id = int(cur.lastrowid)
    schedule_default_followups(lead_id)
    audit("lead_created", f"lead_id={lead_id};source={source}")
    return lead_id


def schedule_task(lead_id: int, kind: str, due: datetime) -> int:
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM tasks WHERE lead_id=? AND kind=? AND status IN ('pending','processing','done') LIMIT 1",
            (lead_id, kind),
        ).fetchone()
        if existing:
            return int(existing["id"])
        cur = conn.execute(
            "INSERT INTO tasks(lead_id,kind,due_at,status,created_at) VALUES(?,?,?,'pending',?)",
            (lead_id, kind, iso(due), iso()),
        )
        return int(cur.lastrowid)


def schedule_default_followups(lead_id: int) -> None:
    now = utcnow()
    for kind, due in [
        ("instant_response", now),
        ("followup_1h", now + timedelta(hours=1)),
        ("followup_24h", now + timedelta(hours=24)),
        ("followup_72h", now + timedelta(hours=72)),
    ]:
        schedule_task(lead_id, kind, due)


def fetch_lead(lead_id: int) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Lead not found")
    return lead_dict(row)


def fallback_message(lead: dict, kind: str) -> str:
    first = (lead.get("name") or "there").strip().split()[0]
    business = get_setting("business_name", "our team")
    booking = get_setting("booking_url", "")
    review = get_setting("review_url", "")
    need = (lead.get("need") or "your request").strip()

    messages = {
        "instant_response": f"Hi {first} — this is {business}. We got your message about {need}. I can help get you taken care of.",
        "followup_1h": f"Hi {first}, just making sure you saw our message. Want me to help with the next step on {need}?",
        "followup_24h": f"Hi {first}, checking back on {need}. If you still need help, reply here and we'll make it easy.",
        "followup_72h": f"Last check-in, {first}: if {need} is still on your list, we're ready when you are.",
        "quote_followup_24h": f"Hi {first}, checking in on the quote for {need}. Any questions I can help clear up?",
        "quote_followup_72h": f"Hi {first}, one last follow-up on your quote for {need}. Reply here if you'd like to move forward or have a question.",
        "review_request": f"Thanks again for choosing {business}, {first}. If we earned it, would you mind leaving us a quick review?",
        "reactivation": f"Hi {first} — it's {business}. It's been a while. If there's anything we can help with, reply here and we'll take care of you.",
    }
    msg = messages.get(kind, f"Hi {first} — this is {business}. Following up on {need}.")
    if booking and kind in {"instant_response", "followup_1h"}:
        msg += f" You can also book here: {booking}"
    if review and kind == "review_request":
        msg += f" {review}"
    return msg


def ai_message(lead: dict, kind: str) -> str:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        return fallback_message(lead, kind)
    try:
        from openai import OpenAI

        client = OpenAI(api_key=key)
        prompt = f"""
Write ONE concise customer follow-up message for a small business.
Rules:
- under 320 characters
- friendly and plainspoken
- no fake urgency
- no discounts unless explicitly supplied
- never claim a human completed an action that did not happen
- do not mention AI
- make replies easy
- identify the business naturally when appropriate

Business: {get_setting('business_name')}
Lead first name: {(lead.get('name') or 'there').split()[0]}
Need: {lead.get('need') or 'general inquiry'}
Sequence step: {kind}
Booking URL: {get_setting('booking_url')}
Review URL: {get_setting('review_url')}
""".strip()
        resp = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-5.6"),
            input=prompt,
            store=False,
        )
        text = (resp.output_text or "").strip()
        return text[:480] if text else fallback_message(lead, kind)
    except Exception as exc:
        audit("ai_fallback", str(exc)[:500])
        return fallback_message(lead, kind)


def send_sms(phone: str, body: str) -> tuple[str, str]:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    messaging_service = os.getenv("TWILIO_MESSAGING_SERVICE_SID", "").strip()
    if not (sid and token and phone and (from_number or messaging_service)):
        return "simulated", "No live SMS credentials configured"

    form = {"To": phone, "Body": body}
    if messaging_service:
        form["MessagingServiceSid"] = messaging_service
    else:
        form["From"] = from_number
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=data,
        method="POST",
    )
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            payload = json.loads(response.read().decode())
        return "sent", payload.get("sid", "sent")
    except Exception as exc:
        return "failed", str(exc)[:300]


def send_email(to_email: str, subject: str, body: str) -> tuple[str, str]:
    key = os.getenv("SENDGRID_API_KEY", "").strip()
    from_email = os.getenv("SENDGRID_FROM_EMAIL", "").strip()
    if not (key and from_email and to_email):
        return "simulated", "No live email credentials configured"
    payload = {
        "personalizations": [{"to": [{"email": to_email}]}],
        "from": {"email": from_email},
        "subject": subject,
        "content": [{"type": "text/plain", "value": body}],
    }
    req = urllib.request.Request(
        "https://api.sendgrid.com/v3/mail/send",
        data=json.dumps(payload).encode(),
        method="POST",
    )
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return "sent", f"HTTP {response.status}"
    except Exception as exc:
        return "failed", str(exc)[:300]


def log_message(
    lead_id: int,
    channel: str,
    body: str,
    delivery: str,
    direction: str = "outbound",
    task_kind: str | None = None,
    provider_id: str | None = None,
) -> None:
    now = iso()
    with db() as conn:
        conn.execute(
            "INSERT INTO messages(lead_id,channel,direction,task_kind,body,delivery,provider_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (lead_id, channel, direction, task_kind, body, delivery, provider_id, now),
        )
        field = "last_outbound_at" if direction == "outbound" else "last_inbound_at"
        conn.execute(f"UPDATE leads SET {field}=?, updated_at=? WHERE id=?", (now, now, lead_id))


def claim_task(task_id: int) -> sqlite3.Row | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row or row["status"] not in {"pending", "failed"} or row["attempts"] >= 3:
            return None
        cur = conn.execute(
            "UPDATE tasks SET status='processing' WHERE id=? AND status IN ('pending','failed')",
            (task_id,),
        )
        return row if cur.rowcount == 1 else None


def process_task(task_id: int) -> dict:
    task = claim_task(task_id)
    if not task:
        return {"task_id": task_id, "status": "skipped"}

    lead = fetch_lead(task["lead_id"])
    if lead["status"] in {"won", "lost"} or lead["opted_out"]:
        with db() as conn:
            conn.execute("UPDATE tasks SET status='cancelled', completed_at=? WHERE id=?", (iso(), task_id))
        return {"task_id": task_id, "status": "cancelled"}

    body = ai_message(lead, task["kind"])
    channel = "sms" if lead.get("phone") and lead.get("consent_sms") and not lead.get("opted_out") else "email"
    if channel == "sms":
        delivery, detail = send_sms(lead["phone"], body)
    elif lead.get("email"):
        delivery, detail = send_email(lead["email"], "Quick follow-up", body)
    else:
        delivery, detail = "simulated", "No reachable channel"

    log_message(lead["id"], channel, body, delivery, task_kind=task["kind"], provider_id=detail if delivery == "sent" else None)
    status = "done" if delivery in {"sent", "simulated"} else "failed"
    now = utcnow()
    with db() as conn:
        if status == "done":
            conn.execute(
                "UPDATE tasks SET status='done', attempts=attempts+1, last_error='', completed_at=? WHERE id=?",
                (iso(now), task_id),
            )
        else:
            conn.execute(
                "UPDATE tasks SET status='failed', attempts=attempts+1, last_error=?, due_at=?, completed_at=NULL WHERE id=?",
                (detail, iso(now + timedelta(minutes=5)), task_id),
            )
        if task["kind"] == "instant_response" and lead["status"] == "new":
            conn.execute("UPDATE leads SET status='contacted', updated_at=? WHERE id=?", (iso(now), lead["id"]))
    return {"task_id": task_id, "status": status, "delivery": delivery, "detail": detail}


def run_due_tasks(limit: int = 50) -> list[dict]:
    now = iso()
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM tasks
            WHERE status IN ('pending','failed') AND attempts<3 AND due_at<=?
            ORDER BY due_at LIMIT ?
            """,
            (now, limit),
        ).fetchall()
    return [process_task(r["id"]) for r in rows]


async def scheduler_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_due_tasks)
        except Exception as exc:
            print(f"{APP_NAME} scheduler error:", exc)
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if not DEMO_MODE and (not ADMIN_PASSWORD or ADMIN_PASSWORD.lower() in {"demo", "changeme", "password"}):
        raise RuntimeError("Set a strong ADMIN_PASSWORD before running with DEMO_MODE=false")
    task = None if IS_VERCEL else asyncio.create_task(scheduler_loop())
    yield
    if task:
        task.cancel()


app = FastAPI(title=APP_NAME, version="0.4.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class LeadIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = ""
    email: str = ""
    need: str = Field(default="", max_length=1000)
    source: str = Field(default="api", max_length=50)
    estimated_value: float = Field(default=0, ge=0)
    consent_sms: bool = False


class LeadUpdate(BaseModel):
    status: Optional[str] = None
    estimated_value: Optional[float] = Field(default=None, ge=0)
    won_value: Optional[float] = Field(default=None, ge=0)
    recovered: Optional[bool] = None


@app.get("/", response_class=HTMLResponse)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(_: str = Depends(require_admin)):
    return FileResponse(STATIC / "dashboard.html")


@app.get("/privacy", response_class=HTMLResponse)
def privacy():
    return FileResponse(STATIC / "privacy.html")


@app.get("/terms", response_class=HTMLResponse)
def terms():
    return FileResponse(STATIC / "terms.html")


@app.get("/health")
def health():
    return {"ok": True, "service": APP_NAME, "version": "0.4.0", "time": iso()}


@app.get("/api/config")
def public_config():
    return {
        "app_name": APP_NAME,
        "tagline": APP_TAGLINE,
        "business_name": get_setting("business_name"),
        "demo_mode": DEMO_MODE,
        "integrations": {
            "ai": bool(os.getenv("OPENAI_API_KEY")),
            "sms": bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN") and (os.getenv("TWILIO_FROM_NUMBER") or os.getenv("TWILIO_MESSAGING_SERVICE_SID"))),
            "email": bool(os.getenv("SENDGRID_API_KEY") and os.getenv("SENDGRID_FROM_EMAIL")),
            "billing": bool(os.getenv("STRIPE_SECRET_KEY")),
        },
    }


@app.post("/lead")
def lead_form(
    request: Request,
    name: str = Form(...),
    phone: str = Form(""),
    email: str = Form(""),
    need: str = Form(""),
    estimated_value: float = Form(0),
    consent_sms: Optional[str] = Form(None),
    website: str = Form(""),
):
    rate_limit(f"lead:{request.client.host if request.client else 'unknown'}")
    if website:  # Honeypot: pretend success for bots.
        return RedirectResponse(url="/?thanks=1", status_code=303)
    lead_id = create_lead_record(
        {
            "name": name,
            "phone": phone,
            "email": email,
            "need": need,
            "source": "website",
            "estimated_value": estimated_value,
            "consent_sms": bool(consent_sms),
            "consent_source": "website_form",
        }
    )
    run_due_tasks()
    return RedirectResponse(url=f"/?thanks={lead_id}", status_code=303)


@app.post("/api/leads")
def api_create_lead(payload: LeadIn, _: None = Depends(require_ingest_key)):
    lead_id = create_lead_record({**payload.model_dump(), "consent_source": "api"})
    result = run_due_tasks()
    return {"lead": fetch_lead(lead_id), "automation": result}


@app.get("/api/leads")
def api_leads(limit: int = 100, _: str = Depends(require_admin)):
    with db() as conn:
        rows = conn.execute("SELECT * FROM leads ORDER BY id DESC LIMIT ?", (min(limit, 500),)).fetchall()
    return [dict(r) for r in rows]


@app.patch("/api/leads/{lead_id}")
def api_update_lead(lead_id: int, payload: LeadUpdate, _: str = Depends(require_admin)):
    lead = fetch_lead(lead_id)
    fields, vals = [], []
    data = payload.model_dump(exclude_none=True)
    allowed_status = {"new", "contacted", "qualified", "quoted", "won", "lost"}
    if "status" in data:
        if data["status"] not in allowed_status:
            raise HTTPException(400, f"status must be one of {sorted(allowed_status)}")
        fields.append("status=?")
        vals.append(data["status"])
    for key in ("estimated_value", "won_value"):
        if key in data:
            fields.append(f"{key}=?")
            vals.append(float(data[key]))
    if "recovered" in data:
        fields.append("recovered=?")
        vals.append(1 if data["recovered"] else 0)

    if data.get("status") == "won" and "recovered" not in data:
        with db() as conn:
            followed = conn.execute(
                "SELECT COUNT(*) c FROM tasks WHERE lead_id=? AND kind<>'instant_response' AND status='done'",
                (lead_id,),
            ).fetchone()["c"]
        if lead["source"] == "missed_call" or followed:
            fields.append("recovered=?")
            vals.append(1)

    if not fields:
        return lead
    fields.append("updated_at=?")
    vals.append(iso())
    vals.append(lead_id)
    with db() as conn:
        conn.execute(f"UPDATE leads SET {', '.join(fields)} WHERE id=?", vals)
        if data.get("status") in {"won", "lost"}:
            conn.execute(
                "UPDATE tasks SET status='cancelled', completed_at=? WHERE lead_id=? AND status IN ('pending','failed')",
                (iso(), lead_id),
            )

    if data.get("status") == "quoted":
        with db() as conn:
            conn.execute(
                "UPDATE tasks SET status='cancelled', completed_at=? WHERE lead_id=? AND status IN ('pending','failed') AND kind LIKE 'followup_%'",
                (iso(), lead_id),
            )
        schedule_task(lead_id, "quote_followup_24h", utcnow() + timedelta(hours=24))
        schedule_task(lead_id, "quote_followup_72h", utcnow() + timedelta(hours=72))

    if data.get("status") == "won" and ENABLE_REVIEW_REQUESTS:
        schedule_task(lead_id, "review_request", utcnow() + timedelta(hours=24))
    audit("lead_updated", f"lead_id={lead_id};fields={','.join(data.keys())}")
    return fetch_lead(lead_id)


@app.post("/api/missed-call")
def missed_call(payload: LeadIn, _: None = Depends(require_ingest_key)):
    data = payload.model_dump()
    data["source"] = "missed_call"
    data["need"] = data.get("need") or "your call"
    data["consent_source"] = "missed_call_integration"
    # Keep consent_sms false unless the connected business has a valid basis to text this caller.
    lead_id = create_lead_record(data)
    return {"lead": fetch_lead(lead_id), "automation": run_due_tasks()}


def validate_twilio_request(request: Request, form_dict: dict[str, str]) -> bool:
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if DEMO_MODE or not TWILIO_VALIDATE_SIGNATURE:
        return True
    if not token:
        return False
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        return False
    try:
        from twilio.request_validator import RequestValidator

        validator = RequestValidator(token)
        url = str(request.url)
        if PUBLIC_BASE_URL:
            url = f"{PUBLIC_BASE_URL}{request.url.path}"
            if request.url.query:
                url += "?" + request.url.query
        return bool(validator.validate(url, form_dict, signature))
    except Exception as exc:
        audit("twilio_validation_error", str(exc)[:500])
        return False


@app.post("/api/inbound-sms")
async def inbound_sms(request: Request):
    form = await request.form()
    form_dict = {str(k): str(v) for k, v in form.items()}
    if not validate_twilio_request(request, form_dict):
        raise HTTPException(403, "Invalid Twilio signature")

    from_phone = normalize_phone(form_dict.get("From", ""))
    body = clean_text(form_dict.get("Body", ""), 1600)
    optout_type = form_dict.get("OptOutType", "")
    if not from_phone:
        raise HTTPException(400, "Missing From")

    with db() as conn:
        row = conn.execute("SELECT * FROM leads WHERE phone=? ORDER BY id DESC LIMIT 1", (from_phone,)).fetchone()
    if not row:
        lead_id = create_lead_record(
            {"name": "Inbound caller", "phone": from_phone, "source": "sms", "need": body, "consent_sms": True, "consent_source": "inbound_sms"}
        )
    else:
        lead_id = int(row["id"])

    upper = body.upper()
    optouts = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "REVOKE", "OPTOUT"}
    optins = {"START", "UNSTOP"}
    with db() as conn:
        if upper in optouts or optout_type.lower() == "stop":
            conn.execute("UPDATE leads SET opted_out=1, updated_at=? WHERE id=?", (iso(), lead_id))
            conn.execute(
                "UPDATE tasks SET status='cancelled', completed_at=? WHERE lead_id=? AND status IN ('pending','failed')",
                (iso(), lead_id),
            )
        elif upper in optins or optout_type.lower() == "start":
            conn.execute(
                "UPDATE leads SET opted_out=0, consent_sms=1, consent_at=?, consent_source='sms_opt_in', updated_at=? WHERE id=?",
                (iso(), iso(), lead_id),
            )
        else:
            conn.execute(
                "UPDATE leads SET status=CASE WHEN status IN ('new','contacted') THEN 'qualified' ELSE status END, updated_at=? WHERE id=?",
                (iso(), lead_id),
            )
            conn.execute(
                "UPDATE tasks SET status='cancelled', completed_at=? WHERE lead_id=? AND status IN ('pending','failed') AND kind LIKE 'followup_%'",
                (iso(), lead_id),
            )
    log_message(lead_id, "sms", body, "received", "inbound")
    return HTMLResponse("<Response></Response>", media_type="application/xml")


@app.get("/api/cron")
def api_cron(authorization: str = Header(default="")):
    if not CRON_SECRET or authorization != f"Bearer {CRON_SECRET}":
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {"ok": True, "processed": run_due_tasks()}


@app.post("/api/run-automation")
def api_run_automation(_: str = Depends(require_admin)):
    return {"processed": run_due_tasks()}


@app.post("/api/leads/{lead_id}/task/{kind}")
def api_add_task(lead_id: int, kind: str, _: str = Depends(require_admin)):
    fetch_lead(lead_id)
    allowed = {
        "instant_response", "followup_1h", "followup_24h", "followup_72h",
        "quote_followup_24h", "quote_followup_72h", "review_request", "reactivation",
    }
    if kind not in allowed:
        raise HTTPException(400, "Unsupported task type")
    task_id = schedule_task(lead_id, kind, utcnow())
    return process_task(task_id)


@app.get("/api/messages")
def api_messages(limit: int = 100, _: str = Depends(require_admin)):
    with db() as conn:
        rows = conn.execute(
            """
            SELECT m.*, l.name as lead_name FROM messages m
            JOIN leads l ON l.id=m.lead_id
            ORDER BY m.id DESC LIMIT ?
            """,
            (min(limit, 500),),
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/tasks")
def api_tasks(limit: int = 100, _: str = Depends(require_admin)):
    with db() as conn:
        rows = conn.execute(
            """
            SELECT t.*, l.name as lead_name FROM tasks t
            JOIN leads l ON l.id=t.lead_id
            ORDER BY CASE WHEN t.status='processing' THEN 0 WHEN t.status='pending' THEN 1 ELSE 2 END, t.due_at ASC LIMIT ?
            """,
            (min(limit, 500),),
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/stats")
def api_stats(_: str = Depends(require_admin)):
    with db() as conn:
        stats = conn.execute(
            """
            SELECT
              COUNT(*) AS leads,
              SUM(CASE WHEN status='won' THEN 1 ELSE 0 END) AS won,
              COALESCE(SUM(CASE WHEN status='won' THEN won_value ELSE 0 END),0) AS tracked_won_revenue,
              COALESCE(SUM(CASE WHEN status='won' AND recovered=1 THEN won_value ELSE 0 END),0) AS recovered_revenue,
              COALESCE(SUM(CASE WHEN status IN ('contacted','qualified','quoted','won') THEN estimated_value ELSE 0 END),0) AS engaged_pipeline,
              COALESCE(SUM(CASE WHEN source='missed_call' THEN estimated_value ELSE 0 END),0) AS missed_call_pipeline
            FROM leads
            """
        ).fetchone()
        messages = conn.execute("SELECT COUNT(*) c FROM messages WHERE direction='outbound'").fetchone()["c"]
        pending = conn.execute("SELECT COUNT(*) c FROM tasks WHERE status IN ('pending','failed','processing')").fetchone()["c"]
    conversion = (stats["won"] / stats["leads"] * 100) if stats["leads"] else 0
    return {**dict(stats), "messages_sent": messages, "pending_tasks": pending, "conversion_rate": round(conversion, 1)}


@app.get("/api/system-status")
def api_system_status(_: str = Depends(require_admin)):
    warnings = []
    if DEMO_MODE:
        warnings.append("DEMO_MODE is enabled")
    if ADMIN_PASSWORD.lower() in {"demo", "changeme", "password"}:
        warnings.append("Change the admin password before public deployment")
    if not PUBLIC_BASE_URL.startswith("https://") and not DEMO_MODE:
        warnings.append("PUBLIC_BASE_URL should use HTTPS in production")
    return {
        "app": APP_NAME,
        "version": "0.4.0",
        "demo_mode": DEMO_MODE,
        "database": str(DB_PATH),
        "integrations": public_config()["integrations"],
        "warnings": warnings,
    }


@app.post("/api/demo/seed")
def seed_demo(_: str = Depends(require_admin)):
    if not DEMO_MODE:
        raise HTTPException(403, "Demo seeding is disabled")
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) c FROM leads").fetchone()["c"]
    if count:
        return {"ok": True, "message": "Database already has leads"}
    seeds = [
        {"name": "Maria Chen", "phone": "+15555550101", "email": "maria@example.com", "need": "commercial HVAC estimate", "source": "website", "estimated_value": 4200, "consent_sms": True},
        {"name": "Derek Jones", "phone": "+15555550102", "email": "derek@example.com", "need": "emergency plumbing repair", "source": "missed_call", "estimated_value": 850, "consent_sms": True},
        {"name": "Priya Shah", "phone": "", "email": "priya@example.com", "need": "office cleaning quote", "source": "website", "estimated_value": 1800, "consent_sms": False},
        {"name": "Liam Brooks", "phone": "+15555550104", "email": "liam@example.com", "need": "roof replacement", "source": "referral", "estimated_value": 12500, "consent_sms": True},
    ]
    ids = [create_lead_record({**s, "consent_source": "demo_seed"}) for s in seeds]
    run_due_tasks()
    with db() as conn:
        conn.execute("UPDATE leads SET status='won', won_value=4200, recovered=1, updated_at=? WHERE id=?", (iso(), ids[0]))
        conn.execute("UPDATE tasks SET status='cancelled', completed_at=? WHERE lead_id=? AND status IN ('pending','failed')", (iso(), ids[0]))
        conn.execute("UPDATE leads SET status='quoted', updated_at=? WHERE id=?", (iso(), ids[-1]))
    return {"ok": True, "ids": ids}


@app.post("/api/demo/reset")
def reset_demo(_: str = Depends(require_admin)):
    if not DEMO_MODE:
        raise HTTPException(403, "Demo reset is disabled")
    with db() as conn:
        conn.execute("DELETE FROM messages")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM leads")
    return seed_demo(_)


# ------------------------- Billing / Stripe -------------------------

PLANS = {
    "essential": {"label": "Essential", "price_env": "STRIPE_PRICE_ESSENTIAL", "setup_env": "STRIPE_SETUP_PRICE_ESSENTIAL"},
    "pro": {"label": "Pro", "price_env": "STRIPE_PRICE_PRO", "setup_env": "STRIPE_SETUP_PRICE_PRO"},
    "multi": {"label": "Multi-location", "price_env": "STRIPE_PRICE_MULTI", "setup_env": "STRIPE_SETUP_PRICE_MULTI"},
}


def stripe_ready(plan: str | None = None) -> bool:
    if not os.getenv("STRIPE_SECRET_KEY"):
        return False
    if plan:
        meta = PLANS.get(plan)
        return bool(meta and os.getenv(meta["price_env"]))
    return True


@app.get("/start/{plan}", response_class=HTMLResponse)
def start_plan(plan: str):
    if plan not in PLANS:
        raise HTTPException(404, "Unknown plan")
    label = PLANS[plan]["label"]
    live = stripe_ready(plan)
    status = "Secure Stripe checkout is connected." if live else "Checkout is staged but Stripe price IDs are not configured yet."
    return HTMLResponse(
        f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
        <title>{APP_NAME} — Start {label}</title><link rel='stylesheet' href='/static/styles.css'></head>
        <body><main class='section shell'><div class='split'><div><div class='eyebrow'>Start {label}</div><h2>Turn follow-up into recovered revenue.</h2><p class='lede'>{status}</p><p><a href='/'>← Back to {APP_NAME}</a></p></div>
        <form class='lead-form glass' action='/billing/checkout' method='post'><input type='hidden' name='plan' value='{plan}'>
        <label>Company<input required name='company' placeholder='Acme Services'></label><label>Work email<input required type='email' name='email' placeholder='owner@company.com'></label>
        <button class='button primary full' type='submit'>{'Continue to secure checkout' if live else 'Check billing setup'}</button></form></div></main></body></html>"""
    )


@app.post("/billing/checkout")
def billing_checkout(plan: str = Form(...), company: str = Form(...), email: str = Form(...)):
    if plan not in PLANS:
        raise HTTPException(400, "Unknown plan")
    if not stripe_ready(plan):
        return HTMLResponse(
            f"<h1>Billing is staged, not live yet.</h1><p>Set STRIPE_SECRET_KEY and {PLANS[plan]['price_env']} in .env, then restart {APP_NAME}.</p><p><a href='/'>Back</a></p>",
            status_code=503,
        )
    try:
        import stripe

        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        stripe.api_version = os.getenv("STRIPE_API_VERSION", "2026-06-24.dahlia")
        line_items = [{"price": os.getenv(PLANS[plan]["price_env"]), "quantity": 1}]
        setup_id = os.getenv(PLANS[plan]["setup_env"], "").strip()
        if setup_id:
            line_items.append({"price": setup_id, "quantity": 1})
        normalized_email = clean_text(email, 254).lower()
        safe_company = clean_text(company, 200)
        integration_suffix = "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))
        retry_bucket = int(time.time() // 300)
        idempotency_key = "revenueseal-checkout-" + hashlib.sha256(
            f"{plan}|{normalized_email}|{retry_bucket}".encode("utf-8")
        ).hexdigest()[:32]
        session = stripe.checkout.Session.create(
            mode="subscription",
            customer_email=normalized_email,
            client_reference_id=safe_company,
            line_items=line_items,
            allow_promotion_codes=True,
            metadata={"plan": plan, "company": safe_company},
            subscription_data={"metadata": {"plan": plan, "company": safe_company}},
            integration_identifier=f"revenueseal_{integration_suffix}",
            success_url=f"{PUBLIC_BASE_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{PUBLIC_BASE_URL}/billing/cancel",
            idempotency_key=idempotency_key,
        )
        audit("checkout_created", f"plan={plan};company={company}")
        return RedirectResponse(session.url, status_code=303)
    except Exception as exc:
        audit("checkout_error", str(exc)[:1000])
        raise HTTPException(502, f"Stripe checkout error: {str(exc)[:200]}")


@app.get("/billing/success", response_class=HTMLResponse)
def billing_success(session_id: str = ""):
    return HTMLResponse(
        f"<h1>{APP_NAME} pilot activated.</h1><p>Payment completed. We can now configure your response and recovery workflow.</p><p><a href='/'>Return home</a></p>"
    )


@app.get("/billing/cancel", response_class=HTMLResponse)
def billing_cancel():
    return HTMLResponse(f"<h1>Checkout canceled.</h1><p>No charge was completed.</p><p><a href='/'>Return to {APP_NAME}</a></p>")


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not (secret and key):
        raise HTTPException(503, "Stripe webhook is not configured")
    payload = await request.body()
    signature = request.headers.get("stripe-signature", "")
    try:
        import stripe

        stripe.api_key = key
        event = stripe.Webhook.construct_event(payload, signature, secret)
    except Exception as exc:
        raise HTTPException(400, f"Invalid Stripe webhook: {str(exc)[:160]}")

    etype = event["type"]
    event_id = event.get("id", "")
    obj = event["data"]["object"]
    now = iso()

    if event_id:
        with db() as conn:
            prior = conn.execute("SELECT 1 FROM stripe_events WHERE event_id=?", (event_id,)).fetchone()
            if prior:
                return {"received": True, "duplicate": True}

    if etype == "checkout.session.completed" and obj.get("mode") == "subscription":
        email = ((obj.get("customer_details") or {}).get("email") or obj.get("customer_email") or "").lower()
        custom_fields = obj.get("custom_fields") or []
        checkout_business = next((
            ((f.get("text") or {}).get("value") or "").strip()
            for f in custom_fields if f.get("key") == "business_name"
        ), "")
        company = checkout_business or (obj.get("metadata") or {}).get("company") or obj.get("client_reference_id") or email or "Customer"
        plan = (obj.get("metadata") or {}).get("plan") or "pilot"
        if email:
            with db() as conn:
                conn.execute(
                    """
                    INSERT INTO accounts(company_name,admin_email,plan,stripe_customer_id,stripe_subscription_id,billing_status,created_at,updated_at)
                    VALUES(?,?,?,?,?,'active',?,?)
                    ON CONFLICT(admin_email) DO UPDATE SET
                      company_name=excluded.company_name, plan=excluded.plan,
                      stripe_customer_id=excluded.stripe_customer_id,
                      stripe_subscription_id=excluded.stripe_subscription_id,
                      billing_status='active', updated_at=excluded.updated_at
                    """,
                    (company, email, plan, obj.get("customer"), obj.get("subscription"), now, now),
                )
    elif etype in {"customer.subscription.updated", "customer.subscription.deleted"}:
        sub_id = obj.get("id")
        status = obj.get("status") or ("canceled" if etype.endswith("deleted") else "unknown")
        with db() as conn:
            conn.execute(
                "UPDATE accounts SET billing_status=?, updated_at=? WHERE stripe_subscription_id=?",
                (status, now, sub_id),
            )
    elif etype == "invoice.payment_failed":
        customer_id = obj.get("customer")
        with db() as conn:
            conn.execute(
                "UPDATE accounts SET billing_status='past_due', updated_at=? WHERE stripe_customer_id=?",
                (now, customer_id),
            )
    elif etype == "invoice.paid":
        customer_id = obj.get("customer")
        with db() as conn:
            conn.execute(
                "UPDATE accounts SET billing_status='active', updated_at=? WHERE stripe_customer_id=?",
                (now, customer_id),
            )

    if event_id:
        with db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO stripe_events(event_id,event_type,processed_at) VALUES(?,?,?)",
                (event_id, etype, now),
            )
    audit("stripe_webhook", etype)
    return {"received": True}


@app.get("/billing/portal")
def billing_portal(_: str = Depends(require_admin)):
    if not stripe_ready():
        raise HTTPException(503, "Stripe is not configured")
    with db() as conn:
        account = conn.execute("SELECT * FROM accounts WHERE stripe_customer_id IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    if not account:
        raise HTTPException(404, "No Stripe customer is linked yet")
    try:
        import stripe

        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        session = stripe.billing_portal.Session.create(
            customer=account["stripe_customer_id"],
            return_url=f"{PUBLIC_BASE_URL}/dashboard",
        )
        return RedirectResponse(session.url, status_code=303)
    except Exception as exc:
        raise HTTPException(502, f"Stripe portal error: {str(exc)[:200]}")
