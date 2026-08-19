# RevenueSeal v0.2 — Test Report

Tested locally on 2026-08-18.

## Passed application smoke tests

- health endpoint
- owner dashboard rejects unauthenticated access
- owner dashboard accepts configured Basic Auth
- demo seed and revenue statistics
- public lead submission
- immediate simulated response
- 1h / 24h / 72h follow-up scheduling
- quoted lead cancels generic follow-ups
- quote-specific 24h / 72h follow-ups schedule correctly
- won lead cancels sales follow-ups
- won lead schedules review request
- explicit recovered-revenue attribution updates dashboard totals
- inbound STOP opts the lead out and cancels remaining outbound work
- duplicate lead submissions inside the suppression window resolve to the same lead
- billing fails closed when Stripe is not configured

## Passed mocked Stripe integration tests

Without making any live Stripe request or charge, a mock SDK test verified that RevenueSeal:

- creates a subscription Checkout Session with the configured recurring Price ID
- includes an optional setup-fee Price ID
- carries company / plan metadata into checkout
- accepts a verified-style checkout completion event and provisions an account record
- creates a customer billing portal session for a linked customer
- updates local billing status on a subscription deletion event

## Not live-tested in this sandbox

- actual Stripe network calls or charges
- actual Twilio SMS delivery / Twilio signature validation against a real webhook
- actual SendGrid email delivery
- actual OpenAI API calls
- public HTTPS hosting

Those require real provider credentials and outbound network access. The app intentionally simulates outbound messages when provider credentials are absent.

## Stripe hardening pass — August 18, 2026

Passed locally with a mocked Stripe SDK:

- subscription Checkout Session creation
- recurring + one-time setup line items
- company/plan metadata on Checkout and Subscription
- integration identifier generation
- checkout idempotency key generation
- checkout completion provisioning
- duplicate webhook suppression by Stripe event ID
- `invoice.payment_failed` -> `past_due`
- `invoice.paid` -> `active`

No real payment or customer charge was created during this test.
