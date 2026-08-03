# Tooling realism assessment: what the survey says about Tokenist's tools, poles, and tasks

Written 2026-07-30, after the survey in `research/mcp-axi-tool-research-results.md` completed.
Inputs: that survey (ten tools, five MCP servers, five AXI CLIs, verbatim captures and measured doses), the second internal review of the benchmark, and the interface layer as it stood (`docs/modules/interface-layer.md`, the three suite surfaces).
Purpose: answer the question the survey was commissioned for.
Did we structure the suites so inaccurately that the tools or the tasks have to change, and if not, what does have to change?

## 1. The verdict, stated first

**The suites are not structured inaccurately.
The tool sets stay.
The tasks stay.
What changes is how three factors render their poles, plus measurement and reporting guards.**

The survey confirms the prediction this assessment was commissioned on: renderer changes, not surface changes.
In detail:

- The structural skeleton of our suites (typed schemas, declared required fields, enums, nested item declarations, cursor pagination with totals, one engine behind two transports) is at or above the quality of every surveyed server.
  Nothing about the tool inventories, the operation semantics, or the task corpus is contradicted by anything the survey found.
- Three factor poles diverge from measured practice and need adjustment: F1's off pole is more verbose than anything shipped (pretty-printing and written-out nulls are attested nowhere), F4's off pole is weaker than the untuned practice of four of five servers, and F6's off pole carries a component (the up-front error catalogue) that zero of five servers ship.
- Three factors survive contact with practice essentially unchanged: F2's composite form is strongly attested, F3's "payload only" off pole is the sample median, and F5's hint dose sits exactly at the cheap end of shipped practice.
- Two shipped guideline mechanisms fall outside our factor set entirely (caller field selection with truncation, and startup-time surface gating), and the write-up must say so, because they bound what an F1 or F6 null can mean.

The rest of this document walks the evidence.
Section 8 is the change list; every item of it was implemented, and the resulting doses are recorded in `docs/modules/interface-layer.md` sections 2.1 to 2.6.

## 2. What real MCP servers do

Synthesised from the survey's five servers (context7, github-mcp-server, playwright-mcp, netdata, markitdown-mcp).
These are five independent vendors, so the medians carry a claim about practice.

**Surface.**
Tool counts run 1 to 115, median 13.
Large servers do not ship the whole surface: GitHub gates 115 tools into 26 toolsets with 6 on by default, Playwright hides 44 of 69 tools behind `--caps`.
Consolidation is the norm at scale: GitHub packs roughly 170 operations into 115 tools via `method` dispatch enums; an unconsolidated one-tool-per-op surface is finer-grained than anything surveyed.

**Descriptions.**
The median tool description is 88 characters, about 22 tokens: one clause of purpose, sometimes one sentence of protocol ("For pagination, use the 'endCursor'...").
The weight sits in operand descriptions, which carry types, formats, examples, and cost advice.
Zero of five servers document error codes in a description or schema.
Zero of five constrain `additionalProperties`.

**Responses.**
Both JSON-emitting servers minify; nobody pretty-prints at the tool boundary.
Zero of four structured-response servers write null or absent fields out.
Envelopes exist (three of five) and range from GitHub's three keys (about 15 percent of a small list) to Netdata's dashboard pass-through (about 45 percent of a small list).
Field projection is normal: GitHub hand-writes "Minimal" types keeping 17 of about 100 repository fields; context7 drops five fields and buckets a score into a label.
Playwright returns Markdown sections, not JSON, and attaches a computed exception-oriented state summary (`Console: 3 errors, 1 warnings`) after state changes.

**Pagination.**
Only GitHub paginates, and it does it properly: cursor plus page/per_page, `totalCount`, has-more flags, and a description that teaches paging.
The other four control volume by other means: result caps, `cardinality_limit`, depth limits, filters, and file offload.
So "no pagination" is common, but "no volume control" is not (four of five have one).

**Errors.**
Four of five name the offending field or value in their ordinary, untuned error path ("missing required parameter: run_id", "'after' (1784900000) must be earlier than 'before' (1784800000)").
Only two of five carry a machine code.
Three of five name a next step.
The high end is GitHub's `StructuredResolutionError`: kind, offending value, field, `candidates` (the valid set), and a hint, built "so agents can parse the JSON body to self-correct without re-prompting".

**Guideline presence.**
Aggregates appear as narrow fields (counts, roll-up summaries) or as whole dedicated tools (Netdata's ranked anomaly finders).
Success-attached hints exist in three of five servers, ranging from a conditional one-line notice to Netdata's 159 to 327 token interpretation advisories; GitHub, the most engineered server, ships none on success.
Composites are the dominant design move at scale (method dispatch, batch mutations with name resolution, encapsulated multi-step analyses).

## 3. What AXI-style CLIs do

Four of the five surveyed CLIs share one SDK and one author, so this half of the sample attests a convention, not the field.

**Output.**
TOON everywhere, machine-first, no separate human format; one tool offers `--json`.
Lists are a count line, a header-declared table, and a `help[n]:` block of next commands.
Aggressive field projection (3 to 11 fields kept), truncation with an in-band notice and a named escape hatch (`readmeChars`, `--full`, temp-file paths), and file offload for anything large.

**Disclosure.**
Layered help (terse top level, per-command detail, 77 to 211 tokens median per command) plus an always-loaded skill of 1,005 to 1,785 tokens.
The skill is the fixed briefing cost of the CLI shape; the "cheap" arm is not free.

**Errors.**
All five: message naming the offending value, a closed machine code set, exit codes 0/1/2, and a `help[n]:` block naming the literal repairing command.
quota-axi adds machine fields (`reason`, `remedyCommand`, `authStatus`) and documents that callers must branch on codes, not prose.

**Aggregation and hints.**
All five pre-compute aggregates; several treat aggregate trustworthiness as a rule (drop a stale total rather than print it, suppress a remedy exactly when it would be wrong).
Hints ride on every response at 10 to 41 tokens for the cheap tools, 100 to 250 for the procedural one, conditional on state and sometimes computed from the payload.

**Measured doses, the survey's most useful output.**
On identical facts: pretty JSON to minified JSON is 1.55x to 1.61x; minified JSON to TOON or CSV is 1.03x at one row, 1.33x at four to ten rows, 2.0x at thirty.
The headline vendor figures above 2x all decompose into a modest syntax term plus a field-dropping term.
Row count decides every rendering dose, because envelopes, headers, and hint blocks are fixed costs.

## 4. How Tokenist's tooling is structured today

For contrast, the current design in one paragraph per layer (full detail in `docs/modules/interface-layer.md`).

The three suites each declare 10 to 16 operations with typed operands, required fields, enums, declared nested item fields, `additionalProperties: false`, cursor pagination with `page_size` caps and `total_count`, and a per-suite error taxonomy.
One deterministic engine per suite executes every cell; factors change presentation only.
F1 off renders a pretty-printed five-key envelope with nulls written out; F1 on drops envelope and nulls and encodes round-trip-checked TOON.
F2 off is one tool per op; F2 on adds six engine-implemented composites.
F3 on adds declared summary fields; F4 on renders error metadata (field, valid values, precondition, alternatives) that F4 off strips to code plus message.
F5 on attaches rule-generated next-step hints; F6 off ships a full generated entry per operation (prose, operands, examples, and the whole error catalogue) while F6 on collapses to a one-sentence abstract with `help <operation>` drill-down.
Two transports emit from one `InterfaceModel`: MCP with injected schemas, CLI with a generated skill document plus standard shell filters.

## 5. Structural comparison: is the suite skeleton realistic?

Dimension by dimension, us against the sample.

| Dimension | Surveyed practice | Tokenist today | Standing |
|---|---|---|---|
| Tool count per surface | median 13, gated at scale | 10 to 16 | in range |
| Granularity | consolidated at scale (method dispatch) | one tool per op | finer than practice; legitimate lower anchor, declare it |
| Operand typing, required, enums | universal in engineered servers | universal | matches |
| Nested item fields declared | norm where applicable (5 of 7 GitHub cases) | declared | matches |
| `additionalProperties` constrained | 0 of 5 | constrained | stricter than practice; benign, declare it |
| One-line tool descriptions | median 88 chars | one sentence | matches |
| Error codes documented up front | 0 of 5 | F6-off does | diverges; F6 change below |
| Response envelope | 3 of 5, 15 to 45 percent of a small list | 5-key envelope | attested, at the fuller end |
| Pretty-printing at the boundary | 0 of 2 JSON servers | F1-off does | unattested; F1 change below |
| Nulls written out | 0 of 4 | F1-off does | unattested; F1 change below |
| Pagination | 1 of 5 (the one record-store server) | all list reads | see below |
| Totals and has-more | GitHub yes, others no | `total_count` everywhere | matches the closest analogue |
| Errors name field and value untuned | 4 of 5 | F4-off does not | below practice; F4 change below |

**On pagination, the one place the sample could be misread.**
Four of five surveyed servers do not paginate, but the sample is dev tooling: docs search, a browser, a metrics engine, a converter.
The one server whose domain is record retrieval over an enterprise-shaped store (GitHub) paginates with cursors, totals, and has-more flags, exactly as our suites do.
The products our suites imitate (Zendesk, PagerDuty, order management systems) paginate in their real APIs, which is where the F1 envelope calibration came from in the first place.
Conclusion: keep pagination and `total_count`; cite GitHub and the imitated products, and note that the survey's non-paginating majority is a domain artifact.
This also means the corpus repair made the right call: `total_count` is realistic and stays, and the defused count templates are fixed by asking questions `total_count` cannot answer, not by removing the field.

**The tasks.**
Nothing in the survey bears against the task corpus.
The corpus problems are ones an earlier internal review already found (one-page reference paths, defused counts, pinned answers), and their fixes stand unchanged.
One survey finding sharpens the reading of task results rather than the tasks themselves: rendering treatments are nearly inert on single-record responses, so F1's plausible effects concentrate on the list-shaped half of the corpus, and per-shape reporting (already required by the analysis plan) is where that will be visible.

## 6. Factor-by-factor: poles against practice

### F1 Compaction: adjust the off pole

The envelope is attested (Netdata ships a 45 percent preamble; GitHub a slimmer one).
Pretty-printing and written-out nulls are attested nowhere: every surveyed structured response is minified with absent fields omitted.
Those two components are worth roughly 1.55x to 1.61x of the achieved 1.94x to 2.47x dose, so the current F1 contrast is majority strawman by the survey's numbers.
The doc's justification ("pretty-printed by every client that shows them to a human") is true of dashboards and false of what arrives in a model's context.

Change: set the off pole to the measured median, minified JSON with the envelope kept and nulls dropped, and re-measure.
Expected honest dose: 1.3x to 2.0x on list-shaped responses, near 1.0x on single-record responses, which is what shipped compaction treatments actually buy.
Keep a decomposition either way: render each reference response three ways (current verbose form, minified envelope form, on pole) so the dose splits into an envelope-and-nulls term and a syntax term, and report it split by list-shaped versus single-record.
Decided 2026-07-30: the honest pole; the alternative (keep the verbose pole as a labelled worst-case anchor) was considered and rejected, because the estimand's off pole is what a typical deployment ships, and the survey shows a typical deployment ships minified without nulls.

Flag for the write-up: the two compaction levers practitioners actually ship, caller field selection (GitHub's `fields` enum, gh-axi's `--fields`) and truncation with a named escape hatch (four of five CLIs, two of five servers), are outside F1 entirely.
F1 measures the minority lever, and an F1 null says nothing about the levers practice reaches for first.

### F2 Aggregation: keep the form, the provenance problem stands

The composite form is the survey's best-attested pattern: method dispatch, batch mutations, encapsulated analyses, one-call bundles.
Two design features of ours are independently attested: returning why an action could not be taken (quota-axi's `boundedBy` and `limitingWindowIds`, GitHub's `candidates`), and counting over every page (gh-axi's `checksSummary`, GitHub's `totalCount`).
"One tool per op" as the off pole is finer-grained than practice, which makes the F2 contrast partly an effect against an unusually granular surface; declare that, do not change it, since consolidation is a confound we deliberately hold constant.

What the survey does not touch is the earlier review's core finding on composites: they were derived from the answer key, not from workflow knowledge.
The survey actually strengthens the fix, because it supplies exactly the public-workflow evidence that independent derivation calls for: shipped composites encapsulate navigation bundles, name-resolution batches, and cross-window arithmetic, none of them a benchmark task's deciding computation.
Guard for reporting: `alert_summary` and `stock_shortfall` exist mainly to avoid page walks, and only one of five servers returns totals, so their effect is partly a pagination artifact; report them separately from the four decision-shaped composites.

### F3 Summaries: keep both poles, add the suppression invariant

"Payload only" is the sample median (four of five, including the most engineered server), so the off pole has the least strawman risk of the six.
The on pole matches the one good shipped implementation (Playwright's exception-oriented `Page` section: count problems, show status only when abnormal).
One refinement is independently implemented by three surveyed tools and is worth adopting as a testable property: a summary that cannot be computed correctly from the returned facts must be absent, not approximate.
quota-axi drops stale aggregates entirely, gh-axi refuses an untrustworthy total, lavish-axi suppresses uncertain findings.
Add that invariant to F3-on with a test, so F3 cannot score by asserting what the payload does not support.

### F4 Actionable errors: adjust the off pole, the highest-value change

The current off pole (bare code plus message) is below the untuned practice of four of five servers, which name the offending field and value in their ordinary error path.
The current on pole computes resolutions (the eligible method, the current on-call, the fitting warehouses), which the earlier review already flagged as an oracle.
The survey resolves both ends into one clean contrast:

- Off pole: code plus a message that names the offending field and value ("refund_amount 250.00 exceeds the limit"), because that is what untuned servers ship.
- On pole delta: exactly the three things untuned errors do not carry, the enumerated valid values or candidate set, the precondition or state that caused the failure, and a named alternative operation in a machine-usable field.

This dovetails with the diagnosis-versus-prescription classification and fills its precedent column: enumerated candidates are attested (GitHub `candidates`, Netdata's "use the list_nodes tool", quota-axi's supported-provider list), machine remedy fields are attested (quota-axi `remedyCommand`), closed error-kind sets are attested (GitHub 6, AXI CLIs 4 to 9).
Resolved identities and feasibility computations are not attested: no surveyed system resolves a roster or computes a feasible-alternative set inside an error.
One honest boundary case for the classification table: `capacity_exceeded` naming warehouses with room is arguably a candidate set for the warehouse operand, and quota-axi's `limitingWindowIds` is a colorable precedent; the classification decision is that table's to make, but it should cite this rather than silently drop the field.
Re-measure and re-publish the F4 dose after the change, as the delta will shrink and must not be compared against withdrawn numbers.

### F5 Hints: keep both poles, instrument the cost

"None on success" is attested (two of five servers, including GitHub).
Our one-to-three-option dose lands exactly on the cheap end of practice (gh-axi 20 to 41 tokens, npm-axi 10 to 20, against a wild range up to 330).
Conditionality, which our (condition, suggested op) rules already implement, is the property every shipped hint system has.

The survey also validates the 1.1 hint-content rule from the review side: every shipped hint in the sample is mechanics, payload arithmetic, or a pointer to the operation that answers the question; none contains domain policy answers.
Netdata's long advisories, the strongest hints surveyed, explain how to interpret the caller's own query, not what the answer is.
So the cheating test is not just a leak repair, it is what practice looks like.

One instrumentation gap: a hint block is about 46 percent of a two-row response and 6 percent of a thirty-row one, so F5-on adds tokens where F1-on removes them, and on detail-shaped tasks the two treatments are comparable in size and opposite in sign.
Record hint bytes and tokens per run, or the F1-by-F5 interaction in the factorial is uninterpretable.
A bounded-treatment note for the write-up: our hints are surface-declared tables (correct for genericity, invariant 6), while the strongest shipped hints are computed from the payload (chrome-devtools-axi naming the actual element); the on pole tests the table form only.

### F6 Progressive disclosure: adjust the off pole's composition, keep its magnitude

The off pole's magnitude is defensible: GitHub's shipped schemas average about 344 tokens per tool, so 1,700 to 4,600 tokens for 10 to 16 operations is in range.
Its composition is not: the up-front error catalogue is shipped by zero of five servers, and the doc sentence "That is what a real MCP server ships" (`interface-layer.md`, section 2.3) is wrong for that component and right for the operand block.
The inventory suite makes it worse: an earlier review pass already found its error declarations are false (every mutating op declares all nine codes), and the F6-off document inflated by false error documentation is the largest dose in the study (6.2x).

Change: move the error catalogue behind `help <operation>` in both poles, so the off pole matches the sample; recover any lost magnitude from the attested component, a fuller operand block with types, requirement, enums, and worked examples, which practice ships at scale.
Fix the doc sentence either way.
Sequence with the per-operation error-declaration repair and re-measure the F6 dose table once, after both land.
Optional: lean the abstract; ours indexes at 16 to 32 percent of the corpus where every surveyed ladder is 3 to 20 percent, which caps the achievable dose.

Flag for the write-up, load-bearing for reading an F6 null: the dominant shipped form of progressive disclosure is startup-time surface gating (GitHub toolsets, Playwright `--caps`), which we cannot test without breaking capability parity (invariant 1).
F6 as built bounds the description-depth form of the guideline only.

## 7. Transports and the practices no factor covers

**Transport fixed costs.**
Every AXI CLI front-loads a skill of 1,005 to 1,785 tokens, so the CLI shape is not free, and our generated skill document is the same mechanism.
We already record `surface_declared_bytes` and `surface_briefing_bytes` per run; the exposure report should print the two arms' fixed costs side by side, because that number decides whether the transport comparison is fair, and the survey shows practice pays it too.
The vendors' own transport claims (Playwright's README recommending CLI over MCP for coding agents, gh-axi's benchmark showing under 2 percent token difference against raw `gh` with the whole claimed benefit in success rate) are motivation-grade only, but they set the expectation that transport moves turns and success more than tokens.

**Shipped practices outside F1 to F6.**
Definitive empty states, truncation disclosure with named escape hatches, ambient context via hooks, and machine-readable remedy fields all appear in practice and map to no factor.
The factor set is locked and none of these justifies reopening it; they belong as one-line scope declarations in the write-up so a reader knows what the six factors do not cover.

## 8. The change list

Everything above reduces to the following, all of which was then implemented.

1. F1: set the off pole to minified JSON with the envelope kept and nulls dropped (decided 2026-07-30); add the three-way rendering decomposition; report the dose split by response shape; flag field selection and truncation as unmeasured levers.
2. F4: move field-and-value naming into the off pole; cap the on pole at candidates, precondition, and a named alternative operation; feed the survey's precedents into the classification table; adopt a closed error-kind set; re-measure the dose.
3. F6: move the error catalogue behind `help` in both poles, recover magnitude from the operand block, fix the false doc sentence, re-measure after 2.4; add the surface-gating scope note.
4. F3: add the summary-suppression invariant with a test.
5. F5: record hint bytes and tokens per run; add the bounded-treatment note.
6. F2: report the two pagination-avoidance composites separately from the four decision composites; record whether off-pole lists return totals; feed the survey's workflow evidence into the independent derivation.
7. Transports: print both arms' fixed briefing costs side by side in the exposure report.
8. Declarations, one line each, in the suite docs and report templates: pagination justified by the imitated products rather than the MCP sample median; `additionalProperties` stricter than practice; one-tool-per-op finer than practice; the four uncovered practices from section 7.

## 9. Caveats on the evidence

- n=5 per class; the MCP medians are a sample of independent vendors, the CLI medians are one convention (four tools share an SDK and an author).
- The MCP sample under-represents record-store enterprise servers; GitHub is the only close analogue to our suites' domain, which is why section 5 weights it over the sample median for pagination and totals.
- Token counts are `cl100k_base`, a stand-in for the Claude tokenizer; ratios are more trustworthy than absolute counts, and the requirement to measure F1's dose in tokens still applies.
- Several verbatim captures in the survey are reconstructed from response-building code rather than recorded fixtures, and are labelled as such there.
