# RevenueSeal Customer Onboarding

## Business

- legal/public business name
- owner/admin email
- website
- service area
- business hours
- after-hours/emergency rules
- average opportunity value

## Lead flow

- website form source
- main phone number
- current missed-call behavior
- CRM or spreadsheet
- calendar/booking system
- quote/estimate process

## Messaging

- approved sender name
- tone
- services offered / not offered
- minimum job size
- booking link
- review link
- human escalation contact
- approved FAQs
- topics that always require a human

## Consent/compliance

- identify the lawful/approved basis for each SMS/email workflow
- preserve the exact opt-in language and capture source/time
- configure opt-out and re-opt-in handling
- confirm the sender/number registration required for the use case
- never feed purchased/scraped contacts into automated outreach without appropriate review

## Launch QA

- submit a website lead
- post an API lead
- test a missed-call record
- confirm first response
- force a follow-up task
- change a lead to quoted and confirm generic follow-ups are replaced by quote follow-ups
- reply STOP and confirm suppression
- reply START/UNSTOP and confirm re-opt-in
- reply normally and confirm automated follow-ups stop
- mark a lead won and confirm the review task is created
- mark recovered attribution and confirm dashboard math
- test Stripe Checkout in test mode
- send a signed Twilio webhook test
- verify backup/restart behavior
