# License Facade Service

The License Facade Service (LFS) gives repositories, archives, preservation workflows, and data publishers a consistent way to identify a licence and retrieve its available representations. It combines SPDX-compatible metadata with curated human-readable, legal, and machine-readable representations, and can exchange authoritative records between trusted LFS nodes.

For digital preservation, LFS helps keep a licence reference resolvable and interpretable after the original deposit workflow has finished. A preservation system can record the LFS identifier, the representation it received, and the response provenance beside the archived object instead of retaining an ambiguous free-text label alone.

## Scope

LFS provides:

- SPDX-compatible licence inventory and detailed licence metadata;
- stable LFS URIs derived from licence identifiers;
- content negotiation for JSON, HTML, JSON-LD, Turtle, and RDF/XML;
- curated links or content for original, legal, machine-readable, and encoding representations when available;
- signed, explicitly trusted federation between independently operated nodes;
- provenance and conflict-review endpoints for federated resolution.

LFS does not decide whether a licence is legally appropriate for a dataset, replace legal advice, enforce access policy, or preserve an archive's evidence on its behalf. Its optional OpenREL policy workflow evaluates configured candidates and supports administrator review and application; this is not a legal decision. The repository or archive remains responsible for recording the response and its decision.

## Implementation status

!!! note "Specification and implementation"
    This site's source-verified API reference describes implementation branch `feature/lfs-rights-ethics-compliance`, commit [`7e84ab0f26511c99a09a460c12bb4083cf00888c`](https://github.com/EOSC-EDEN/license-facade-service/tree/7e84ab0f26511c99a09a460c12bb4083cf00888c), application version **0.3.5**. The supplied specification is a draft and may differ from that code; see the [specification note](specification.md). A deployed instance may run a different build: consult its `/openapi.json` and configuration. Examples using the DANS demo are observations of that deployment, not proof of the baseline's deployed version.

Federation is feature-gated and disabled by default. The public licence API continues to work without PostgreSQL, signing keys, or peer configuration.

## Public demonstration nodes

The following names describe the demonstration topology; connectivity and deployed versions are not guaranteed:

| Node | Interactive API | Federation discovery |
|---|---|---|
| DANS Demo LFS | [Swagger UI](https://lfs.labs.dansdemo.nl/docs) | [Discovery document](https://lfs.labs.dansdemo.nl/.well-known/lfs) |
| Partner Demo LFS | Demo endpoint to be configured | Demo endpoint to be configured |

The baseline implements both an optional read-only OpenREL vocabulary gateway and a separate administrator-controlled policy workflow. Both depend on configuration; the gateway depends on an external provider.

## Where to start

| You want to | Read |
|---|---|
| Try a licence lookup | [First licence lookup](tutorials/first-licence-lookup.md) |
| Run LFS locally | [Run with Docker Compose](how-to/run-with-docker-compose.md) |
| Capture evidence for an archived object | [Preserve licence evidence](how-to/preserve-licence-evidence.md) |
| Integrate with the API | [REST API](reference/rest-api.md) |
| Configure a node | [Configuration](reference/configuration.md) |
| Understand who uses LFS | [Actors and use cases](explanation/use-cases.md) |
| Understand federation choices | [Federation and preservation](explanation/federation-and-preservation.md) |
