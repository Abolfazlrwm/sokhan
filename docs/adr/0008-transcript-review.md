# ADR 0008: Human corrections keep the model's original and use optimistic concurrency

- Status: accepted
- Date: 2026-12-07 (records the decision shipped in 1.9.0)

## Context

Users fix misrecognized words in the dashboard. Two tabs (or two people
with the same account) can edit one transcript at the same time, the
exports, search key and summary are derived from the text, and the model's
confidence score describes the model's words, not a human replacement.

## Decision

- `PATCH /jobs/{id}/segments/{position}` carries `expected_revision`. The
  write first claims the next revision with one conditional `UPDATE`
  (owner, completed status and revision must all match); a stale revision
  is `409 stale_transcript`, and the dashboard keeps the user's draft and
  offers a comparison instead of overwriting.
- The first correction stores the model text in `segments.original_text`;
  sending `text: null` restores it. A no-op edit does not create a revision.
- Derived data follows the text in the same transaction: the plain text and
  search key are rebuilt; edited cues export without a confidence score.
- A machine summary describes the original text, so it is hidden while any
  correction exists (`409 summary_outdated`) and restored when the last
  correction is undone.

## Consequences

- No lost updates and no locks held across user think-time.
- Originals are retained for undo: corrections are not a redaction tool,
  and the README says so.
- Migration 0008 refuses to downgrade while corrections exist rather than
  dropping them.
