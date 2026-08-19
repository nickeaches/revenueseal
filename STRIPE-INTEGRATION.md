# RevenueSeal Stripe integration

## Architecture

- Stripe-hosted Checkout for initial subscription purchase.
- Stripe Billing for recurring monthly plans.
- One-time setup/onboarding Price can be included in the first Checkout Session.
- Stripe Customer Portal for payment-method updates and subscription self-service.
- Webhooks are the source of truth for provisioning and billing state.
- Stripe Tax remains off until tax registrations are confirmed.

## Live catalog created

- Essential product: `prod_V66TRju7q9xCqI`
  - $299/mo: `price_1U5uGXQ97KxyS7wM65uXwKkk`
  - $499 setup: `price_1U5uH4Q97KxyS7wMfpMJ6aTK`
- Pro product: `prod_V66TEvjBbY2J8S`
  - $599/mo: `price_1U5uGtQ97KxyS7wM4mwzf69T`
  - $999 setup: `price_1U5uHCQ97KxyS7wMZ3wpBlTs`
- Multi-location product: `prod_V66TLQHQtKxS9R`
  - $1,299/mo: `price_1U5uGzQ97KxyS7wML2uR3GX6`
  - $1,499 setup: `price_1U5uHHQ97KxyS7wM4mqXhCp5`

These catalog objects are live-mode objects. No charges were made.

## Required environment secrets

Put these in `.env`, never source control:

```env
STRIPE_SECRET_KEY=...
STRIPE_WEBHOOK_SECRET=...
```

Prefer a restricted API key where practical. For local testing, use Stripe sandbox/test credentials and test-mode Price IDs rather than the live IDs above.

## Webhook endpoint

Production URL:

`https://YOUR-DOMAIN/webhooks/stripe`

Subscribe at minimum to:

- `checkout.session.completed`
- `customer.subscription.updated`
- `customer.subscription.deleted`
- `invoice.paid`
- `invoice.payment_failed`

The app verifies Stripe signatures and records processed event IDs so webhook retries are idempotent.

## Local test

Until there is a public domain, use Stripe CLI webhook forwarding or a secure tunnel. Do not expose the app publicly while `DEMO_MODE=true` or while using the demo admin password.

## Tax

Do not enable automatic Stripe Tax yet. First determine RevenueSeal's tax registrations / nexus and configure the appropriate registrations.
