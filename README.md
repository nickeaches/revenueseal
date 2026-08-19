# RevenueSeal v0.2

**Working brand:** RevenueSeal  
**Promise:** Seal the leaks. Recover the revenue.

RevenueSeal is a pilot-ready revenue-recovery system for service businesses. It captures inbound leads, responds quickly, schedules follow-ups, changes the sequence when a quote is sent, stops outreach when a person replies/closes/opts out, and tracks only revenue explicitly attributed to recovery.

## Run it on Windows

1. Extract the folder into Downloads.
2. Double-click **`start_windows.bat`**.
3. Open `http://127.0.0.1:8000` if the browser does not open automatically.
4. Click **Owner dashboard**.
5. Demo login: **owner / demo**.
6. Click **Load demo data**.

The first run creates `.env`, creates a private `.venv`, installs dependencies, and starts the server.

## What is built

- customer-facing landing/pricing page
- public lead form with honeypot + basic rate limiting
- JSON lead-ingest API with optional ingest key
- SQLite lead/task/message/account/audit database
- duplicate lead suppression for retrying integrations
- immediate lead response
- 1-hour / 24-hour / 72-hour lead follow-up
- quote-specific 24-hour / 72-hour follow-up
- automatic review request after a won job
- manual reactivation task
- inbound SMS handling with opt-out/re-opt-in suppression
- Twilio webhook-signature validation in production mode
- retry-safe task claiming + failed-send retries
- OpenAI Responses API message generation with deterministic fallback
- Twilio SMS adapter
- SendGrid email adapter
- Stripe subscription Checkout, webhook provisioning, and billing portal hooks
- Basic-auth owner dashboard
- integration/status panel
- tracked won revenue + explicit recovered-revenue attribution
- Dockerfile for hosted pilot deployment

## Safe simulation mode

Outbound SMS/email are **simulated** until credentials are added. This lets you run the complete workflow without accidentally messaging anyone.

## Configure real services

Double-click **`configure_windows.bat`**, which opens `.env` in Notepad. Add only the credentials you have. Restart the app after saving.

### OpenAI

Set `OPENAI_API_KEY`. The app uses the server-side Responses API and defaults to `gpt-5.6`. If the API call fails or no key is configured, RevenueSeal uses built-in templates.

### Twilio

Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and either `TWILIO_FROM_NUMBER` or `TWILIO_MESSAGING_SERVICE_SID`.

Inbound SMS webhook:

`https://YOUR-DOMAIN/api/inbound-sms`

### SendGrid

Set `SENDGRID_API_KEY` and `SENDGRID_FROM_EMAIL`.

### Stripe

The connected Stripe account is **RevenueSeal** (`acct_1U5u91Q97KxyS7wM`). The live catalog objects below were created on August 18, 2026. No customer charges were created.

| Plan | Monthly price | Setup fee |
|---|---:|---:|
| Essential | $299 | $499 |
| Pro | $599 | $999 |
| Multi-location | $1,299 | $1,499 |

Live Stripe Price IDs are already prefilled in `.env.example`. **Do not use the live secret key for local test purchases.** Use a Stripe sandbox/test key and matching test Price IDs for transaction testing.

The billing implementation uses Stripe-hosted Checkout, recurring Billing subscriptions, a one-time onboarding line item, Customer Portal, webhook signature verification, webhook-event deduplication, subscription metadata, checkout idempotency keys, promotion codes, and payment-failure/paid status synchronization. Stripe Tax is intentionally not enabled until the business confirms where it is registered to collect tax.


Create recurring Price IDs for the three plans, then set:

- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`
- `STRIPE_PRICE_ESSENTIAL`
- `STRIPE_PRICE_PRO`
- `STRIPE_PRICE_MULTI`

Optional one-time setup-fee Price IDs are also supported. Configure the Stripe webhook endpoint as:

`https://YOUR-DOMAIN/webhooks/stripe`

## Before public deployment

Set:

- `DEMO_MODE=false`
- a strong `ADMIN_PASSWORD`
- a random `INGEST_API_KEY`
- `PUBLIC_BASE_URL=https://YOUR-DOMAIN`

Use HTTPS and persistent storage for `/app/data`. With SQLite, run **one application worker** for the pilot. Multi-tenant SaaS scale should move to PostgreSQL and real tenant isolation before unrelated customers share one instance.

## Important endpoints

- `GET /` — marketing/customer demo
- `GET /dashboard` — protected owner dashboard
- `POST /lead` — public website form
- `POST /api/leads` — integration ingest
- `POST /api/missed-call` — missed-call ingest
- `POST /api/inbound-sms` — Twilio inbound webhook
- `POST /api/run-automation` — process due work now
- `POST /webhooks/stripe` — Stripe webhook
- `GET /billing/portal` — Stripe customer portal
- `GET /docs` — FastAPI API documentation

## Brand note

**RevenueSeal is a working brand, not a legal clearance.** Do a proper trademark search and register the domain/mark before spending meaningfully on public branding.

## v0.4 production database upgrade

RevenueSeal now supports hosted PostgreSQL for serverless production. Set `DATABASE_URL` to use Postgres; leave it blank to keep the original local SQLite workflow. On Vercel, background scheduling is replaced by the secured `/api/cron` endpoint. See `POSTGRES-VERCEL.md`.
