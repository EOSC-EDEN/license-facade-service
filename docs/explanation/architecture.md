# System architecture

The License Facade Service (LFS) is a REST service with optional RDF and federation components. In the conceptual example below, node A publishes a locally authoritative record and a configured node B fetches signed changes, verifies them, and retains an imported, non-authoritative copy with provenance. Registration, publication and peer synchronization are separate steps.

![Conceptual federation architecture showing node A's API, PostgreSQL, signing key and feed, and node B's API, sync worker and imported records with provenance.](../assets/lfs-federation-architecture.svg)

*Conceptual architecture of federated Licence Facade Service nodes, showing the licence API, background synchronization, PostgreSQL and signed exchange.* [Open full-size SVG](../assets/lfs-federation-architecture.svg).

The figure illustrates one direction of synchronization, not every deployment component. Federation, its PostgreSQL database and workers require configuration. Fuseki and the RDF outbox worker are separately configured optional indexing components. The optional OpenREL integration uses a separately configured external provider; it is not part of the federation sync worker. Gateway controls such as TLS termination and rate limiting, and a monitoring stack, depend on the deployment and are not provided by the depicted Compose profiles.

## Component responsibilities

| Component | Responsibility | Preservation significance |
|---|---|---|
| REST API | Resolves licence identifiers, negotiates representations, exposes provenance and federation endpoints, and serves the OpenAPI interface. | Gives preservation workflows a stable integration boundary instead of binding them directly to a registry format. |
| SPDX License List Data | Supplies the upstream SPDX licence inventory and detail records. | Provides normalized identifiers and versioned source metadata for widely used licences. |
| OpenREL provider | Supplies external vocabulary and candidate data when configured; LFS also has a separately configured admin policy workflow. | Provider data is not automatically trusted or legally authoritative. |
| Licence snapshot cache | Stores a locally active SPDX snapshot under `resources/data/licenses`. Refreshes are atomic and the last valid snapshot remains usable after an upstream failure. | Reduces dependence on live upstream availability and makes the data basis of a lookup easier to capture. |
| PostgreSQL | Stores federation identity, authoritative and imported records, append-only events, provenance, trust state, conflicts, decisions, cursors, and RDF outbox jobs. | It is the operational source of truth for federated records and audit history. |
| Federation sync worker | Polls explicitly trusted peer nodes, verifies their signed feeds, and commits imported records page by page. | Maintains resumable, attributable copies without presenting imported material as locally authoritative. |
| RDF outbox worker | Claims durable jobs from PostgreSQL and publishes deterministic LFS-owned graphs. Failed jobs are retried or dead-lettered. | Keeps registry resolution available if the semantic index is temporarily unavailable. |
| Apache Jena Fuseki | Stores RDF graphs and provides SPARQL access. It is an interoperability index, not the federation source of truth. | Supports linked-data discovery and semantic queries while preserving PostgreSQL provenance and decision history. |
| Configuration and secrets | Provides service settings, administrator and curator tokens, peer policy, and the node's Ed25519 private key. | Stable node identity and protected signing material are necessary to verify the origin of federated evidence. |

## What Docker Compose starts

The profiles in `docker-compose.yaml` are examples rather than a single all-components production topology:

- `app` starts one LFS REST API container and one Fuseki container. The API uses the mounted `resources` directory for its licence snapshot. It does not start PostgreSQL or federation workers.
- `federation-demo` starts two LFS nodes and one PostgreSQL database for each. Node B's worker has inbound synchronization enabled; node A's worker has inbound disabled and rotation enabled. A separate node A worker publishes custom licences. Fuseki is explicitly disabled in this demonstration profile.
- `production` defines additional services and workers; consult the Compose file and production configuration rather than treating the demo profile as a production deployment.
- A full federated deployment requires PostgreSQL and a signing key for each node. The RDF outbox worker and Fuseki are separate runtime components when RDF publication is required.

The current Compose file does not define a reverse proxy, load balancer, external identity provider, or observability stack. Those may be added by a deployment platform, but they are not part of the implementation documented here.

## Preservation boundary

LFS resolves and exchanges licence information, but the archive remains responsible for retaining the response bytes, media type, retrieval time, source node, response headers, digest, and any curator decision alongside the preserved object. Neither PostgreSQL nor Fuseki replaces evidence stored in an archival information package.
