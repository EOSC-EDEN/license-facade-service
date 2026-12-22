# REST API

This reference describes implementation version 0.3.5 at commit [`7e84ab0f26511c99a09a460c12bb4083cf00888c`](https://github.com/EOSC-EDEN/license-facade-service/tree/7e84ab0f26511c99a09a460c12bb4083cf00888c) on `feature/lfs-rights-ethics-compliance`. The generated OpenAPI schema at `/openapi.json` and Swagger UI at `/docs` describe a running build, which may differ.

## Base paths and aliases

- Canonical implementation path: `/api/v1/licenses`
- British spelling `/api/v1/licences` is an alias, hidden from OpenAPI.
- Federation and administration paths use `/api/v1/federation` and `/api/v1/admin/federation`


## Authentication

Public read endpoints require no credentials. Protected endpoints use:

```http
Authorization: Bearer <token>
```

Administrator tokens have the `admin` role. Curator tokens have the `curator` role. Missing or invalid credentials return `401`; a valid token with an insufficient role returns `403`.

## Service status

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/health` | Process liveness. |
| `GET` | `/api/v1/ping` | Lightweight service response. |
| `GET` | `/api/v1/ready` | Cache, Fuseki, and federation readiness as configured. |

## Licence inventory and maintenance

| Method | Path | Access | Description |
|---|---|---|---|
| `GET` | `/api/v1/licenses` | Public | List the cached SPDX-compatible inventory with LFS URIs. |
| `GET` | `/api/v1/licenses/taxonomy` | Public | Return a static overview of common licence families. |
| `GET` | `/api/v1/licenses/cache/status` | Public | Report the active cache snapshot without exposing filesystem paths. |
| `POST` | `/api/v1/licenses` | Curator or admin | Register a custom licence; see below. |
| `POST` | `/api/v1/licenses/cache/update` | Curator or admin | Download and activate a newer SPDX snapshot when available. |
| `POST` | `/api/v1/licenses/cache/refresh` | Curator or admin | Force the cache refresh operation. |
| `POST` | `/api/v1/licenses/spdx3/minimal` | Curator or admin | Generate a minimal SPDX 3.0 JSON-LD document. |
| `POST` | `/api/v1/licenses/spdx3/complete/{license_id}` | Curator or admin | Generate a complete SPDX 3.0 JSON-LD document for one licence. |

## Licence search

`GET /api/v1/search/licenses` searches the active cached SPDX snapshot and, when configured, locally registered custom licences. It does not fetch SPDX or federation records. The required `q` parameter is at most 200 characters; it is Unicode-normalized, whitespace-collapsed, and case-insensitive. A blank query returns an empty `200` response. `limit` defaults to 20 (range 1–50), and `offset` defaults to 0 (range 0–10,000). Results rank exact identifiers, exact aliases, identifier prefixes, alias prefixes, name prefixes, identifier/alias substrings, then name substrings; ties are stable by identifier and source. SPDX and local custom records remain separate results.

Custom results include `scope` and `lifecycleStatus`. Registered and deprecated local records are searchable; withdrawn and tombstoned records are not. If custom registration is not configured, `sources.localCustom` is `disabled`. An unavailable SPDX snapshot or configured custom database returns a sanitized `503 application/problem+json`. SPDX `href` values use `/api/v1/spdx/licenses/{id}/html` and return `text/html`; custom `href` values use the canonical `/api/v1/licenses/{id}` lookup and return the existing registration JSON response.

Example: `GET /api/v1/search/licenses?q=creative+commons&limit=20`

```json
{
  "query": "creative commons",
  "limit": 20,
  "offset": 0,
  "total": 1,
  "sources": {
    "spdx": "available",
    "localCustom": "disabled"
  },
  "results": [
    {
      "name": "Creative Commons Attribution 4.0 International",
      "identifier": "CC-BY-4.0",
      "source": "spdx",
      "isDeprecated": false,
      "href": "/api/v1/spdx/licenses/CC-BY-4.0/html"
    }
  ]
}
```

## Licence lookup and representations

`{id}` accepts an SPDX identifier, an LFS UUID, a full LFS URI, or a configured alias. SPDX identifiers are case-sensitive. For a locally registered custom licence, the baseline returns the registration JSON from the base and generic format routes even when a different format was requested; do not assume those responses are RDF or HTML. The curated representation routes below are separate.

| Method | Path | Media type or behavior |
|---|---|---|
| `GET` | `/api/v1/licenses/{id}` | Negotiated; defaults to `application/json`. |
| `GET` | `/api/v1/licenses/{id}/html` | `text/html` landing page. |
| `GET` | `/api/v1/spdx/licenses/{id}/html` | `text/html` landing page for an exact SPDX ID in the active snapshot; bypasses custom records, aliases and federation. Returns `404` for an unknown ID or `503` if the snapshot or licence details are unavailable. |
| `GET` | `/api/v1/licenses/{id}/json` | SPDX-compatible `application/json`. |
| `GET` | `/api/v1/licenses/{id}/json-ld` | `application/ld+json`. |
| `GET` | `/api/v1/licenses/{id}/turtle` | `text/turtle`. |
| `GET` | `/api/v1/licenses/{id}/rdfxml` | `application/rdf+xml`. |
| `GET` | `/api/v1/licenses/{id}/original` | `307` to a curated HTTPS original source, or `404`. |
| `GET` | `/api/v1/licenses/{id}/legal` | `200` curated content, `307` to its curated URL, or `404`. |
| `GET` | `/api/v1/licenses/{id}/machine` | `200` curated rights expression, `307` to its curated URL, or `404`. |
| `GET` | `/api/v1/licenses/{id}/encoding` | `307` to a curated encoding reference, or `404`. |

Embedded legal content supports `text/plain`, `text/html`, and `text/markdown`. Machine content can be `application/json`, `application/ld+json`, `text/turtle`, or `application/rdf+xml` when its validation succeeds. These representation routes do not perform the canonical route's `Accept` negotiation.

The canonical route supports these `Accept` values:

- `application/json`
- `text/html`
- `application/ld+json`
- `text/turtle`
- `application/rdf+xml`

Unsupported media types return `406 application/problem+json`.

## Custom licence registration

`POST /api/v1/licenses` requires a curator or admin bearer token and configured PostgreSQL-backed registration. The JSON body requires non-blank `requestedLicenseId`, `version`, `name`, `licenseText`, and `scope`; `summary`, `description`, and `aliases` are optional. Unknown fields are rejected. IDs and versions must pass the custom identifier validator. A successful registration returns `201` with the generated identity, status fields and structurally validated SPDX 3.0.1 JSON-LD snapshot; it does not return a `Location` header. The baseline's generated OpenAPI incorrectly lists `200` rather than `201` for success. Conflicting identities or aliases return `409`, invalid input `422`, and unavailable configuration or database `503`.

| `scope` | Initial behavior |
|---|---|
| `local` | Store the authoritative custom licence locally; federation is `not_published` and SPDX submission is `not_requested`. |
| `federated` | Store locally and enqueue a durable publication job; federation starts `pending`. A worker publishes asynchronously, and trusted peers pull the signed feed. Valid federation configuration and the same PostgreSQL database for registration and federation are required. |
| `spdx-submission` | Store locally, without federation publication, and mark `spdxSubmissionStatus` as `ready_for_review`. This does not contact SPDX or GitHub, create a pull request, or imply submission or acceptance. |

Example request body for a configured local node (registration changes data):

```json
{
  "requestedLicenseId": "Example-Custom-1.0",
  "version": "1.0",
  "name": "Example Custom Licence",
  "licenseText": "Example terms.",
  "scope": "local"
}
```

Structural validation uses a vendored schema and is not OWL/SHACL semantic or legal validation.

## Resolution and provenance

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/licenses/resolution?identifier=...` | Resolve an arbitrary identifier across local authority, imported records, and SPDX fallback. |
| `GET` | `/api/v1/licenses/provenance?identifier=...` | Return provenance and candidate history for an identifier. |

Use the query endpoints for identifiers containing reserved URL characters. Local authoritative records take precedence over imported candidates.

## Federation discovery and outbound feeds

These endpoints return `404` when federation is disabled; the JWKS endpoint also has its own enable flag.

| Method | Path | Description |
|---|---|---|
| `GET` | `/.well-known/lfs` | Node identity, protocol version, and endpoint discovery. |
| `GET` | `/.well-known/jwks.json` | Public Ed25519 verification keys. Never includes private material. |
| `GET` | `/api/v1/federation/catalog` | Page through locally authoritative published records. |
| `GET` | `/api/v1/federation/changes` | Page through signed, append-only change events. |
| `GET` | `/api/v1/federation/records/{encoded_id}` | Retrieve one signed authoritative record. |

Catalog and change cursors are opaque, versioned, signed tokens. Clients must replay them unchanged. Conditional requests support `ETag` and `If-None-Match`.

## Federation administration

Peer management, synchronization, status, and publication require the `admin` role.

| Method | Path | Description |
|---|---|---|
| `GET`, `POST` | `/api/v1/admin/federation/peers` | List or explicitly enroll trusted peers. |
| `GET`, `PATCH`, `DELETE` | `/api/v1/admin/federation/peers/{peer_id}` | Inspect, update, or archive a peer. |
| `GET` | `/api/v1/admin/federation/peers/{peer_id}/imports` | List non-authoritative records retained from the peer. |
| `POST` | `/api/v1/admin/federation/peers/{peer_id}/sync` | Run one bounded inbound synchronization. |
| `GET` | `/api/v1/admin/federation/status` | Inspect federation counters and worker settings. |
| `POST` | `/api/v1/admin/federation/publish` | Publish one locally authoritative record to the outbound feed. |

Enrollment pins the expected remote node ID and signing-key fingerprint. Production deployments require HTTPS and apply hostname, port, address, and response-size restrictions.

## Federation conflict review

The `curator` and `admin` roles can review and decide conflicts.

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/admin/federation/conflicts` | List current conflicts. |
| `GET` | `/api/v1/admin/federation/conflicts/{conflict_id}` | Inspect candidates and the latest decision. |
| `POST` | `/api/v1/admin/federation/conflicts/{conflict_id}/decisions` | Append a decision using optimistic concurrency. |
| `POST` | `/api/v1/admin/federation/conflicts/{conflict_id}/reversals` | Append a reversal event. |

Decision history is append-only. Mutation requests include `expectedVersion`; stale writes return `409`.

## OpenREL

The public, read-only `/openrel/api/v0.4` gateway forwards bounded requests to a configured external provider. It offers collection and `/{id}` GET routes for `actions`, `constraints`, `leftoperands`, `actionclasses`, `assetclasses`, `constraintclasses`, `leftoperandclasses`, and `ruleclasses`; `GET /mappings` is a collection route. Disabled or unavailable providers are not evidence that the licence API is unavailable. See the running build's OpenAPI for query parameters and error responses.

The separate administrator-only policy API has `POST /api/v1/admin/openrel/evaluations`, `GET /api/v1/admin/openrel/policy-states`, `GET /api/v1/admin/openrel/policy-states/{state_id}`, and `GET /api/v1/admin/openrel/policy-states/{state_id}/events`. Its `POST` actions on that state path are `/approve`, `/reject`, `/apply`, and `/rollback`. Policy modes, database, provider, approved profile and other settings must be configured; review and apply are not automatic. Apply/rollback target local authoritative custom licences, not SPDX or imported records. Consult `/openapi.json` for required request fields, concurrency controls and the complete operational federation API.
