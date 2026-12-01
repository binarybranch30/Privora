# Runbook: checkout outage (SEV-1)

Owner: Payments platform on-call. Last reviewed 15 November 2026.

## Detect

Checkout errors page the on-call engineer when the 5xx rate on payments-api is above 2% for five minutes. The alert links to the Pulse timeline for the payments service.

Check the latest deploy first. Most checkout incidents in 2026 followed a release within the previous 30 minutes.

## Mitigate

Roll back the most recent payments-api release from the Pulse timeline. If the error rate does not fall within ten minutes, fail over the card processor to the secondary region with the payments failover switch.

Do not restart the ledger workers during an incident. They replay idempotently, but a restart during a failover doubles the reconciliation time.

## Communicate

Post in the incident channel every 15 minutes. Support leads publish the status page update. Finance is told when card captures are delayed by more than one hour, because settlement files close at 23:00 UTC.

## Recover

After mitigation, compare the ledger totals with the processor settlement report. Any mismatch above USD 500 opens a finance ticket. Write the incident review within five working days.

## Contacts

Payments platform on-call rotation, the card processor's support desk (contract number in the vault), and the finance controller on duty.
