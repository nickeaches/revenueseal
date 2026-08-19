# RevenueSeal — First Pilot Launch

## 1. Local proof

- Run `start_windows.bat`.
- Sign into `/dashboard` with `owner / demo`.
- Load demo data.
- Submit your own test lead from the homepage.
- Move it to quoted, then won, and verify the queue/revenue changes.

## 2. Production configuration

Copy `.env.example` to `.env` and set:

- `DEMO_MODE=false`
- strong `ADMIN_PASSWORD`
- random `INGEST_API_KEY`
- `PUBLIC_BASE_URL=https://your-domain`
- client business name, booking URL, review URL

## 3. Connect providers

- OpenAI: API key
- Twilio: account SID, auth token, sender or Messaging Service
- SendGrid: API key + verified sender (optional for first SMS-only pilot)
- Stripe: secret key, webhook secret, Price IDs

## 4. Host

Deploy the Dockerfile to a provider that gives you:

- HTTPS
- environment secrets
- persistent disk/volume mounted so `/app/data` survives restarts
- one application worker while using SQLite

## 5. Provider webhooks

Twilio inbound SMS:

`https://your-domain/api/inbound-sms`

Stripe:

`https://your-domain/webhooks/stripe`

## 6. Final test

Use provider **test/sandbox modes where available** before real traffic. Then run every item in `CUSTOMER-ONBOARDING.md` under Launch QA.

## 7. Sell only the narrow outcome

Start with one business, one lead source, one recovery workflow. Do not add five CRMs and an AI receptionist before a customer pays for the basic recovery loop.
