# Relay | Business AI operator

Relay takes an English inquiry from a form or JSON client, decides whether it is a sales opportunity, follows up and reserves a consultation in a built-in SQLite CRM. Designed for one operator selling a service in India. [Watch the recorded Chrome run](demo.mp4).

## Run locally

From this directory with Python 3.10 or newer, run `python app.py`. Open [the dashboard](http://127.0.0.1:8787/), select **Use sample**, then **Qualify lead**. Open the invitation in the preview inbox and choose a time. Go back to the dashboard to see the stored booking. The default mode never sends email. Data persists in operator.db. Stop with Ctrl+C.

For a short demonstration in PowerShell, set `$env:REMINDER_SECONDS='5'` before starting. Wait for the reminder before booking to see both messages. The default is 86400 seconds. A restart resumes due work from the database.

## Architecture

```mermaid
flowchart TD
  A[Form or local client] -->|POST /api/leads| B[Validate and deduplicate]
  B --> C[Naive Bayes intent + consent and fit rules]
  C -->|Review, Nurture, Suppressed| D[(SQLite CRM)]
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
- [app.py](app.py) applies consent and opt-out checks first. Non-sales, unclear or negated requests enter Review. Sales leads below MIN_BUDGET (₹10,000) or beyond MAX_DAYS (30) enter Nurture for manual handling. Only Qualified leads enter the outbox. Repeat emails return the original record. Withdrawing consent suppresses future outreach even on a duplicate. It does not cancel a confirmed call.
- [index.html](index.html) provides the operator and prospect views. The CRM offers the next 12 weekday slots from tomorrow at 10 AM, 2 PM and 4 PM IST, each for 30 minutes. No holiday checks or external calendar sync. Booked records contain the time and prospect contact details.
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
| POST /api/leads | Required fields above. Integer INR and days. Returns id, stage and duplicate. |
| GET /api/crm | Operator-only local view of leads and outbox, including private links. |
| GET /api/meet/{token} | Returns stage, booked slot and available ISO timestamps. Token comes from /meet/{token} in the invitation. |
| POST /api/meet/{token} | Send `{"slot":"<exact available timestamp>"}` or `{"unsubscribe":true}`. Repeating the same booking succeeds. |

Use application/json. Invalid requests return 400, unknown links 404, unavailable or conflicting slots 409 and database failures 503. Refetch availability after a conflict.

## Delivery and deployment boundaries

Preview is the tested mode. The optional SMTP adapter uses SMTP_SSL on port 465. It requires DELIVERY=smtp, SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM and an HTTPS BOOKING_URL supplied through environment variables. Never commit credentials. Preview messages stay local if the mode changes.

This is a loopback-only prototype with no operator authentication. Do not expose the dashboard or CRM API. Before enabling real email, provide an HTTPS gateway restricted to /meet/{token} and /api/meet/{token}, forwarding the local Host header. Add authentication for operators, expiry for bearer links, rate limits, retention controls, provider bounce handling and monitoring. Verify with a controlled inbox first. No third-party CRM, hosted gateway or SMTP account has been connected.

## Evidence

- `python -m unittest -v` passed 10/10 tests, including concurrent slot requests (one success, one conflict), consent withdrawal, validation, scheduling, retry exhaustion and idempotency.
- `python evaluate.py` scored 19/24 correct (79.2%) with five uncertain and zero wrong assignments on synthetic development examples. Seven of eight sales examples were recognized. The initial model scored 13/24. Smoothing was tuned on these examples. This is not an independent estimate of real accuracy.
- The 23-second silent recording uses a fresh database, five-second reminder and two synthetic leads. One sales lead receives two preview messages and books. One support lead goes to review. No external sends or real conversion outcomes were measured.
- Reproduce the recording on Windows with Chrome installed using `python -m pip install --target .demo-tools playwright imageio-ffmpeg` and `python record_demo.py`. This replaces demo.mp4.

For a pilot, label a separate set of inquiries before further tuning. Track sales precision, missed sales, time to first successful delivery, opt-outs and unique bookings per qualified lead. Compare against the existing manual process over the same observation window.
