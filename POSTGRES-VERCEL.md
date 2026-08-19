# RevenueSeal — Postgres + Vercel production notes

RevenueSeal v0.4 supports two database modes:

- Local development: SQLite (no `DATABASE_URL` required)
- Production: PostgreSQL/Neon (`DATABASE_URL` required)

## Required production environment variables

Set these in the hosting environment, never in source control:

- `DATABASE_URL`
- `DEMO_MODE=false`
- `PUBLIC_BASE_URL=https://<production-host>`
- `ADMIN_USERNAME`
- `ADMIN_PASSWORD`
- `INGEST_API_KEY`
- `CRON_SECRET`
- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`

Provider keys are optional until their features are activated:

- Twilio credentials for live SMS
- SendGrid credentials for live email
- OpenAI API key for generated follow-up copy

## Automation

On normal long-running servers RevenueSeal retains its internal scheduler. On Vercel, it disables that background loop and exposes `GET /api/cron` instead. The route requires `Authorization: Bearer <CRON_SECRET>`.

`vercel.json` requests a five-minute cron cadence so scheduled follow-ups continue to run in serverless production.

## Database safety

The Postgres schema stores leads, follow-up tasks, messages, billing accounts, Stripe webhook deduplication records, settings, and audit events. Stripe event IDs are retained so webhook retries do not provision the same event twice.
