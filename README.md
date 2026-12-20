# Relay | Business AI operator

Relay classifies English sales inquiries, schedules follow-ups and books consultations in a built-in CRM. It supports a single SQLite workspace or multiple PostgreSQL workspaces under one operator login. [Watch the recorded Chrome run](demo.mp4).

## Run locally

Use Python 3.10+ and Node.js 22.14+ with npm. From the repository root in PowerShell run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe app.py
```

Open [Relay](http://127.0.0.1:8787/), select **New lead**, **Use sample**, then **Qualify lead**. Open **Follow-ups**, choose **Open invite**, and pick a time. Return to **Appointments** to check the saved booking. SQLite data persists in operator.db. Stop the foreground server with Ctrl+C.

FastAPI serves the compiled React app and [interactive API documentation](http://127.0.0.1:8787/docs). Rebuild after frontend changes. For hot reload, run npm.cmd run dev in frontend in a second terminal. Vite proxies /api to port 8787. The build folder and virtual environment are generated locally and ignored by Git.

For optional HTTP Basic authentication set RELAY_PASSWORD in the server environment and use username operator. This guards the dashboard, lead intake and CRM data. Booking pages and token endpoints remain accessible to prospects. The API example below assumes no password. Use loopback only.

For a short demonstration in PowerShell, set `$env:REMINDER_SECONDS='5'` before starting. Wait for the reminder before booking to see both messages. The default is 86400 seconds. A restart resumes due work from the database.

## PostgreSQL workspaces

Set `RELAY_DATABASE_URL` to a dedicated PostgreSQL database connection URL in the server environment. Run `.\.venv\Scripts\python.exe -m alembic upgrade head` before starting the server. To import an existing SQLite CRM, stop the old server, back up the source file and run `.\.venv\Scripts\python.exe import_sqlite.py` once against the empty PostgreSQL database. The importer verifies each field and leaves SQLite intact.

The operator can switch businesses in the dashboard. Each workspace has independent leads, emails and appointment slots. Everyone sharing the login can access all its workspaces.

## Architecture

```mermaid
flowchart TD
  A[Form or local client] -->|POST /api/leads| B[Validate and deduplicate]
  B --> C[Naive Bayes intent + consent and fit rules]
  C -->|Review, Nurture, Suppressed| D[(SQLite or PostgreSQL)]
  C -->|Qualified| E[Save lead and queue two messages atomically]
  E --> D
  D --> F[Worker polls every second]
  F --> G[Local preview or SMTP]
  G --> H[Private invitation link]
  H -->|Book or unsubscribe| I[Transaction cancels pending messages]
  I --> D
  D -->|GET /api/crm| J[Operator dashboard]
```

- [intent.py](intent.py) builds word counts from 24 labeled examples. A Naive Bayes classifier scores distinct known words with additive smoothing. A top score less than twice the runner-up in likelihood yields uncertain. The output is a routing signal, not a calibrated probability.
- [app.py](app.py) exposes typed FastAPI routes and manages worker startup and shutdown. [pipeline.py](pipeline.py) applies consent and opt-out checks first. Non-sales, unclear or negated requests enter Review. Sales leads below MIN_BUDGET (₹10,000) or beyond MAX_DAYS (30) enter Nurture for manual handling. Only Qualified leads enter the outbox. Repeat emails return the original record. Withdrawing consent suppresses future outreach even on a duplicate. It does not cancel a confirmed call.
- [React frontend](frontend/src.jsx) provides the operator and prospect views. The CRM offers the next 12 weekday slots from tomorrow at 10 AM, 2 PM and 4 PM IST, each for 30 minutes. No holiday checks or external calendar sync. Booked records contain the time and prospect contact details.
- SQLite serializes writes. Unique email, slot and lead/message constraints prevent duplicate records. The worker retries delivery after 60 and 120 seconds, then marks it failed. Reminders start from successful invitation delivery. A failed invitation cancels its reminder. The local worker holds a write transaction during delivery, so slow SMTP can delay writes. A crash after SMTP acceptance could cause repeat delivery.

## API integration

PowerShell example for a local form or CRM client, using preview mode and an example address.

```powershell
$base = 'http://127.0.0.1:8787'
$body = @{
  name='Riya Sen'
  email='riya@example.test'
  message='Can we schedule a product demo?'
  budget=25000
  days=10
  consent=$true
} | ConvertTo-Json
Invoke-RestMethod "$base/api/leads" -Method Post -ContentType application/json -Body $body
Invoke-RestMethod "$base/api/crm" | ConvertTo-Json -Depth 5
```

| Method and path | Contract |
|---|---|
| GET /api/workspaces | Lists the operator's workspaces. Pass `?workspace=ID` to the leads and CRM endpoints to select a workspace. |
| POST /api/workspaces | Creates a PostgreSQL workspace from a JSON object with a name field. |
| POST /api/leads | Required fields above. Integer INR and days. Returns id, stage and duplicate. |
| GET /api/crm | Operator-only local view of leads and outbox, including private links. |
| GET /api/meet/{token} | Returns stage, booked slot and available ISO timestamps. Token comes from /meet/{token} in the invitation. |
| POST /api/meet/{token} | Send `{"slot":"<exact available timestamp>"}` or `{"unsubscribe":true}`. Repeating the same booking succeeds. |

Use application/json. Invalid requests return 400, unknown links 404, unavailable or conflicting slots 409 and database failures 503. Refetch availability after a conflict.

## Delivery and deployment boundaries

Preview is the tested mode. The optional SMTP adapter uses SMTP_SSL on port 465. It requires DELIVERY=smtp, SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM and an HTTPS BOOKING_URL supplied through environment variables. Never commit credentials. Preview messages stay local if the mode changes.

This is a loopback-only prototype with optional operator authentication disabled by default. Do not expose the dashboard or CRM API. Before enabling real email, provide an HTTPS gateway restricted to /meet/{token} and /api/meet/{token}, forwarding the local Host header. Require authentication for operators, expiry for bearer links, rate limits, retention controls, provider bounce handling and monitoring. Verify with a controlled inbox first. No third-party CRM, hosted gateway or SMTP account has been connected.

## Evidence

- `.\.venv\Scripts\python.exe -m unittest -v` runs 13 core tests. Set `RELAY_TEST_URL` to a dedicated PostgreSQL test database for two additional workspace and concurrency tests. All 15 passed locally.
- `python evaluate.py` scored 19/24 correct (79.2%) with five uncertain and zero wrong assignments on synthetic development examples. Seven of eight sales examples were recognized. The initial model scored 13/24. Smoothing was tuned on these examples. This is not an independent estimate of real accuracy.
- The silent recording uses a fresh database, five-second reminder and two synthetic leads. One sales lead receives two preview messages and books. One support lead goes to review. No external sends or real conversion outcomes were measured.
- Reproduce the recording on Windows with Chrome installed using `python -m pip install --target .demo-tools playwright imageio-ffmpeg` and `.\.venv\Scripts\python.exe record_demo.py`. This replaces demo.mp4.

For a pilot, label a separate set of inquiries before further tuning. Track sales precision, missed sales, time to first successful delivery, opt-outs and unique bookings per qualified lead. Compare against the existing manual process over the same observation window.
