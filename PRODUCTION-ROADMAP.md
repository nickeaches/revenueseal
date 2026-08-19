# RevenueSeal Production Roadmap

## v0.2 — pilot-ready build (current)

Built:

- lead capture + API ingest
- response/follow-up engine
- quote follow-ups
- review trigger
- AI/SMS/email adapters
- consent + opt-out fields
- Twilio signature validation
- task retry/claim logic
- admin authentication
- basic abuse protection
- explicit recovered-revenue attribution
- Stripe Checkout/webhooks/portal hooks
- Docker deployment package

## Before the first real customer

Do these, in order:

1. Choose/clear the final brand and domain.
2. Create production `.env` secrets.
3. Put the Docker build behind HTTPS on a host with persistent storage.
4. Connect one real Twilio number or Messaging Service.
5. Complete required messaging registration/consent work for the customer's use case.
6. Connect a verified sending email/domain if email is part of the pilot.
7. Create Stripe products/prices and webhook secret.
8. Run the full QA checklist in `PILOT-LAUNCH.md` using the customer's real workflow.
9. Back up the data directory daily.
10. Add external uptime/error monitoring.

## v0.3 — after 3–10 paying pilots

- customer settings UI instead of `.env` edits
- per-client business hours/timezone
- conversation inbox + human takeover
- email unsubscribe handling
- CRM connector demanded by actual customers
- calendar/booking connector demanded by actual customers
- monthly ROI report email
- Postgres support
- tenant-scoped API keys

## v1.0 — after repeatable demand

Do not build this until the pilot data proves a common pattern:

- true multi-tenant architecture
- self-service signup
- role-based access
- per-tenant encrypted provider credentials
- reusable automation templates
- multi-location routing
- source/campaign attribution
- white-label agency accounts
- billing metering / usage limits

## Non-goal

Do not turn RevenueSeal into a giant generic CRM. Its job is to find revenue leakage, follow up, and prove what it helped recover.
