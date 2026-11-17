# Runbooks of the Ledger team

These procedures are run the same way every time. Each one has an owner role (see `roles.csv`).

## Process: Release a version

Run on Tuesdays, after the change freeze.

1. Freeze the main branch.
2. Run the smoke test against staging.
3. Tag the release commit.
4. Deploy to production with the release pipeline.
   The pipeline waits for the approver's sign-off before it starts.
5. Announce the release in the changelog channel.

### Failure modes

If step 4 fails, roll back with the previous tag; do not patch production by hand.

## Process: Handle a production incident

1. Acknowledge the page within 5 minutes.
2. Open an incident channel and name an incident lead.
3. Mitigate first: roll back or switch the feature flag off.
4. Write the post-incident review within two working days.

## Notes

The numbered list below is not a process: it is a list of past incidents.

1. 2026-03-02: billing export stalled.
2. 2026-05-17: login latency spike.
