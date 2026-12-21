# Federation and preservation

An LFS federation lets several organizations maintain licence records without pretending that one registry owns every custom licence or policy. This matters in research data stewardship because local agreements and community-specific licences may never enter SPDX, while their identity and provenance still need long-term management.

The following is an illustrative topology, not a claim that the partner deployment is live or that synchronization in either direction has been demonstrated. **Demo endpoint to be configured** is a placeholder, not a URL.

![Illustrative DANS Demo LFS and Partner Demo LFS nodes with optional synchronization workers, signed feeds and independently authoritative records; the partner endpoint is to be configured.](../assets/lfs-partner-dans-federation.svg)

*Illustrative federation between DANS Demo LFS and Partner Demo LFS. Configured trusted nodes can fetch and verify signed licence changes, retain source provenance, and keep imports distinct from their own authoritative records.* [Open full-size SVG](../assets/lfs-partner-dans-federation.svg).

Federation is disabled by default. Each node needs its own identity, signing configuration and PostgreSQL state; enrollment and synchronization are separate operator actions. In particular, `federated` custom registration queues publication, not an immediate push to the other node.

## Authority stays with the publishing node

Each record names an authority node, local identifier, and version. A receiving node stores imported snapshots as non-authoritative and never republishes them in its own authoritative feed. This avoids a common provenance failure in replicated registries: a copy must not appear to be a new statement by the copier.

Local authoritative records take precedence during resolution. Imported candidates participate only when no local authority wins. Ambiguous candidates become conflicts rather than arbitrary selections.

Resolution can use an eligible stored import without a live request to its source, but this is not automatic failover: local authority, peer trust and conflicts affect the result. Availability and freshness reflect stored synchronization information, not a real-time guarantee that a peer is offline.

## Trust is explicit

Administrators enroll peers. Enrollment checks the expected node UUID and pins an Ed25519 key identifier and fingerprint. Normal production operation rejects unknown or revoked keys and requires HTTPS. Network policy also restricts peer destinations, response sizes, timeouts, and allowed ports.

This design favors accountable exchange over open harvesting. A preservation institution can explain which organizations it trusted, which keys authenticated a record, and when it accepted each event.

## History is append-only

Outbound changes and curator decisions are append-only events. Deprecation and tombstoning remain part of the history. Conflict reversals add a new decision rather than editing the previous one.

That structure supports later audit: the current resolution can change while the evidence behind earlier preservation decisions remains intelligible.

## Synchronization is resumable

Change feeds use signed opaque cursors. A receiving node commits imports one page at a time and advances its stored cursor only after the page commits. Replaying an accepted page is idempotent. A later failure therefore does not invalidate earlier committed evidence, and retry does not require guessing a record position.

Catalog pagination also uses a stable watermark so records published during a traversal do not cause unexplained gaps or duplicates.

## PostgreSQL and RDF have different responsibilities

PostgreSQL is the operational source of truth for resolution, authority, imports, decisions, and outbox state. Fuseki holds RDF graphs for interoperability and query. An outbox separates the database transaction from RDF publication.

If Fuseki is unavailable, resolution continues from PostgreSQL. RDF jobs retry with bounded leases and backoff, and can become dead-lettered for operator review. Rebuild and reconciliation commands operate only on graphs owned by LFS.

## OpenREL boundary

OpenREL provides a vocabulary and information model for machine-actionable permissions, prohibitions, duties and context. This implementation includes an optional read-only gateway to a configured external OpenREL provider and a distinct policy workflow that evaluates candidates, persists plans and allows administrator review, apply and rollback when configured. Applying a plan is limited to eligible local authoritative custom licences; a federated target can enqueue a new authoritative revision and RDF work. An unavailable provider fails closed, and provider availability does not authorize a change.

This workflow does not decide access, establish legal suitability, or enforce policy on a repository. See [OpenREL in the API reference](../reference/rest-api.md#openrel).

## Preservation boundary

LFS keeps registry and federation state; it does not write evidence into an archival information package. The preservation system must retain the identifier it received, the representation it used, the node and retrieval time, response headers, exact bytes, digests, and any curator decision.

This boundary prevents a later registry update from silently rewriting the historical basis for an access or reuse decision.
