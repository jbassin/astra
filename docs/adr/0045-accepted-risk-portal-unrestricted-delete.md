# 0045. Accepted risk: portal can delete any document

- **Date:** 2026-11-30
- **Status:** Accepted risk
- **Source:** Josh's decision in the portal session of 2026-11-30.

## Context

`delete-document` used to refuse any document that lacked the `flags["astra-portal"]` creation
stamp, so portal could only clean up what it had created itself. The restriction got in the way of
legitimate work (replacing hand-built actors and items) and portal's other write tools already
edit hand-authored documents.

## Decision

`delete-document` now permanently deletes any world or embedded document by uuid. Portal's admin
key can therefore destroy hand-authored content, including player characters and their items, with
no undo. Accepted for a personal-scale game with known players.

Mitigations that remain: only the admin key reaches the tool (the player key is read-only), the GM
write gate and the `allow-write-operations` setting still apply, and every call is audit-logged
(`portal.audit.*` spans and the module's console line). Creation stamps stay as provenance.

## Consequences

Do not re-flag it. Revisit if the admin key's exposure changes, if more people get it, or if a
deletion goes wrong; the stamp check is a small change to restore.
