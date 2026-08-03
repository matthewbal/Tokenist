# Module: Seeding & Task Generation

Shared framework (Phase 1, `packages/core`) that every suite uses to turn a seed integer into a database and a task set.
The design goal: same format every seed, unique content every seed, byte-identical on regeneration.

## 1. Determinism rules

- All randomness flows from the seed: `Faker.seed(seed)` plus namespaced `random.Random` instances per generator stage (data, policies, tasks), so adding a generator stage later does not shift earlier draws.
- The engine "now" is a seeded frozen timestamp; no wall clock anywhere in suite code.
- No network, filesystem reads, or env access inside generators or engines; enforced by `scripts/check_purity.py`.
- Gate: generating the same seed twice yields byte-identical SQLite files (compare content dumps, not file bytes, to dodge SQLite page nondeterminism if it appears).

## 2. Generation pipeline

```
seed -> SuiteParams (counts, policy parameters drawn from ranges)
     -> Entities (Faker: people, products, services, handles)
     -> Relations (orders, schedules, stock, tickets; scenario planting)
     -> Prose (KB articles / runbooks rendered from policy parameters)
     -> SQLite suite DB
     -> Task instances (templates bound to seeded entities)
     -> Solvability gate (reference, variant, and wrong paths replayed; all discarded)
```

**Scenario planting:** generators do not just sample uniformly; each seed plants the situations tasks need (a service with long response times, a warehouse near capacity, a customer outside the refund window).
Planting is itself seeded and verified: after planting, the generator asserts the tension exists (e.g. the alert cluster is present, the capacity squeeze is real).

**Prose rendering:** policy documents are rendered from the structured parameters with template variation (seeded phrasing choices), so agents must read prose, but the engine and checkers work from the structured source.
The renderer is tested for faithfulness: every parameter appearing in the structured policy must be recoverable from the rendered prose.

## 3. Task instantiation

A task template declares:

- `shape` - retrieval / mutation / error-recovery / policy-inference / batch-partial.
- `prompt_template` - natural-language goal with entity slots; rendered prompt is byte-frozen per (template, seed) and hash-asserted by the harness across cells.
- `binder` - selects seeded entities satisfying the template's preconditions (e.g. "an order 40-70 days old whose product category window is under 40 days"), plus the bind-time truth the checker needs (the count to be reported, the statuses that must not move, the warehouses the rules allow).
- `checker` - pure predicate over the suite DB, evaluated after every mutating call by the engine wrapper (records `first_pass_tokens`, `first_pass_call_index`).
- `reference_path` - operation list used only by the solvability gate, never by scoring.
- `variant_path` - a second correct solution that differs in wording, order, or choice of a permitted alternative.
- `wrong_path` - a plausible near miss that mutates real state and must leave the checker false.

Binders run once, against the pristine seeded database, and their result is frozen into the run.
A binder that read live state mid-run would describe a different task than the one that was planned, because the run itself overwrites the state the task is about.

If a binder cannot satisfy its preconditions for a seed, the template is skipped for that seed and the skip is logged; campaign math uses actual instance counts.

**Answer-bearing tasks:** retrieval and policy questions are answered in prose (an agent note, or an answer recorded under a key named in the prompt).
Their checkers read content, not phrasing: numeric answers are matched by the numbers in the text, identifiers by whole-token mention, verdicts by the stated yes/no.
Demanding an exact sentence is reference-solution scoring by the back door and the gate's variant path exists to catch it.

## 4. Held-out hygiene

Development seeds are 0-20.
Campaign seeds (21+) are generated at campaign time and never committed; `authorize_seed` refuses a seed above 20 unless `TOKENIST_CAMPAIGN=1` is set at the entry boundary.
This is the cheap remnant of v2's blinding protocol and it keeps task-specific overfitting out of factor implementations.

**What Stage 1 actually used, stated plainly: seeds 0, 7, and 20, all of them development seeds.**
The reason is the solvability gate, which proves every template reachable and winnable on a seed before any run is spent on it, and which is run offline over seeds 0, 1, 7, and 20.
A campaign on a held-out seed would be a campaign on ungated instances, and a binder that silently skipped there would quietly shrink a cell.
So the held-out mechanism exists and is not what the headline rests on.
What limits overfitting in Stage 1 instead is that a template is a parameterised generator rather than a fixed instance: binders find their case by property and rotate it per seed, so each of the three seeds mints genuinely different instances of the same 90 families.
Closing the gap means gating a fresh seed and running it, which is the held-out panel `docs/modules/interface-layer.md` section 2.5 describes.

## 5. Faker usage notes

- Pin the Faker version in the lockfile; a Faker upgrade changes generated content, so regenerating old campaigns requires the pinned version.
- Use locale `en` providers only; entity realism comes from custom providers (product names, service names) layered on top, shared in `packages/core`.
- Store the generator version in the suite DB metadata table; the harness records it per run so results are traceable to exact generator code.
