# Northstar platform architecture (internal)

## Services

The platform has 14 services. The gateway terminates TLS and authenticates requests with short-lived tokens issued by auth-service. payments-api, ledger and billing-report handle money; pulse-collector, pulse-timeline and pulse-alerts power the Pulse product.

## Data stores

Each service owns its database. PostgreSQL 17 runs in the India region with a warm standby in Singapore. Event data goes to a partitioned events table kept for 90 days; aggregated metrics are kept for two years.

## Deployment

Every service deploys through the same pipeline: build, unit tests, contract tests, a canary at 5% of traffic for ten minutes, then full rollout. Pulse watches each step and can halt the rollout automatically when the canary's error rate rises.

## Security boundaries

Customer data never leaves its home region. Service-to-service calls use mutual TLS with certificates rotated every 24 hours. Production access requires a hardware key and an approved change ticket.

## Known risks

The ledger's nightly reconciliation job is a single point of failure. The billing-report service still builds SQL strings by hand and is scheduled for a rewrite in Q1 2027.
