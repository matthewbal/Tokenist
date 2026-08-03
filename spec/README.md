# Tokenist frozen contracts

The `spec` package contains strict, immutable Pydantic models that cross package, process, or persistence boundaries.
Models reject unknown fields and serialize with Pydantic `model_dump(mode="json")` or `model_dump_json()`.

`OperationCall`, `OperationResult`, and `OperationError` define the single engine and transport result envelope.
A failed result always contains an error, while a successful result never does.
Actionable error fields remain engine facts and Phase 3 decides whether to render them.

`TaskTemplate` stores only serializable identity, shape, prompt text, and classification metadata.
`TaskInstance` stores rendered bindings and the SHA-256 of the exact prompt.
Binders, checkers, reference paths, and generators are runtime behavior and use protocols in `packages.core.seeding`.

`SuiteSurface` freezes operation schemas, error metadata, composite recipes, hint and summary declarations, and the help tree.
The surface is the identical input to every Phase 3 factor cell.
`InterfaceModel` is the serializable output of factor passes and contains no callable renderers.

JSON-like payloads intentionally use `Any` because each suite freezes its concrete JSON Schemas in surface metadata.
Seeds are non-negative integers and campaign authorization is enforced only by the boundary helper, not these data models.
