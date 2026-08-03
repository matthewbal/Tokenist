# MCP and AXI tool survey: results

Findings for the survey defined in `research/mcp-axi-tool-research.md`.
To the researching agent: read the brief first and follow its section 5 format and section 4 rules; in particular, write sections 1 and 2 below before reading any Tokenist interface code, and only then write section 3.

Status: complete, 2026-07-30. All ten tools in the brief's section 6 surveyed; sections 1 and 2 were written before any Tokenist interface code was read, and section 3 after reading `docs/modules/interface-layer.md` sections 2 to 2.3 only.

Survey method: shallow clones of the ten repos in the brief's section 6 (sparse checkouts for the two monorepos), read as source, docs, and fixtures; nothing installed, built, or executed; every clone deleted after its section was written.
Token counts throughout are `tiktoken` `cl100k_base` (tiktoken 0.13.0), used as a stand-in for the Claude tokenizer, which is not distributed; byte counts are exact.
Two coverage notes carried up from section 1: the briefed netdata URL is an operator-facing README that answers almost none of the checklist, so that section is built from the C implementation beside it plus the repository's own OpenAPI document; and playwright-mcp's surveyed repo contains no source, which lives in the `microsoft/playwright` monorepo and was surveyed there.

## 1. Per-tool findings

### 1.1 Context7 MCP (`@upstash/context7-mcp`)

- URL: https://github.com/upstash/context7
- Surveyed at commit `b89a04e620d9d31aadb77da477daf95546cfaeac`, 2026-07-29, nearest tag `@upstash/context7-mcp@3.2.5`; `server.json` declares npm package version 2.0.2 and the bundled OpenAPI document is "Context7 Public API" v2.0.0.
- Files read: `packages/mcp/src/index.ts`, `packages/mcp/src/lib/utils.ts`, `packages/mcp/src/lib/api.ts`, `packages/mcp/src/lib/types.ts`, `docs/openapi.json`, `README.md`, `skills/context7-mcp/SKILL.md`, `server.json`.

**Surface size and disclosure** (source: `packages/mcp/src/index.ts:134`, `:221`).
Two tools, `resolve-library-id` and `query-docs`, both registered unconditionally at server construction, so both are in context from the first turn.
There is no search, help, or list-tools indirection of its own.
`prompts`, `resources`, and `resourceTemplates` capabilities are registered but return empty arrays (`:264-271`), so no documentation is layered behind resources.
Disclosure layering exists outside the protocol instead: the repo ships `skills/context7-mcp/SKILL.md` (2,727 bytes) and `skills/context7-cli/` with a `references/` subdirectory, which is the Claude-skill progressive-disclosure pattern rather than an MCP one (docs).
The server also sets a 632-character `instructions` string on the server object (source, `:128`), which is a third documentation layer above the per-tool descriptions: it is entirely routing guidance ("Use even when you think you know the answer", "Do not use for: refactoring...").

**Description length** (source, measured with `tiktoken` `cl100k_base`).

| item | chars | bytes | tokens |
|---|---|---|---|
| `resolve-library-id` description | 2,006 | 2,006 | 400 |
| `query-docs` description | 429 | 429 | 88 |
| server `instructions` | 632 | 636 | 127 |
| `resolve-library-id.query` operand | 342 | 342 | 67 |
| `resolve-library-id.libraryName` operand | 238 | 240 | 56 |
| `query-docs.libraryId` operand | 258 | 258 | 72 |
| `query-docs.query` operand | 732 | 734 | 150 |

Median tool description here is 1,218 chars over n=2, range 429 to 2,006.
Total tool-surface text (2 descriptions + 4 operand descriptions + instructions) is 4,645 bytes / 960 tokens for two tools.
Descriptions are not one-liners and are not merely semantic: `resolve-library-id`'s carries a field-by-field explanation of its own response shape, a numbered selection procedure, a response-format instruction to the model, and a call-budget cap ("Do not call this tool more than 3 times per question").
Operand descriptions carry inline examples ("'Next.js' instead of 'nextjs'") and good/bad contrasts ("Good: 'How to set up authentication with JWT in Express.js' ... Bad (too vague): 'auth'").
No operand description documents errors.

**Input schema richness** (source, `:171`, `:230`).
Four operands total, every one `z.string()` with a `.describe()`, all required, no optionals.
No enums, no numbers, no booleans, no nested objects, no arrays anywhere in the input surface, so the "are nested item fields declared" question does not arise for this server.
`additionalProperties` is not set by the server; whatever the MCP TypeScript SDK's zod-to-JSON-Schema conversion emits is what ships.
Notably the server compensates for schema-vs-prose drift at the transport layer instead of in the schema: `installTransportArgAliasing` (`:276-328`) silently rewrites hallucinated operand names (`userQuery`, `question` to `query`; `context7CompatibleLibraryID`, `libraryID`, `libraryName` to `libraryId`) before validation, with the comment "LLM clients often echo phrasing from tool descriptions instead of the literal schema keys, which trips Zod validation before the tool runs".
That is direct shipped evidence that operand-name discoverability is a real failure mode in practice.

**Response style** (source: `utils.ts:24-83`; the record contents are the vendor's own documented example, docs: `docs/openapi.json`).
The upstream HTTP API returns a JSON envelope, `{"results": [...], "searchFilterApplied": false}`, with 13 declared per-item fields.
The MCP tool does not pass that through.
It projects each record into a labelled plain-text block, drops five fields (`branch`, `lastUpdateDate`, `state`, `totalTokens`, `stars`), buckets the numeric `trustScore` into a `High`/`Medium`/`Low`/`Unknown` label because that is "an interpretable label for LLM consumption" (source comment, `utils.ts:5`), omits any field whose value is absent or sentinel (`-1`), and joins multiple results with a `\n----------\n` rule under a single `Available Libraries:` heading.
There is no status field, no metadata, no pagination wrapper, no count of results, and no nulls: absent fields are simply not emitted.
Timestamps do not survive the projection at all.
`query-docs` returns the upstream documentation body as one opaque text blob (`index.ts:249-261`), so the second tool has no structure to measure.

Verbatim, the vendor's documented API record for one library (docs, `docs/openapi.json`, `paths./v2/libs/search.get.responses.200...example`):

```json
{
  "results": [
    {
      "id": "/facebook/react",
      "title": "React",
      "description": "A JavaScript library for building user interfaces",
      "branch": "main",
      "lastUpdateDate": "2025-01-15T10:30:00.000Z",
      "state": "finalized",
      "totalTokens": 500000,
      "totalSnippets": 2500,
      "stars": 220000,
      "trustScore": 10,
      "benchmarkScore": 95.5,
      "versions": ["v18.2.0", "v17.0.2"]
    }
  ],
  "searchFilterApplied": false
}
```

And the tool text the model actually receives for that same record (reconstructed by applying `formatSearchResults`/`formatSearchResult` from `utils.ts` to the documented example above, since the repo ships no recorded MCP-level fixture):

```
Available Libraries:

- Title: React
- Context7-compatible library ID: /facebook/react
- Description: A JavaScript library for building user interfaces
- Code Snippets: 2500
- Source Reputation: High
- Benchmark Score: 95.5
- Versions: v18.2.0, v17.0.2
```

Sizes for the one-record case: the minified upstream JSON record is 338 bytes / 119 tokens, pretty-printed 376 bytes / 138 tokens, and the rendered tool text is 252 bytes / 70 tokens.
That is a 1.7x token reduction from minified JSON to the shipped rendering, of which roughly half comes from dropping fields and half from removing JSON punctuation and quoting.

**Pagination convention**: none, in either tool (source, `api.ts:110-136`).
The search call sets only `query` and `libraryName` on the URL; there is no limit, offset, cursor, or page operand at any layer, no total-count field, and no has-more indicator.
The result-set size is whatever the backend decides.
The only volume control in the whole surface is prose: "Do not call this tool more than 3 times per question."

**Error style** (source, `api.ts:15-38`, `index.ts:194-205`, `:249-261`).
This is the most distinctive finding for this server: failures are not returned as MCP errors at all.
Every failure path returns a normal successful tool result whose `content[0].text` is an English sentence, with no `isError`, no code, and no structured detail.
The upstream HTTP layer does have a structured error shape, `{"error": "<code>", "message": "<prose>"}` (docs, `docs/openapi.json`, `components.schemas.Error`, both fields required), but the MCP layer keeps only `message` and throws the code away.
Status-derived fallbacks are hand-written and each one names a next action.

Verbatim errors, all from the vendor's own documented examples (docs, `docs/openapi.json`):

```json
{"error": "invalid_library_id", "message": "Invalid library ID format. Expected: `/owner/repo` for GitHub repositories, or `/<source>/<id>` for other sources (the URL path of the library on context7.com)"}
{"error": "tag_not_found", "message": "Tag \"v1.0.0\" not found for library \"/owner/repo\". Available tags: v2.0.0, v1.5.0"}
{"error": "no_libraries_found", "message": "No libraries found for \"nonexistent-lib\". Try a different search term."}
```

And verbatim what the model sees at the MCP boundary (source, `api.ts:31-36` and `api.ts:164-168`):

```
The library you are trying to access does not exist. Please try with a different library ID.
Invalid API key. Please check your API key. API keys should start with 'ctx7sk' prefix.
Rate limited or quota exceeded. Create a free API key at https://context7.com/dashboard for higher limits.
Documentation not found or not finalized for this library. This might have happened because you used an invalid Context7-compatible library ID. To get a valid Context7-compatible library ID, use the 'resolve-library-id' with the package name you wish to retrieve documentation for.
```

The last of those is 297 bytes / 62 tokens and is the clearest shipped example of an actionable error in the whole MCP sample: it states the condition, guesses the cause, and names the exact tool to call next.
The `tag_not_found` example enumerates valid values ("Available tags: v2.0.0, v1.5.0").
So: message-only at the MCP boundary, code-and-message one layer below it, and the messages do name the offending value, sometimes the valid set, and usually a next step.

**Guideline presence.**
Pre-computed summaries: partially, in the sense that `trustScore` 10 becomes `Source Reputation: High` and `totalSnippets` is surfaced as a coverage proxy the description tells the model how to rank on; there are no aggregate or roll-up fields.
Hints: yes, and in three places - the server `instructions` (when to use the server at all), inside tool descriptions (the numbered selection procedure and the 3-call cap), and inside error text (the "use `resolve-library-id`" pointer).
There is also a conditional in-band notice, "**Note:** Your results only include libraries matching your teamspace's library filters..." with a dashboard URL, prepended to results when a filter was applied (source, `utils.ts:73-77`) - that is an unsolicited state-explaining hint attached to a successful list response.
Composite or workflow operations: no, but the two tools are an explicitly sequenced pipeline, and the sequencing is enforced only by prose ("You MUST call this function before 'Query Documentation'"), not by the schema.

### 1.2 GitHub MCP Server (`github/github-mcp-server`)

- URL: https://github.com/github/github-mcp-server
- Surveyed at commit `d080b23f593d153808fc212dc9a69d6e38ef68c9`, 2026-07-29, nearest tag `v1.7.0`.
- Files read: `pkg/github/__toolsnaps__/*.snap` (115 files), `pkg/github/minimal_types.go`, `pkg/github/issues.go`, `pkg/github/csv_output.go`, `pkg/github/csv_output_test.go`, `pkg/github/fields_filtering_test.go`, `pkg/github/projects_resolver.go`, `pkg/github/projects_resolver_test.go`, `pkg/github/projects_batch_test.go`, `pkg/errors/error.go`, `pkg/tooldiscovery/search.go`, `pkg/github/tools.go`, `docs/error-handling.md`, `docs/insiders-features.md`, `docs/toolsets-and-icons.md`, `README.md`.
- This repo is the best-instrumented server in the sample: it keeps a committed JSON snapshot of every tool's advertised schema under `pkg/github/__toolsnaps__/`, so every schema number below is read off the shipped artefact rather than inferred.

**Surface size and disclosure** (source: 115 `__toolsnaps__` files; docs: `README.md:437`, `docs/toolsets-and-icons.md`).
115 tools are defined, grouped into 26 declared toolsets of which 6 carry `Default: true`.
All tools in the enabled toolsets are presented up front; there is no per-request tool search in the protocol.
Disclosure is instead a startup-time surface cut, and the README says so in exactly the terms this benchmark uses: "Enabling only the toolsets that you need can help the LLM with tool choice and reduce the context size" (docs, `README.md:437`).
`--read-only` is a second cut on the same axis, and `--tools` a third for individual tools.
Serialised as JSON, all 115 schemas together are 139,851 bytes / 39,505 tokens, so the full surface is roughly a 40k-token context tax and the toolset flags are how a deployment avoids paying it.
There is a fuzzy tool-search implementation in `pkg/tooldiscovery/search.go` (source), scoring on name, description, and parameter tokens with `DefaultMaxSearchResults = 3`, but I found no code path registering it as a callable tool in this commit, so treat it as present-but-unwired.
The second disclosure mechanism is surface consolidation: 16 tools take a `method` operand with an enum of sub-operations (source, snapshots), for example `pull_request_read` with 9 methods, `projects_write` with 7, `actions_get` with 6, `issue_write` with `create`/`update`.
Without that consolidation the surface would be roughly 170 tools rather than 115.

**Description length** (source, 115 snapshots, `tiktoken` `cl100k_base`).

| statistic | chars | tokens |
|---|---|---|
| median | 69 | 13 |
| mean | 118 | 23 |
| min | 17 (`create_gist`) | 3 |
| max | 1,115 (`pull_request_review_write`) | 241 |
| total across 115 tools | 13,570 | 2,699 |

The distribution is bimodal by design: plain single-purpose tools get one clause, and the 16 method-dispatch tools get long descriptions because they must document which operands apply to which method.
`list_issues` is representative of the middle: "List issues in a GitHub repository. For pagination, use the 'endCursor' from the previous response's 'pageInfo' in the 'after' parameter." (source, `list_issues.snap`), that is, one sentence of purpose plus one sentence of protocol.
Operand descriptions carry the real weight - a median tool description of 69 chars sits above a schema whose per-operand descriptions are far longer, and it is the operand descriptions that carry examples, type coercion rules, and formats ("For dates, YYYY-MM-DD. For numbers, the numeric value as a string.").
No description in the sample documents error codes.

**Input schema richness** (source, 115 snapshots).

| property | count / 115 |
|---|---|
| every declared operand has a `type` | 114 (one tool has zero operands) |
| every declared operand has a `description` | 114 |
| declares `required` | 108 |
| has at least one enum (own or array `items`) | 56 |
| has at least one non-string scalar operand | 80 |
| has at least one array operand | 20 |
| has an object or object-array operand | 7, of which 5 declare the nested item's own properties and 2 leave it opaque |
| sets `additionalProperties` | 0 |

Median operands per tool is 5, range 0 to 20.
Nested declaration is the norm, not the exception: `list_issues.field_filters` declares `items` as an object with `field_name` and `value`, each with its own description, and its own `required: [field_name, value]` (source, `list_issues.snap`).
`additionalProperties` is set on no tool in the sample.
Eleven tools carry a `fields` operand for response field selection, typed as an array of enums, with the enum being the exact JSON keys of the response type (`get_file_contents`, `list_commits`, `list_issues`, `list_pull_requests`, `list_releases`, `projects_get`, `projects_list`, `search_code`, `search_issues`, `search_pull_requests`, `set_issue_fields`).
Its description is written for the token budget: "Use this to reduce response size when you only need specific fields; omitting 'body' and 'field_values' in particular drops the largest per-result data" (source, `list_issues.snap`), and the source comments name the heaviest field per tool explicitly ("The body and field_values fields are the heaviest, so omitting them is the main lever for shrinking large result sets", `minimal_types.go:30-38`).

**Response style** (source: `minimal_types.go`, `issues.go:2880-2910`).
Bare-ish envelope, minified JSON, no nulls, ISO-8601 timestamps.
Every response type is a hand-written "Minimal" projection of the upstream GitHub API object, not a pass-through: `MinimalRepository` keeps 17 of the REST repository object's ~100 fields, `MinimalUser` keeps 5 of ~30, `MinimalIssue` keeps 26 with almost every one tagged `omitempty` so absent values are not emitted at all.
`json.Marshal` is used directly, so output is minified with no indentation.
List envelopes carry exactly three keys: the item array under a domain name (`issues`, `items`, `commits`), `totalCount`, and `pageInfo`.
There is no status field and no request echo.
Timestamps are `time.RFC3339` strings.

Verbatim, the `list_issues` payload for the repository's own test fixture (reconstructed: the record values are the committed GraphQL fixture at `pkg/github/fields_filtering_test.go:290-315`, projected through `fragmentToMinimalIssue` and `json.Marshal` exactly as `issues.go:2902` does; the repo asserts on parsed fields rather than storing the marshalled text):

```json
{"issues":[{"number":123,"title":"First Issue","body":"This is a reasonably long issue body to add bytes","state":"OPEN","user":{"login":"user1"},"comments":1,"created_at":"2023-01-01T00:00:00Z","updated_at":"2023-01-01T00:00:00Z"}],"totalCount":1,"pageInfo":{"hasNextPage":false,"hasPreviousPage":false,"startCursor":"","endCursor":""}}
```

337 bytes / 101 tokens for one issue; pretty-printed the same object would be 471 bytes / 156 tokens, so minification alone is worth 1.55x in tokens.
The same call with `fields: ["number","title"]` returns 153 bytes / 39 tokens, a 2.6x token reduction on a one-item list, and the wrapper metadata survives the filter.

The most directly relevant find in the whole survey is that this server ships a second, more compact rendering of the same list payloads behind a feature flag.
CSV output mode (source: `pkg/github/csv_output.go`; docs: `docs/insiders-features.md:165-186`) wraps every default-toolset `list_*` tool and converts the JSON text to CSV: nested objects flattened to dot-notation columns (`user.login`), arrays joined with `;` in a single cell, `body` whitespace-normalised "so multiline Markdown does not expand a list response into many output lines", and envelope metadata (`pageInfo.*`, `totalCount`) hoisted into `#`-prefixed preamble lines before a blank line.
The documented rationale is "intended to reduce response context for agents when scanning or summarising lists of GitHub data", and the docs are explicit that the tool schema does not change and no operand selects the format: "the server controls the response format through the Insiders feature flag".

Verbatim, the CSV rendering of the same fixture (reconstructed by applying the documented format rules and `jsonTextToCSV`'s behaviour as asserted in `pkg/github/csv_output_test.go:131-155`):

```
# pageInfo.endCursor: 
# pageInfo.hasNextPage: false
# pageInfo.hasPreviousPage: false
# pageInfo.startCursor: 
# totalCount: 1

body,comments,created_at,number,state,title,updated_at,user.login
This is a reasonably long issue body to add bytes,1,2023-01-01T00:00:00Z,123,OPEN,First Issue,2023-01-01T00:00:00Z,user1
```

Measured dose of the CSV treatment, on identical facts:

| rendering | 1 issue | 10 issues |
|---|---|---|
| minified JSON | 337 B / 101 tok | 2,399 B / 780 tok |
| CSV with `#` preamble | 316 B / 98 tok | 1,478 B / 587 tok |
| ratio (JSON to CSV) | 1.07x B, 1.03x tok | 1.62x B, 1.33x tok |

The header and preamble are fixed overhead, so the treatment is worth nothing at n=1 and grows towards the column-name saving as n grows.
This matters for calibration: a real vendor's shipped compaction treatment, over already-minified and already-trimmed JSON, buys about 1.3x in tokens at ten rows, not an order of magnitude.

**Pagination convention** (source, snapshots).
29 of 115 tools take pagination operands, and the convention is split by API: GraphQL-backed tools take a cursor (`after`, with `pageInfo.endCursor` returned), REST-backed tools take `page` / `per_page` with documented defaults ("Page number for pagination (default: 1)", "Results per page for pagination (default: 30, max: 100)").
Both a total and a has-more indicator are returned: `totalCount` on GraphQL list envelopes, `total_count` plus `incomplete_results` on search envelopes, and `pageInfo.hasNextPage` / `hasPreviousPage`.
The `list_issues` description spends its second sentence teaching the model how to page.

**Error style** (source: `pkg/errors/error.go`, `docs/error-handling.md`; fixtures: `pkg/github/actions_test.go`, `pkg/github/projects_resolver_test.go`).
There are two distinct tiers, and the split is a documented design principle: "User-actionable errors (authentication failures, rate limits, 404s) should be returned as failed tool calls ... Developer errors (JSON marshaling failures, internal logic errors) should be returned as actual Go errors" (docs, `docs/error-handling.md`).

Tier one, the common case, is a prose message on an `isError` tool result, prefixed with the operation that failed.
Verbatim (fixture, `pkg/github/actions_test.go:524` and `:83`):

```
missing required parameter: run_id
missing required parameter: method
```

Verbatim (source, `pkg/errors/error.go:172-177`):

```
failed to list issues: GitHub API rate limit exceeded. Retry after 1m30s.
failed to list issues: GitHub secondary rate limit exceeded. Wait before retrying.
```

That first tier names the offending field when the failure is a missing operand, and names a wait time when the failure is a rate limit, but it does not enumerate valid values and does not name a next tool.

Tier two is a machine-readable structured error, and it reads like a specification of an actionable-error pole.
`StructuredResolutionError` (source, `pkg/errors/error.go:223-266`) serialises to JSON as the tool result's text, with fields `error` (one of six kinds: `field_not_found`, `field_ambiguous`, `option_not_found`, `option_ambiguous`, `item_not_in_project`, `wrong_field_type`), `name` (the offending value), `field`, `candidates` (the valid values), and `hint` (prose).
The source comment states the intent outright: "Agents can parse the JSON body to self-correct without re-prompting."
Verbatim (reconstructed: field order and hint text from `pkg/github/projects_resolver.go:247-252`, values from the fixture assertions at `pkg/github/projects_batch_test.go:313-316`):

```json
{"error":"option_not_found","name":"Missing","candidates":[{"name":"Todo"}],"hint":"no option named \"Missing\" on field \"Status\"; see candidates for available options"}
```

167 bytes / 45 tokens.
Its siblings show the same shape carrying a disambiguation instruction rather than a value list: `"multiple fields share this name; pass updated_field.id to disambiguate"` (source, `projects_resolver.go:200`), and a type mismatch that names both the actual and the expected state: `"field %q has data type %q but %q was expected"` (`:211`).
Errors are also stored in the request context for middleware inspection, which is observability rather than agent-facing content.

**Guideline presence.**
Pre-computed aggregates: yes, but narrowly.
`MinimalSubIssuesSummary` returns `{total, completed, percent_completed}` on an issue that has children (source, `minimal_types.go:499-504`), `comments` is a count rather than the comment bodies, `MinimalDiscussionComment` carries `replyTotalCount`, and search envelopes carry `total_count`.
There are no cross-record roll-ups of the "how many of these are overdue" kind.
Summaries of the "here is what you must act on" kind: no.
Hints: present in errors (`StructuredResolutionError.Hint`) and in descriptions (the pagination sentence, the field-selection cost advice), and absent from successful responses - I found no next-step or suggested-command content attached to a success anywhere in `pkg/github/`.
Composite and workflow operations: yes, and this is the server's dominant design move.
Sixteen `method`-dispatch tools collapse related operations behind one schema; `projects_write` has an `update_project_items` batch method that resolves field and option names, then applies one mutation per item; `pull_request_review_write` encapsulates the create-pending / comment / submit review lifecycle; `assign_copilot_to_issue` encapsulates an agent hand-off.
The server also instruments the effect of its own compaction: `recordFieldsUsageFor` emits per-call telemetry of filtered-versus-full response bytes (source, `issues.go:2908`, `pkg/github/fields_filtering_test.go:356-393`), which is a vendor measuring the same dose this benchmark measures.

### 1.3 Playwright MCP (`@playwright/mcp`)

- URLs: https://github.com/microsoft/playwright-mcp (package, docs, tests) and https://github.com/microsoft/playwright (the actual source).
- Surveyed at `playwright-mcp` commit `55679f5f3d4b4f3e2534ec0ce2fc5683ba2eaf3f`, 2026-07-15, tag `v0.0.78`, package version 0.0.78; and `playwright` monorepo commit `0e057b2605499fca6c73419e0ca404fc77be7dd5`, 2026-07-29 (sparse checkout of `packages/playwright-core/src/tools`).
- Note for the record: `playwright-mcp/src/README.md` says "Where is the source? Playwright MCP source code is located in the Playwright monorepo", so the surveyed repo itself contains only the README, tests, and packaging. The schema and response code below is read from the monorepo.
- Files read: `playwright-mcp/README.md` (the tool list is generated from the schemas by `update-readme.js`), `playwright-mcp/tests/*.spec.ts`, `playwright-mcp/tests/fixtures.ts`, `playwright-core/src/tools/backend/response.ts`, `.../backend/network.ts`, `.../backend/tool.ts`, `.../backend/tab.ts`, `.../backend/find.ts`, `.../backend/verify.ts`.

**Surface size and disclosure** (docs: `README.md:848-1560`; source: `backend/*.ts`).
69 tools are documented, and they are gated in capability groups: 23 core automation plus 1 tab management plus 1 browser installation are on by default, and 44 more are opt-in through `--caps` (`config` 1, `network` 4, `storage` 17, `devtools` 11, `vision` 6, `pdf` 1, `testing` 5).
So the default surface is about 25 tools and roughly two thirds of the tool surface is hidden unless a deployment asks for it.
The backend source defines 78 tools in total, the extra ones being `skillOnly` variants not exposed over MCP.
There is no in-protocol tool search.

Beyond tool gating, this server has the most developed response-level disclosure in the MCP sample, and it works three ways.
First, a coarse-to-fine tool pair: `browser_network_requests` "Returns a numbered list of network requests since loading the page. Use browser_network_request with the number to get full details", and `browser_network_request` takes that 1-based index plus an optional `part` enum (`request-headers`, `request-body`, `response-headers`, `response-body`) to fetch one slice (source, `network.ts:30-102`).
That is a three-level ladder: index line, then headers and general metadata, then a single body.
Second, caller-side truncation levers: `browser_snapshot` takes `depth` ("Limit the depth of the snapshot tree") and `browser_find` exists purely as a cheap substitute for a full snapshot, with its 340-character description spelling out the economics: "Returns matching snapshot nodes with a few lines of surrounding context (like search snippets) ... which is cheaper than capturing the whole snapshot when you only need to locate an element and its ref" (source, `find.ts`; docs, `README.md:943-950`).
Third, out-of-context offload: 11 tools take a `filename` operand whose effect is to write the payload to disk and return a Markdown link instead of the content (`browser_console_messages`, `browser_evaluate`, `browser_network_request`, `browser_network_requests`, `browser_run_code_unsafe`, `browser_snapshot`, `browser_take_screenshot`, `browser_set_storage_state`, `browser_storage_state`, `browser_start_video`, `browser_pdf_save`).
The server can also force that offload for snapshots regardless of the caller (`response.ts:286-295`), turning the largest section of the response into a one-line link.

The README also states the vendor's own view of the MCP-versus-CLI trade in the exact terms this benchmark's transport factor tests (docs, `README.md:7-11`):

> **CLI**: Modern **coding agents** increasingly favor CLI–based workflows exposed as SKILLs over MCP because CLI invocations are more token-efficient: they avoid loading large tool schemas and verbose accessibility trees into the model context, allowing agents to act through concise, purpose-built commands.

**Description length** (docs, parsed from the generated tool list in `README.md`, n=69).

| statistic | chars | tokens |
|---|---|---|
| median tool description | 34 | 6 |
| mean | 57 | 11 |
| min | 14 (`browser_close`, "Close the page") | 3 |
| max | 340 (`browser_find`) | 66 |
| total across 69 tools | 3,933 | 747 |

Operand descriptions again dominate: 137 operand descriptions, median 54 chars, 1,721 tokens in total, versus 747 tokens for all the tool descriptions put together.
Descriptions are terse and behavioural, and the few long ones exist to steer tool choice ("Take a screenshot of the current page. You can't perform actions based on the screenshot, use browser_snapshot for actions.") or to justify a cheaper option.
No description documents errors.

**Input schema richness** (source, zod schemas in `backend/*.ts`).
Every operand is typed and, with few exceptions, described: 132 `.describe()` calls across the backend, 70 `.optional()`, 16 `z.enum`, 24 `z.number`, 12 `z.boolean`, 7 `z.array`, 5 `.default()`.
Median operands per tool is 2, range 0 to 8, and 14 tools take none.
Nested object operands are declared rather than opaque: `browser_fill_form.fields` is an array of objects, and `browser_drop.data` is documented as "a map of MIME type to string value (e.g. {\"text/plain\": \"hello\", ...})".
`additionalProperties` is whatever zod-to-JSON-Schema emits; nothing in the tool definitions sets it.
Validation messages are attached to operands where useful, for example the network filter's `.refine(v => !v || isRegexString(v), { message: 'Invalid regular expression' })`.

**Response style** (source, `backend/response.ts:158-320`).
This server does not return JSON at all by default.
Every tool result is one Markdown text block assembled from optional `### `-titled sections, emitted in a fixed order: `Error`, `Result`, `Ran Playwright code` (in a `js` code fence), `Open tabs`, `Page`, `Modal state`, `Snapshot` (in a `yaml` fence, or a link), `Events`, `Paused`.
Empty sections are dropped entirely, so there is no null-field padding and no fixed envelope.
`isError: true` is set on the MCP result when an `Error` section exists.
Two alternative renderings exist as options: `raw` keeps only `Error`, `Result`, and `Snapshot`, and drops the `### ` headers; `json` emits `JSON.stringify(payload, null, 2)` with one key per lower-cased section title (source, `response.ts:161-199`), which is the only pretty-printed JSON in the MCP sample.

The `Page` section is the interesting part for this benchmark: it is appended to responses on state change or snapshot request, and it is a computed state summary rather than a data dump (source, `response.ts:323-335`):

```
- Page URL: https://example.com/orders
- Page Title: Orders
- HTTP status: 500 Internal Server Error
- Console: 3 errors, 1 warnings
```

Console output is counted rather than included, and the HTTP status line only appears when the status is not 2xx, so the summary is written to surface exceptions.
The same pattern recurs in `Events` ("- New console entries: <link>") and in the tab list, where each tab is one line: `- 0: (current) [Orders](https://example.com/orders)`.

Verbatim, the shape of a successful action response (fixture: the section names and their order are asserted by `tests/fixtures.ts:250-266` and `parseResponse` in `response.ts:386-436`; the values below are reconstructed from the `browser_click` test at `tests/click.spec.ts:39-48`):

````
### Ran Playwright code
```js
await page.getByRole('button', { name: 'Submit' }).click();
```
### Page
- Page URL: http://localhost:3000/
- Page Title: Title
### Snapshot
```yaml
- generic [active] [ref=e1]:
  - button "Submit" [active] [ref=e2]
```
````

Verbatim, a list-shaped response, the network request list (reconstructed from `renderRequestLine` and the truncation note at `network.ts:61-67`):

```
### Result
1. [GET] https://example.com/ => [200] OK
2. [GET] https://example.com/api/users?page=1 => [200] OK
3. [POST] https://example.com/api/login => [401] Unauthorized
4. [GET] https://example.com/api/orders/1187 => [FAILED] net::ERR_CONNECTION_REFUSED

Note: 12 static requests not shown, run with "static" option to see them.
```

332 bytes / 100 tokens for four requests plus the note, so about 20 tokens per row for a URL, method, and status.
The equivalent JSON with the same four facts per row would be roughly twice that; the saving comes from one line per record with no keys, which is the same lever as GitHub's CSV mode but with positional prose instead of columns.
Note the last line: the tool tells the caller how many records it suppressed and which operand reveals them, which is a truncation disclosure rather than silent capping.

**Pagination convention**: none, anywhere in the sample.
Nothing takes a cursor, page, offset, or limit.
Volume is controlled by four other means instead: default filtering (`static: false` hides successful static resources), a regex `filter` operand, the `depth` operand on snapshots, and the `filename` offload.
Counts are reported where relevant (the hidden-static count, the console error and warning counts), but there is no total-count field on the list itself and no has-more flag.
There is also a server-side output budget that deletes old artefact files once `outputMaxSize` is exceeded (source, `response.ts:223-252`), which is disk hygiene rather than pagination.

**Error style** (source: `backend/response.ts:138`, `network.ts:93`, `find.ts:39-43`, `verify.ts`, `tool.ts:77-79`).
Errors are a `### Error` section in the same Markdown document as everything else, plus `isError: true`; there is no code, no field name in a structured slot, and no machine-readable body.
The content, though, is consistently actionable prose that names the offending value and the next call.
Verbatim (source):

```
Request #7 not found. Use browser_network_requests to see available indexes.
Provide either "text" or "regex" to search for.
Provide only one of "text" or "regex", not both.
Element with role "button" and accessible name "Submit" not found
Expected value "42", but got "41"
Error: Tool "browser_click" does not handle the modal state.
```

The first of those is the sample's clearest "here is the tool that fixes this" error.
The modal-state error is paired with a `Modal state` section that names the resolving tool (source, `tab.ts:538-545`): `- [Dialog "Confirm delete?"]: can be handled by browser_handle_dialog`.
The `Expected ... but got ...` family from `verify.ts` names both the wanted and the actual state.
Exit-code conventions do not apply; failures stay inside a successful JSON-RPC response with the error flag set.

**Guideline presence.**
Pre-computed aggregates: yes, and unusually for this sample they are attached to every response rather than to a dedicated tool - the console error and warning counts in the `Page` section, and the hidden-static count on the network list.
Summaries: yes, the `Page` section is exactly a "what changed and what is wrong" summary, and it is emitted automatically on state change, not on request.
Hints: yes, in three flavours - next-tool hints in error text, next-call hints appended to successful drill-down output (`partHint` prints "Call browser_network_request with part=\"response-body\" to read the response body." after the request details, source `network.ts:176-181`), and a resume instruction in the `Paused` section ("Use any tools to explore and interact, resume by calling resume/step-over/pause-at").
Cost-aware routing hints are embedded in descriptions (`browser_find` versus `browser_snapshot`, `browser_snapshot` versus `browser_take_screenshot`).
Composite operations: yes - `browser_fill_form` fills many fields in one call, `browser_drag` and `browser_drop` encapsulate multi-event gestures, and the `verify.ts` tools encapsulate assert-and-report.
Every mutating response also carries the `Ran Playwright code` section, which is a provenance echo of what the tool did in terms the caller could re-run.

### 1.4 Netdata MCP server (`src/web/mcp`)

- URL of the briefed document: https://github.com/netdata/netdata/blob/master/src/web/mcp/README.md
- Surveyed at commit `0f95db3a21be3505d63f179c84438538f61f27d7`, 2026-07-29, `master` (sparse checkout of `src/web/mcp` plus `src/web/api/netdata-swagger.yaml`).
- **Coverage note**: the briefed README answers almost none of the checklist. It is an operator-facing installation and prompt-engineering guide: 391 lines covering bridges, client configuration, API keys, example questions to ask, and troubleshooting, with no tool list, no schemas, no response examples, and no error examples. So the findings below come from the C implementation sitting beside it in the same directory (`mcp-tools.c`, `mcp-params.c`, `mcp-tools-query-metrics.c`, `mcp-tools-list-metadata.c`, `mcp-jsonrpc.c`, `mcp.c`), and from the repository's own OpenAPI document for the underlying HTTP API that the tools pass through. Where a checklist line cannot be answered from those, I say so rather than guess.
- The README does describe the server as a "dev preview" and states the integration is read-only.

**Surface size and disclosure** (source, `mcp-tools.c:126-267`).
13 tools in a static array, all advertised together on `tools/list`; a 14th (`list_configured_alerts`) is commented out in place.
The tools are: `list_metrics`, `get_metrics_details`, `list_nodes`, `list_functions`, `get_nodes_details`, `execute_function`, `query_metrics`, `find_correlated_metrics`, `find_anomalous_metrics`, `find_unstable_metrics`, `list_raised_alerts`, `list_all_alerts`, `list_alert_transitions`.
There is no toolset gating, no tool search, and no read-only flag, because the whole surface is read-only.
Disclosure is instead designed into the tool set itself as a discover-then-drill ladder, and the descriptions say so: `list_metrics` "Lists available metrics (contexts) ... Supports full-text search", `get_metrics_details` "Gets comprehensive metadata for specific metrics", `list_nodes` ends "Use this to discover available nodes before querying metrics or executing functions", `list_functions` ends "Use this to discover what functions are available before executing them".
So five of the thirteen tools exist to let the model find identifiers cheaply before spending context on data.
MCP `prompts` and `resources` handlers exist (`mcp-prompts.c`, `mcp-resources.c`), so there is a second documentation channel, but no prompt or resource content is registered in the tool files surveyed.

**Description length** (source, `mcp-tools.c`, n=14 including the commented-out definition).

| statistic | chars | tokens |
|---|---|---|
| median | 214 | 36 |
| min | 72 (`list_raised_alerts`) | 13 |
| max | 314 (`find_correlated_metrics`) | 60 |
| total | 3,109 | 518 |

This is the middle of the MCP sample: two to four sentences per tool, always naming what the response contains ("Returns node IDs, hostnames, connection status, and parent-child relationships"), often naming when to call it, and in three cases carrying an explicit cost warning: "IMPORTANT: For large infrastructures, use filters (metrics, nodes, instances, dimensions, or labels) to narrow the scope and avoid timeouts."
Operand descriptions are long and pedagogical, for example `time_group` on `query_metrics` runs to 337 characters explaining what `extremes` and `latest` are for.
Each tool also carries a `title` annotation and `readOnlyHint` / `openWorldHint`.
No description documents error codes.

**Input schema richness** (source, `mcp-tools-query-metrics.c:42-270`, `mcp-params.c`).
Schemas are hand-built JSON, and they are the richest in the sample on the metadata axis: every operand gets `type`, `title`, `description`, and where applicable `default`, `minimum`, `maximum`, and `enum` (`query_metrics` declares enums for `time_group`, `aggregation`, and the `group_by` array's `items`).
Arrays declare their `items` type and enum.
Nested objects are used for label filters, declared as "an object where each key maps to an array of string values" in the validation message rather than as JSON Schema properties, so that one operand is effectively opaque to the schema and documented in prose.
`required` arrays are declared.
`additionalProperties` is not set anywhere in the surveyed schema builders.
The distinctive operand is `cardinality_limit`, added by a shared helper with the description "When multiple nodes, instances, dimensions, labels are queried, limit their numbers to prevent response size explosion" (source, `mcp-params.c:308-330`), defaulting per tool (200 for some), minimum 1, maximum 500.
That is a declared, defaulted, capped response-size control on a list tool, and it is the closest thing to pagination anywhere in this server.

**Response style** (source, `mcp-tools-list-metadata.c:495-534`, `mcp-tools-query-metrics.c:619-690`, `mcp.c:194`).
Pass-through, minified, epoch timestamps.
The list tools call `rrdcontext_to_json_v2` and put the resulting JSON document into `content[0].text` verbatim: "Return the raw query engine response as-is" is the source's own comment on the equivalent path in `query_metrics`.
So the model receives Netdata's dashboard API payload, envelope and all.
JSON buffers are initialised with `BUFFER_JSON_OPTIONS_MINIFY`, so nothing is pretty-printed.
The envelope, per the repository's OpenAPI document (docs, `src/web/api/netdata-swagger.yaml:10600-10613`, schema `contexts2`), is `{api, agents, versions, contexts}`: an API version integer, an array of agent records with abbreviated keys (`mg` machine GUID, `nd` cloud node ID, `nm` hostname, `ai` index, `now` epoch), five auto-increment change hashes under `versions`, and only then the payload, which is an object keyed by context name rather than an array.
Per-context fields are `family`, `priority`, `first_entry`, `last_entry`, `live`, with the entries as integer epochs (docs, schema `context2Basic`).

Verbatim, the `list_metrics` payload (reconstructed: the repo commits no example response, so this is the `contexts2` envelope and `context2Basic` item shape from the OpenAPI document, minified as `BUFFER_JSON_OPTIONS_MINIFY` requires, with plausible values):

```json
{"api":2,"agents":[{"mg":"7c9d3f2a-5b1e-4d8c-9a6f-2e4b8c1d3a57","nd":"1f2e3d4c-5b6a-4798-8c9d-0e1f2a3b4c5d","nm":"parent-01","ai":0,"now":1785000000}],"versions":{"nodes_hard_hash":12,"contexts_hard_hash":841,"contexts_soft_hash":90233,"alerts_hard_hash":57,"alerts_soft_hash":1204},"contexts":{"system.cpu":{"family":"cpu","priority":100,"first_entry":1784900000,"last_entry":1785000000,"live":true},"system.load":{"family":"load","priority":100,"first_entry":1784900000,"last_entry":1785000000,"live":true},"disk.io":{"family":"disk","priority":2000,"first_entry":1784900000,"last_entry":1785000000,"live":true},"net.net":{"family":"net","priority":7000,"first_entry":1784900000,"last_entry":1785000000,"live":true}}}
```

719 bytes / 262 tokens for four contexts; the same document pretty-printed would be 1,029 bytes / 390 tokens.
Of those 262 tokens, roughly 120 are the `api`, `agents`, and `versions` preamble, which carries no answer to any plausible question and does not shrink as the list grows.
That is the sample's clearest example of a real envelope tax: on a four-item list, about 45 percent of the response is provenance and cache-invalidation metadata.
It also illustrates a compaction idiom worth noting: the abbreviated agent keys (`mg`, `nd`, `nm`, `ai`) are shorter than their meanings, so this server compacts key names while keeping the envelope.

**Pagination convention**: none.
No cursor, page, offset, or limit operand exists on any tool.
`cardinality_limit` caps breadth (how many nodes, instances, dimensions, and labels are described) rather than paging depth, `points` caps the number of time-series data points returned (default 60), and `timeout` caps query cost (default 60 seconds).
No has-more flag and no total count on the list envelope; the README does claim, without an example, that "Netdata responses return cardinality information (much like the NIDL charts on your Netdata dashboard)" (docs, README "Best Practices").
Whether a truncated response tells the model it was truncated is not answerable from the files surveyed.

**Error style** (source, `mcp-jsonrpc.c:54-82`, `mcp.c:250-270`, `mcp-params.c`).
Errors are JSON-RPC errors, `{"code": <int>, "message": "<prose>"}`, with codes mapped from an internal enum onto the standard range (`-32602` invalid params, `-32601` not found or not implemented, `-32600` bad request, `-32603` internal, `-32000` generic).
There is a second, non-standard shape used on the streaming path: `{"status":"error","message":"..."}` (source, `mcp.c:265-269`).
No structured detail object, no candidate list, no error identifier of the server's own.
The messages, however, are the most actionable prose in the MCP sample and follow a consistent recipe: state the rule, name the offending value, give an example, and where possible name the tool that yields valid values.
Verbatim (source, `mcp-params.c` and `mcp-tools-query-metrics.c`; these are `buffer_sprintf` templates, and the `%s`/`%ld`/`%zu` placeholders below are filled with real operand names and values from the same files):

```
Missing required parameter 'nodes'
The 'nodes' parameter cannot be an empty array
must contain exact values, not patterns. Wildcards are not supported. Use the 'list_nodes' tool to discover exact values.
label values must be exact values, not patterns. Wildcards are not supported. Use the list_metrics tool to discover available label values.
Invalid time range: both 'after' and 'before' cannot be zero. Use negative values for relative times (e.g., after=-3600, before=0 for the last hour) or specific timestamps for absolute times.
Invalid time range: 'after' (1784900000) must be earlier than 'before' (1784800000) when both are absolute timestamps.
cardinality_limit must be between 1 and 500
Failed to execute query: metric/context not found (http error code: 404). The context 'system.cpuu' might not exist, or no data is available for the specified time range.
```

Those name the field, the constraint, the actual values, a worked example, and the discovery tool.
Note also `mcp_params_validate_time_window`, which silently auto-corrects an out-of-order window before validation rather than failing (source, `mcp-params.c:560-565`), so some malformed input is repaired instead of reported.

**Guideline presence.**
Pre-computed aggregates: yes, and they are the point of several tools rather than a field on a record.
`find_correlated_metrics`, `find_anomalous_metrics`, and `find_unstable_metrics` return ranked, scored derivations (anomaly rate 0 to 1, coefficient of variation) instead of raw series, and `query_metrics` is described as returning "data points with statistics and contribution analysis".
Summaries: `query_metrics` responses contain a `summary` section (referenced by the warning text below), and the description of `list_metrics` promises "time-aware filtering" so the caller can see retention without fetching data.
Hints: yes, and this server goes further than any other in the sample - it appends conditional advisory content blocks to *successful* responses when it detects that the caller's own arguments will produce a misleading answer.
Verbatim (source, `mcp-tools-query-metrics.c:640-660`), emitted when `average` aggregation is used across more than one dimension without grouping by dimension, 790 bytes / 159 tokens:

```
⚠️ WARNING: Potentially Misleading Aggregation

You are using 'average' aggregation without including 'dimension' in group_by. This means different metric types are being averaged together, which rarely produces meaningful results.

For example:
- For CPU metrics: averaging user, system, idle, wait states together
- For network metrics: averaging in/out traffic together
- For disk I/O: averaging reads and writes together

Check the 'aggregated' field in view.dimensions to see how many time-series were combined. Values greater than 1 indicate multiple different metrics were averaged together.

Consider using:
- 'sum' aggregation for additive metrics
- Include 'dimension' in group_by (e.g., 'instance,dimension')
- Review the summary section to understand what's being aggregated
```

A second block, 914 bytes / 168 tokens, fires whenever instance filtering or grouping is used, explaining stable versus dynamic instance naming and recommending label grouping instead.
Both are unconditional prose attached to a correct result, costing 159 to 327 tokens per affected call, and both are interpretation guidance rather than next-step routing.
Composite or workflow operations: yes.
`execute_function` is a single tool that dispatches to named live-data functions ('processes', 'network-connections', 'mount-points', 'systemd-services') and returns tabular data with filtering and sorting, which is method-dispatch consolidation of the same kind GitHub uses.
The three weights tools each encapsulate a multi-step analysis (baseline window versus problem window comparison) that would otherwise be several queries plus arithmetic in the model's head.

### 1.5 MarkItDown MCP (`markitdown-mcp`)

- URL: https://github.com/microsoft/markitdown/tree/main/packages/markitdown-mcp
- Surveyed at commit `fd239d5d2be43d9b68329730206b9312c7d5a388`, 2026-07-29, tag `v0.1.7`; the MCP package's own `__about__.py` reports version `0.0.1a5` while the core `markitdown` package is `0.1.7`.
- Files read: `packages/markitdown-mcp/src/markitdown_mcp/__main__.py` (the entire server, 137 lines), `packages/markitdown-mcp/README.md`, `packages/markitdown/src/markitdown/_exceptions.py`, `packages/markitdown/src/markitdown/_markitdown.py`, `packages/markitdown/tests/_test_vectors.py`, `packages/markitdown/tests/test_files/`.

This is the sample's floor case, and it is useful precisely because it is what a thin, one-purpose MCP server looks like when nobody has tuned it for agents.

**Surface size and disclosure** (source, `__main__.py:20-25`).
One tool, `convert_to_markdown`, registered with the `FastMCP` decorator.
No toolsets, no search, no resources, no prompts, no server instructions.
`packages/markitdown-mcp/tests/` contains only an empty `__init__.py`, so there are no fixtures at the MCP layer at all.

**Description length** (source).
The description is the Python docstring, one line, 88 chars / 22 tokens:

```
Convert a resource described by an http:, https:, file: or data: URI to markdown
```

There is no operand description: `uri` is a bare `str` annotation with no `Field` or docstring metadata, so the model gets the operand name and type and nothing else.
Total tool-surface text is 88 bytes.
Against context7's 4,645 bytes for two tools, this is the same order of magnitude smaller per tool as the difference between the extremes of the whole sample.

**Input schema richness** (source, `__main__.py:21`).
One operand, `uri: str`, required by virtue of having no default.
No enum despite the description naming exactly four acceptable schemes (`http:`, `https:`, `file:`, `data:`), which is the one place in this survey where a declarable constraint is documented in prose instead.
No nested structures, no arrays.
`additionalProperties` is whatever FastMCP's pydantic-to-JSON-Schema conversion emits.

**Response style** (source, `__main__.py:23`).
`return MarkItDown(...).convert_uri(uri).markdown`, so the tool result is one bare Markdown string with no envelope, no metadata, no status, no source URI echo, and no truncation.
Nothing is pretty-printed because nothing is JSON.
There is no size cap: whatever the document converts to is what enters the model's context.
`expected_outputs/test.md` in the core package's fixtures is 5,200 bytes / 1,044 tokens for one small test document (fixture), which is a fair indication of the per-call cost.

Verbatim, a list-shaped output, the conversion of a small CSV (fixture, `packages/markitdown/tests/_test_vectors.py:141-153`, which asserts these exact lines for `test_mskanji.csv`):

```
| 名前 | 年齢 | 住所 |
| --- | --- | --- |
| 佐藤太郎 | 30 | 東京 |
| 三木英子 | 25 | 大阪 |
| 髙橋淳 | 35 | 名古屋 |
```

The source file (fixture, `tests/test_files/test_mskanji.csv`, cp932) is 94 bytes / 56 tokens as decoded text; the Markdown table the tool returns is 141 bytes / 75 tokens.
So this converter makes a tabular payload 1.34x more expensive rather than cheaper.
On ASCII data the same relation holds and is worth recording as a calibration point for row-shaped renderings, five order records with five columns each:

| rendering | bytes | tokens |
|---|---|---|
| CSV | 257 | 110 |
| Markdown table | 361 | 142 |
| JSON array of objects (minified) | 533 | 164 |

Markdown tables sit between CSV and JSON, closer to CSV; the pipes and padding cost about 30 percent over CSV, and JSON's repeated keys cost about 50 percent over CSV.

**Pagination convention**: none, and no size control of any kind.

**Error style** (source, `__main__.py:23`, `packages/markitdown/src/markitdown/_exceptions.py`).
The tool has no error handling: exceptions propagate out of the handler, so whatever the MCP Python SDK's `FastMCP` does with an uncaught exception is what the caller sees.
The underlying messages are the core library's exception strings.
Verbatim (source, `_markitdown.py:652-654` and `_exceptions.py:1-8`, `:64-75`):

```
Could not convert stream to Markdown. No converter attempted a conversion, suggesting that the filetype is simply not supported.
```

```
File conversion failed after 2 attempts:
 - PdfConverter threw MissingDependencyException with message: PdfConverter recognized the input as a potential .pdf file, but the dependencies needed to read .pdf files have not been installed. To resolve this error, include the optional dependency [pdf] or [all] when installing MarkItDown. For example:

* pip install 'markitdown[pdf]'
* pip install 'markitdown[all]'
* pip install 'markitdown[pdf, ...]'
* etc.
```

The second of those is the sample's most operator-actionable error text, but note who it is actionable for: it tells a human how to fix their installation, and there is nothing an agent holding only a `uri` operand can do with it.
The first names no field, no valid set, and no next step.
There is no code, no structured body, and no field identification anywhere.

**Guideline presence.**
Pre-computed summaries or aggregates: none.
Hints or suggested next steps: none in tool output; the only guidance-shaped content is the security warning printed to stderr at startup (source, `__main__.py:113-122`), which the model never sees.
Composite or workflow operations: the single tool is itself an encapsulation - it hides format sniffing, converter selection, and fallback across dozens of converters behind one call - but it exposes no workflow beyond that, and no operand lets the caller influence it.

### 1.6 gh-axi

- URL: https://github.com/kunchenguid/gh-axi
- Surveyed at commit `32d2ea219676406b7ba01df2cbefee68c0a295bf`, 2026-07-29, nearest tag `gh-axi-v0.1.28`.
- Files read: `README.md`, `VISION.md`, `AGENTS.md`, `skills/gh-axi/SKILL.md`, `src/toon.ts`, `src/format.ts`, `src/errors.ts`, `src/suggestions.ts`, `src/fields.ts`, `src/body.ts`, `src/totals.ts`, `src/cli.ts`, `src/commands/issue.ts`, `src/commands/home.ts`, `test/toon.test.ts`, `test/errors.test.ts`, `test/commands/issue.test.ts`.
- This tool and the next four are explicitly built to the AXI (Agent eXperience Interface) convention, so they are the sample's deliberate "on pole" and should be read as such rather than as neutral practice. `README.md:12-14` states the design intent: "Wraps the official `gh` cli with token-efficient TOON output, contextual next-step suggestions, and structured error handling."

**Output format** (source, `src/toon.ts`, `src/format.ts`).
There is exactly one output format and it is machine-first: TOON (Token-Oriented Object Notation), via the `@toon-format/toon` package.
There is no `--format json`, no `--json`, no human-versus-machine split, and no colour or table rendering.
Lists are a header line declaring count and columns, then one comma-separated row per record at two-space indent; details are `key: value` lines; help is a counted block.
Every list response is three blocks in a fixed order: a `count:` line, the TOON list, then a `help[n]:` block of next commands (source, `src/commands/issue.ts:278-293`).

Verbatim, `gh-axi issue list` (reconstructed: the two records are the committed fixture at `test/commands/issue.test.ts:96-110`, rendered through `renderList` with the `listSchema` at `src/commands/issue.ts:106-112` and the `help` entry at `src/suggestions.ts:79-84`; the relative-time column depends on the clock, so that field is illustrative):

```
count: 2
issues[2]{number,title,state,author,created}:
  1,Bug report,open,alice,18mo ago
  2,Feature request,open,bob,18mo ago
help[2]:
  Run `gh-axi issue view <number>` to view details
  Run `gh-axi issue create --title "..." --body-file <path>` to create
```

258 bytes / 89 tokens.
Measured against the same facts in the format the wrapped tool actually emits:

| rendering, same 5 fields per record | 2 records | 30 records (the default `--limit`) |
|---|---|---|
| gh-axi TOON, data blocks only | 48 tok | 591 tok |
| gh-axi TOON including the `help` block | 89 tok | 633 tok |
| `gh ... --json` minified | 73 tok | 1,179 tok |
| `gh ... --json` pretty-printed | 182 tok | 1,898 tok |

So the compaction dose is 2.0x against minified JSON and 3.2x against pretty-printed JSON at 30 rows, and the fixed cost of the guidance blocks (41 tokens for a two-line `help`) means the treatment is roughly a wash on a two-row list and only pays from about five rows up.
That is a useful calibration: the same rendering change measures as anything from 0.9x to 3.2x depending purely on how many rows the task returns.
Field projection is applied before encoding: `listSchema` keeps 5 of the ~30 fields `gh issue list --json` can return, `pluck("author","login")` flattens a nested object to a scalar, `lower("state")` normalises case, `joinArray` collapses a label array to `bug,help wanted` in one cell with the literal `none` when empty, and `relativeTime` replaces an ISO timestamp with `18mo ago`.
Field selection is opt-in and validated: `--fields a,b,c` adds columns from a per-command allowlist, and an unknown name fails with the available set enumerated (source, `src/fields.ts:37-44`).
Long text is capped rather than passed through: `truncateBody` defaults to 500 characters, and before truncating it runs `cleanBody`, which rewrites GitHub URLs to `PR#123` / `Issue#456`, replaces image embeds with `[image: alt]`, strips links whose URL exceeds 80 characters, and collapses quoted reply blocks to `[quoted text removed]` (source, `src/body.ts:193-262`).

**Disclosure** (source, `src/cli.ts:34-49`, `src/commands/issue.ts:65-92`).
Help is layered in three tiers and every tier is itself TOON-shaped rather than prose.
Top level (`gh-axi --help`) is 572 bytes / 186 tokens: a usage line, `commands[15]:` on one line, `flags[4]:` on one line, then eight examples.
Per command (`gh-axi issue --help`) is 1,677 bytes / 519 tokens: `subcommands[14]:` on one line, then a `flags{list}:` / `flags{view}:` / `flags{create}:` block per subcommand, then eight examples.
There is no third man-style tier; the fourth channel is the shipped Agent Skill, `skills/gh-axi/SKILL.md` at 6,844 bytes / 1,785 tokens, which is what the agent loads into context up front and which covers when to use the tool, the workflow, tips, and gotchas.
Operand discovery is therefore: skill in context, `--help` per command on demand, and errors that name the correct flag.
Note the ratio - the always-loaded skill is 3.4x the size of the top-level help and about 1.4x the per-command help, so the "cheap CLI" arm is not free either; it front-loads roughly 1,800 tokens.

**Error style** (source, `src/errors.ts`, `src/toon.ts:129-136`; fixtures, `test/errors.test.ts`).
Errors are TOON blocks with three parts: a message, a machine code from a closed set of 9 (`REPO_NOT_FOUND`, `NOT_FOUND`, `AUTH_REQUIRED`, `FORBIDDEN`, `VALIDATION_ERROR`, `RATE_LIMITED`, `GH_NOT_INSTALLED`, `UNKNOWN`, plus the SDK default), and an optional `help[n]:` block of next commands.
The mapping layer is the interesting part: `mapGhError` matches 15 regexes against the wrapped tool's stderr and rewrites each into a short message plus tailored suggestions, so the agent never sees `gh`'s raw text for a known failure.
Exit codes are two-valued: 2 for `VALIDATION_ERROR`, 1 for everything else, 0 on success (fixture, `test/errors.test.ts:212-256`).

Verbatim (reconstructed from `src/errors.ts:64-71` and `renderError`, which `test/toon.test.ts:137-145` asserts the shape of):

```
error: GitHub token is missing required scope(s): read:project
code: FORBIDDEN
help[2]:
  Run `gh auth refresh -s read:project` to grant the required scope
  Then verify with `gh auth status`
```

191 bytes / 51 tokens.
Other messages and suggestions from the same table, assembled into the same block shape (source, `src/errors.ts:22-118`, `src/fields.ts:37-44`; the field list in the last one is the real `ISSUE_LIST_EXTRA_FIELDS` allowlist at `src/commands/issue.ts:199-212`):

```
error: Repository "acme/widgets" not found
code: REPO_NOT_FOUND
help[1]:
  Run `gh-axi repo list` to see your repositories
```

```
error: GitHub secondary rate limit hit - wait ~60s and retry
code: RATE_LIMITED
help[2]:
  Wait 60s before retrying
  Use `gh api` (REST) for read-only ops, which has a separate budget
```

```
error: Release "v9.9.9" not found
code: NOT_FOUND
help[1]:
  Run `gh-axi release list` to see available releases
```

```
error: Issue is already a sub-issue of #16
code: VALIDATION_ERROR
```

```
error: Unknown field(s): asignee. Available: body, closedAt, labels, milestone, updatedAt, url
code: VALIDATION_ERROR
```

Every one of those names the offending value; most name the exact command to run next; the `Unknown field(s)` case enumerates the valid set.
This is the most consistently actionable error surface in the whole survey, MCP servers included, and unlike the MCP samples it carries both a stable code and prose.

**Composability** (source, `src/stdin.ts`, `src/commands/secret.ts`, `README.md:126-147`).
Stdout is the payload and nothing else; there is no banner, no progress output, no colour.
Output is line-oriented, so `grep`, `head`, and `awk` work on it directly, and the skill tells the agent to do exactly that: "Output is TOON-encoded and token-efficient; pipe through grep/head only when a list is very long."
Stdin is read for values that must not appear in argv: `secret set` accepts the value only from a pipe, on the stated ground that "secret flags would be visible in the `gh-axi` process argv".
Built-in filtering substitutes for external filters on the request side rather than the response side: `--state`, repeatable `--label`, `--assignee`, `--author`, `--milestone`, `--sort`, `--limit`, and `--fields` are all pushed down into the wrapped call, and `api` additionally forwards `--jq` and `--template`.
There is one documented interaction with compaction worth recording: a response the caller shaped with `--jq` or `--template` "keeps every key and value verbatim - only over-long strings are still truncated so one field cannot flood an agent's context" (docs, `README.md:147`).

**Aggregation** (source, `src/commands/home.ts`, `src/toon.ts:86-95`, `src/totals.ts`).
Four kinds, all pre-computed server-side:
the bare `gh-axi` dashboard runs the open-issue and open-PR queries in parallel and returns both lists plus suggestions in one call;
`checksSummary` reduces a PR's whole status-check rollup to one cell, `12/14 pass`, and the documented bucketing counts cancelled, stale, timed-out, action-required, and startup-failure as failures "so a red PR is never reported as merely unfinished" (docs, `README.md:130-131`);
`pr checks` and `pr view` expose the same rollup as `pass`/`fail`/`skip`/`pending` buckets;
and `run view --job <id> --log-failed` returns only failing log lines, tail-capped at 20,000 characters.
The count line is itself an aggregate, and its handling of unknowable totals is unusually careful: `formatCountLine` emits `count: N`, `count: N of T total`, `count: N (showing first N)`, or `count: N+ (GitHub search API limit reached)`, and it deliberately drops a total that is smaller than the page on screen because "the search index lags behind freshly created issues and can undercount" (source, `src/format.ts:24-51`).

**Hints** (source, `src/suggestions.ts`).
Present on success and on failure, from one central table keyed on domain, action, state, and emptiness, with the repo and hostname flags substituted into the suggested command so the agent can paste it back.
Empty results get different hints from non-empty ones (`issue list` with no matches suggests `issue create` and `issue list --state closed`).
Truncation gets its own hint: when a workflow log is cut, gh-axi writes the whole log to a temp file, returns the path as `full_log`, and prints a `help:` line telling the agent to grep that file (docs, `README.md:126-127`).
The skill instructs the agent to treat these as authoritative: "Every response ends with contextual next-step hints under `help:` - follow them."

**Vendor benchmark claim, recorded for context, not as evidence** (docs, `README.md:17-33`).
The README reports its own 17-task, 5-repeat comparison scored by an LLM judge on `claude-sonnet-4-6`: gh-axi 46,462 average input tokens at 100 percent success, raw `gh` 47,076 at 86 percent, GitHub MCP with eager schemas 175,757 at 87 percent.
Two things are worth carrying forward: the claimed gap between an AXI CLI and raw `gh` on *tokens* is under 2 percent, with the whole claimed benefit in success rate, and the claimed 3.8x gap is against MCP schema injection rather than against a response rendering.

### 1.7 chrome-devtools-axi

- URL: https://github.com/kunchenguid/chrome-devtools-axi
- Surveyed at commit `aa162e87f1894593470fd833c36942bdb04b78a3`, 2026-07-25, nearest tag `chrome-devtools-axi-v0.1.27`.
- Files read: `README.md`, `skills/chrome-devtools-axi/SKILL.md`, `src/cli.ts`, `src/client.ts`, `src/generation.ts`, `src/snapshot.ts`, `src/suggestions.ts`, `src/run.ts`, `test/devtools.test.ts`, `test/suggestions.test.ts`.
- This one is the closest thing in the survey to a controlled comparison of the two transports, because it wraps an MCP server (`chrome-devtools-mcp`) in an AXI CLI, so the same underlying capability exists in both shapes.

**Output format** (source, `src/cli.ts:645-660`; docs, `README.md:57-78`).
One format, no `--format json` for payloads (the `--format` flag that exists selects a screenshot image type).
Output is a sequence of labelled blocks: a TOON inline object for metadata, then a raw text block for the accessibility tree, then a `help[n]:` block.
The `--full` flag disables truncation; the default truncation point for an MCP result block is 2,000 characters, and truncation is announced in-band as `... (truncated, N chars total)` (source, `src/cli.ts:651-655`).

Verbatim (docs, `README.md:60-68`, the vendor's own "What Agent Sees" transcript):

```
page: {title: "Example Domain", url: "https://example.com", refs: 1}
snapshot:
RootWebArea "Example Domain"
  heading "Example Domain"
  paragraph "This domain is for use in illustrative examples..."
  uid=g1:1 link "More information..."
help[1]:
  Run `chrome-devtools-axi click @g1:1` to click the "More information..." link
```

326 bytes / 89 tokens for a whole navigate-plus-snapshot-plus-suggest round trip.
Note the `refs: 1` field: a count of interactive elements, computed rather than passed through.
The vendor's stated compaction dose for this rendering is "TOON-encoded output cuts token usage ~40% vs raw JSON" (docs, `README.md:16`), that is 1.67x, which is materially lower than the 2.0x to 3.2x I measured for gh-axi's list rendering, and the difference is explicable: only the metadata line here is TOON, and the snapshot body is plain indented text in both shapes.
`README.md:37` reports 57 percent fewer input tokens against raw `chrome-devtools-mcp` over 14 tasks, but that comparison bundles schema injection, response rendering, and turn count together.

**Disclosure** (source, `src/cli.ts`).
Two tiers plus a skill.
Top-level help is 4,270 bytes / 952 tokens and lists `commands[35]:` grouped across a few lines plus `flags[2]:`.
Per-command help exists for 35 commands, median 343 chars / 89 tokens, range 112 to 1,892 chars, 3,768 tokens for the whole set; so the full help corpus is about four times the top-level help, and an agent that reads only what it needs pays a tenth of it.
The shipped skill is 3,955 bytes / 1,005 tokens.
Enum discovery is handled in help rather than in error messages: `console --help` enumerates all 21 valid `--type` values inline and states the default behaviour ("\"all\" or omitted returns every message.").

Verbatim, the layered help for one command (source, `src/cli.ts:460-475`), 692 bytes / 175 tokens:

```
usage: chrome-devtools-axi console [--type <type>] [--limit <n>] [--page <n>]
List console messages for the current page.

flags:
  --type <type>  Filter by message type. Valid values:
                   log, debug, info, error, warn, dir, dirxml, table, trace,
                   clear, startGroup, startGroupCollapsed, endGroup, assert,
                   profile, profileEnd, count, timeEnd, verbose, issue, all
                 ("all" or omitted returns every message.)
  --limit <n>    Maximum messages to return
  --page <n>     Page number (0-based)

examples:
  chrome-devtools-axi console
  chrome-devtools-axi console --type error --limit 50
  chrome-devtools-axi console --type all
```

**Error style** (source, `src/client.ts:36-54`, `src/cli.ts:1026-1060`).
Same three-part TOON block as gh-axi (message, `code:`, `help[n]:`), over a closed set of 7 codes: `BRIDGE_NOT_READY`, `REF_NOT_FOUND`, `STALE_REF`, `TIMEOUT`, `BROWSER_ERROR`, `VALIDATION_ERROR`, `UNKNOWN`.
The design choice worth recording is that this tool manufactures an error where the wrapped MCP server would have silently succeeded.
Element refs carry a generation tag that bumps on every snapshot, and acting on an older tag raises `STALE_REF` rather than letting the action no-op, "a loud STALE_REF error rather than letting a silent no-op fall through to upstream MCP" (source comment, `src/cli.ts:1026-1031`).

Verbatim (reconstructed from `throwStaleRef` at `src/cli.ts:1048-1060`, with the generation numbers filled in), 206 bytes / 60 tokens:

```
error: Stale ref @g2:12: from snapshot generation 2, current is 3. Re-snapshot to get fresh refs.
code: STALE_REF
help[1]:
  Run `chrome-devtools-axi snapshot` to capture current refs, then retry the action
```

That names the offending value, both states that made it invalid, and the command that repairs it.
Other verbatim error content (source, `src/cli.ts:1581-1591`, `src/client.ts:336`):

```
error: Missing console message id
code: VALIDATION_ERROR
help[1]:
  Run `chrome-devtools-axi console-get <id>` - get id from `chrome-devtools-axi console`
```

```
error: Invalid console message id: abc
code: VALIDATION_ERROR
help[1]:
  Run `chrome-devtools-axi console` to list available message ids
```

The port-collision message is the sample's longest single error string, 271 characters enumerating four distinct possible causes.
Exit codes come from the shared `axi-sdk-js` mapping, the same 2-for-validation / 1-for-everything-else convention as gh-axi.

**Composability** (source, `src/run.ts`, `src/cli.ts`; docs, `README.md:140-160`, `:192-201`).
Stdin is a first-class input: `run` executes a multi-step script read from stdin, so a whole browsing sequence can be piped in as one process invocation instead of N.
Stdout carries only the labelled blocks.
Field selection does not apply (the payload is a tree, not records), but three other levers do: `--limit` and `--page` for the two list commands, `--type` filters with declared enums, and file offload for anything large - `network-get --response-file <path>` and `--request-file <path>`, plus `screenshot`, `heap`, `lighthouse --output-dir`, and `perf-start/stop --file`.
The README states the offload rule as guidance: "For large request or response bodies, prefer `network-get <id> --response-file <path>` or `--request-file <path>` so the body goes to disk instead of flooding agent context."

**Aggregation** (docs, `README.md:14-18`, `:117-138`; source, `src/cli.ts`).
The headline aggregation is per-command bundling: `open <url>` navigates, waits, captures the accessibility snapshot, counts interactive refs, and emits suggestions in one invocation, where the wrapped MCP server would need a navigate call and a snapshot call.
`README.md:15` states this as a design pillar: "**Combined operations** - one command navigates, captures, and suggests next steps".
A persistent bridge process keeps the browser session alive between invocations, which is what makes one-shot CLI calls stateful enough to aggregate.
Running with no command returns a home view that prepends `bin` and `description` metadata and then either the current snapshot or a no-session status block, so the zero-argument call is a state summary.

**Hints** (source, `src/suggestions.ts`).
Present on every response, and unlike gh-axi's domain-keyed table these are derived from the returned content: `getSuggestions` parses the snapshot for refs, classifies them as links, buttons, or inputs, and then proposes the next command with the actual ref and label substituted, for example ``Run `chrome-devtools-axi click @g1:1` to click the "More information..." link``.
It is also stateful about the previous action: after `fill` it looks for a button whose label matches `/submit|search|go|send|login|sign|ok/i` and suggests clicking that specific one, falling back to `press Enter`; after `wait` or `eval`, which do not auto-snapshot, it suggests taking a snapshot.
This is the only tool in the survey whose hints are computed from the payload rather than selected from a table.

### 1.8 lavish-axi

- URL: https://github.com/kunchenguid/lavish-axi
- Surveyed at commit `50b0facb61b5fc36cb1737e33b20d2894a64323b`, 2026-07-24, nearest tag `lavish-axi-v0.1.43`.
- Files read: `README.md`, `src/cli.js`, `src/playbooks.js`, `src/design-reference.js`, `src/session-store.js`, `test/cli-output.test.js`.
- Caveat on comparability: this tool's domain is a human-in-the-loop review session over an HTML artifact, not record retrieval, so the "list-shaped response" and "pagination" lines of the checklist have thin answers. Its value to this survey is what it does with hints, disclosure, and blocking waits.

**Output format** (source, `src/cli.js:76-101`, `:348-384`).
Command handlers return plain JavaScript objects and the shared `axi-sdk-js` `runAxiCli` encodes them; there is one format, TOON, and no JSON alternative.
Absent data is omitted rather than emitted as null, using spread guards, for example `...(layoutWarnings.length > 0 ? { layout_warnings: layoutWarnings } : {})` (source, `:370`).
Nested structure is used where it carries meaning: a `session` sub-object holding `file`, `status`, and conditionally `session_ended` / `ended_by`, alongside top-level `dom_snapshot`, `prompts`, `layout_warnings`, and `next_step`.
Structured findings are declared field-by-field in the docs: proven layout failures return `selector`, `kind`, `axis`, `overflowPx`, `viewportWidth`, `severity`, and `persistent` (docs, `README.md:139`).
The only list-shaped output is the playbook index; reconstructed as TOON from `listPlaybooks` (source, `src/playbooks.js:250-252`), which projects each playbook to just `{id, use_when}`:

```
playbooks[7]{id,use_when}:
  diagram,Map relationships, flows, state, and architecture
  table,Turn dense records into scan-friendly review surfaces
  comparison,Show options, tradeoffs, and current vs target behavior
  plan,Explain a product or technical plan before implementation
  code,Render source code, code files, patches, PR diffs, and before/after code inside Lavish artifacts
  input,Must be used when the agent needs to collect user input on decisions, choices, preferences, triage, scope, or other structured feedback from within the artifact
  slides,Create a deliberate presentation when slides are requested
```

**Disclosure** (source, `src/playbooks.js`; docs, `README.md:187-207`).
This is the survey's cleanest example of documentation-as-drill-down, and the measurement is worth recording.
`lavish-axi playbook` with no argument returns the 7-row index above at roughly 100 tokens; `lavish-axi playbook <id>` returns one playbook's full guidance.
The whole playbook corpus is 16,521 bytes / 3,512 tokens of source, with per-playbook bodies ranging from about 1,370 to 4,100 characters.
So the index is about 3 percent of the corpus, and an agent that opens two matching playbooks pays roughly a quarter to a third of it.
The tool then does something the other surveyed tools do not: it makes reading the drill-down mandatory in prose, in both the index help and the README - "agents must open each matching playbook before writing HTML", and in the source, "MUST open each matching playbook before writing HTML" (source, `src/playbooks.js:4-5`).
Help itself is layered the same way as the other AXI tools (top-level help, per-command help via `getCommandHelp`), plus a generated skill and optional `SessionStart` hooks that inject ambient state.

**Error style** (source, `src/cli.js:349-353`).
Same AXI shape: message, code from the shared set, and a suggestion list.
Verbatim (source, `createPollOutput`):

```
error: No active Lavish Editor session for this file
code: NOT_FOUND
help[1]:
  Run `lavish-axi <file>` first
```

Codes come from `axi-sdk-js`'s `AxiError` and exit codes from its mapping, as in the two tools above.
The distinctive error behaviour is refusal-with-explanation rather than failure: reopening a session the human explicitly ended does not error, it returns a successful response whose `next_step` explains why it did not reopen and what to do instead (source, `src/cli.js:212`).

**Composability** (source, `src/cli.js:301-318`; docs, `README.md:181-183`).
The stream discipline here is the most explicit in the survey and directly relevant to any harness that captures output: "Stdout always stays reserved for the final response".
A long poll writes its banner and its periodic "still waiting" ticks to stderr, and it suppresses the ticks when stderr is not a TTY, "so when stderr is piped (as under agent harnesses) the captured output carries no tick noise".
Sessions are keyed by canonical file path rather than an opaque id, on the stated ground that "agents do not need opaque IDs" (docs, `README.md:132`), which removes a whole class of id-tracking state from the agent.
Large payloads go to files, not to stdout: `export` writes `<name>.export.html`, and the Mermaid whiteboard flow returns local `.excalidraw` and PNG paths rather than content.

**Aggregation** (source, `src/cli.js`; docs, `README.md:117-186`).
Two kinds.
First, one blocking call collapses an arbitrary wait: `poll` long-polls until the human sends feedback, ends the session, or the browser proves a severe layout failure, returning all queued prompts in one batch - an aggregation over time rather than over records, replacing what would otherwise be a poll loop with N calls.
Second, and unusual, the tool aggregates *machine-detected findings* into the same response: an in-browser audit runs while the human reviews, and only failures that pass a documented severity filter come back in `layout_warnings`, while "cosmetic, intentional, transient, tiny, and uncertain observations stay silent" (docs, `README.md:135`).
That is a deliberate suppression rule attached to an aggregate, and its stated purpose is to keep the agent from acting on noise.

**Hints** (source, `src/cli.js:201-212`, `:371-382`, `:478-483`, `:543-555`).
Every command response carries a `next_step` field, and these are by far the largest hint payloads in the survey: the `open` command's `next_step` alone is 1,137 bytes / 248 tokens and reads as a procedure, not a suggestion - it names the exact next command, states that the poll will be silent and must not be killed, says what to do if `layout_warnings` arrive, forbids `--timeout-ms` in normal use, and tells the agent what to do after a session end.
Distinct `next_step` variants exist per outcome: feedback received, session ended, timeout expired, export written with notices, export written clean, share published.
The `ended` and final-`feedback` responses both carry guidance to stop polling and deliver remaining updates in chat instead of reopening.
For calibration against the other tools: gh-axi's hints are 20 to 41 tokens per response and are a list of candidate commands, whereas this tool's are 100 to 250 tokens per response and are an instruction with rationale.

### 1.9 quota-axi

- URL: https://github.com/kunchenguid/quota-axi
- Surveyed at commit `335be6f7ccbb637feb1e0c2b4d30268af41f9f4f`, 2026-07-28, tag `quota-axi-v0.1.16`.
- Files read: `README.md`, `src/render.ts`, `src/advice.ts`, `src/args.ts`, `src/interpretation.ts`, `src/pace.ts`, `src/types.ts`, `src/commands.ts`.
- This is the most useful CLI in the sample for calibration, because its README publishes the same report in both renderings, so the compaction dose can be measured on identical facts from the vendor's own documentation rather than reconstructed.

**Output format** (docs, `README.md:26-218`; source, `src/render.ts`).
Two formats, and the split is deliberate rather than legacy: compact TOON on stdout by default, `--json` for "the same normalized model as structured JSON", `schemaVersion: 3`.
The default rendering is three tables plus a `help` block, each with a declared row count and column list, and it prefixes two metadata lines (`bin:`, `description:`) and a `generatedAt:` timestamp.
Timestamps are ISO-8601 and quoted; absent values are the literal `none` or `unknown` rather than empty cells.

Verbatim, the default report (docs, `README.md:38-80`), 3,089 bytes / 1,202 tokens for six providers, fifteen windows, and nine derived rows:

```
providers[6]{provider,plan,source,status,refreshedAt}:
  claude,pro,oauth,fresh,"2026-03-15T16:41:55.000Z"
  codex,plus,cli-rpc,fresh,"2026-03-15T16:41:58.000Z"
  cursor,pro,api,fresh,"2026-03-15T16:41:59.000Z"
  copilot,individual,api,fresh,"2026-03-15T16:42:00.000Z"
  grok,unknown,web,fresh,"2026-03-15T16:42:00.000Z"
  kimi,unknown,api,fresh,"2026-03-15T16:42:00.000Z"
windows[15]{provider,id,label,percentRemaining,resetsAt,pace,reserve,state}:
  claude,five_hour,session,82,"2026-03-15T20:10:48.000Z",behind,12.4,fresh
  claude,seven_day,week,64,"2026-03-20T17:59:45.600Z",ahead,-8.2,fresh
  ...
effective[9]{provider,scope,effectivePercentRemaining,boundedBy,limitingWindowIds,pace,aheadWindows,unknownPace,worstReserve,unresolvedWindowIds,relationshipStatus}:
  claude,all_models,64,"five_hour + seven_day",seven_day,mixed,seven_day,none,-8.2,none,known
  ...
help[3]:
  Run `quota-axi --provider claude --json` for JSON output
  Run `quota-axi --full` to include account and source-attempt details
  Run `quota-axi auth` to inspect local auth source availability without printing secrets
```

The measured dose, all from the same README:

| rendering | scope | bytes | tokens |
|---|---|---|---|
| default TOON | all 6 providers, 15 windows, 9 effective rows | 3,089 | 1,202 |
| default TOON, Claude rows only | 1 provider, 4 windows, 3 effective rows | 978 | 363 |
| `--json` | 1 provider (Claude), 3 windows | 3,090 | 1,203 |

So one provider in JSON costs the same as six providers in TOON: a 3.3x ratio on Claude alone.
That 3.3x is not a pure format effect, and the README says so: "Default TOON keeps token cost low: window rows expose `pace` status and signed `reserve` only. Full projection evidence is in `--json`" (docs, `README.md:402`).
Isolating the two components on the same four window rows:

| rendering, identical 8 fields per row | bytes | tokens | ratio vs TOON |
|---|---|---|---|
| TOON table | 384 | 168 | 1.0x |
| minified JSON array of objects | 664 | 224 | 1.33x |
| pretty-printed JSON array of objects | 881 | 335 | 2.0x |

So for this data the syntax change alone is worth 1.33x against minified JSON and 2.0x against pretty-printed, and the remaining part of the observed 3.3x comes from dropping 10 of the 14 `pace` sub-fields.
That decomposition is the single most useful number in this survey for setting an F1 dose honestly: a shipped, vendor-measured "token-efficient" rendering is about 1.3x to 2x on syntax, and the rest of any larger figure is field selection wearing the same badge.

**Disclosure** (docs, `README.md:302-330`; source, `src/args.ts`).
Three tiers by flag rather than by subcommand, since there are only two real commands (`quota-axi` and `auth`).
Default output is the compact tables; `--full` adds "quota account identity and source attempts"; `--json` adds all derived projection evidence.
The README is explicit that the extra fields are omitted unless asked for: "Account identity and per-source `attempts` are omitted unless `--full` is passed."
`--help` is described in the flag table as "Print terse AXI help".
Enum discovery is by documentation table rather than by error text: the README enumerates ten enums (provider statuses, sources, window kinds, pace statuses, projection confidence, cycle basis, relationship statuses, attempt statuses).

**Error style** (source, `src/args.ts:42-79`, `src/advice.ts`).
The usual AXI three-part block with `VALIDATION_ERROR` codes.
Verbatim (source, `src/args.ts`):

```
error: --provider requires a comma-separated provider list
code: VALIDATION_ERROR
help[1]:
  Pass --provider=... if the value begins with --
```

```
error: unknown argument: --porvider
code: VALIDATION_ERROR
help[1]:
  Run `quota-axi --help` for supported commands and flags
```

```
error: unsupported provider
code: VALIDATION_ERROR
help[1]:
  Supported providers: claude, codex, cursor, copilot, grok, kimi
```

The last one enumerates the valid set, which is the pattern GitHub's `candidates` field and Netdata's "use the `list_nodes` tool" advice also implement.

What makes this tool distinctive is that it treats *degraded state* as structured data rather than as an error string, and says why.
A provider whose quota could not be read fresh returns a successful report with a `state` object carrying `status`, `stale`, `sourcesTried`, `authStatus` (`usable` / `expired_refreshable` / `unusable`), `reason` (a machine code such as `keychain_access_required` or `credentials_expired`), `remedyCommand` (a literal command string such as `quota-axi --allow-keychain-prompt` or `grok`), plus human `error` prose (source, `src/advice.ts:7-70`; docs, `README.md:329-350`).
The README then instructs callers not to parse the prose: "Callers must branch on `authStatus`, `status`, and `reason`, not on human error prose alone, and must not treat `expired_refreshable` as logged out."
That is a shipped, documented argument for the machine-readable side of the actionable-error factor, and a `remedyCommand` field is a stronger form of hint than any of the MCP servers offer.

**Composability** (source, `src/render.ts`, `src/commands.ts`; docs, `README.md:20-24`).
Stdout carries the report only; the tool is read-only by design ("it never routes, recommends, proxies, intercepts, logs in, imports browser cookies, or mutates provider state").
Row-oriented tables make `grep` and `awk` work directly, and `--json` exists for callers that would otherwise need `jq`-style extraction.
`--provider claude,codex` is server-side row filtering, which is the response-shaping lever this tool offers in place of field selection.
It does not read stdin.

**Aggregation** (source, `src/interpretation.ts`, `src/pace.ts`; docs, `README.md:355-403`).
This tool is mostly aggregation, and the aggregations are the product.
Two layers.
Per window, a derived `pace` object computes elapsed and remaining cycle fractions from `generatedAt`, a signed `reservePercentPoints`, a `burnMultiple`, and a projected exhaustion timestamp, with an `on_pace` deadband of plus or minus 1.0 percentage point "for API rounding noise".
Across windows, `quotaSemantics.effectiveAvailability` answers the question the raw rows cannot: the effective remaining percentage per scope, the complete `boundedBy` window set it was computed from, and the currently `limitingWindowIds`, plus a `pace` summary over every bounding window with `worstReservePercentPoints` and `worstReserveWindowId`.
The README states the reason the aggregate exists in one line: "Do not interpret a model window's percentage in isolation."
Three refusals sit alongside those aggregates and are worth recording because they are what makes an aggregate trustworthy rather than merely present: `quotaSemantics.status` is `known` only when the tool understands the window relationships, otherwise `partial` or `unknown` with the unresolved windows named in `unresolvedWindowIds`; stale reports drop `effectivePercentRemaining` and `limitingWindowIds` entirely rather than presenting a stale number as headroom; and pace is computed only from provider-supplied cycle boundaries, never inferred for "monthly, rolling, or unlabeled periods".
The tool also refuses to cross the line from aggregate to advice: "This is factual inspectable data, never a provider/model routing recommendation."

**Hints** (source, `src/advice.ts:19-70`).
Two kinds, and they are assembled by a dedicated `annotateQuotaAdvice` pass rather than inline in the renderers.
Static hints are three lines appended to every report, pointing at the three disclosure levers (`--json`, `--full`, `auth`).
Conditional hints are generated from detected state: when a stale read is fixable by a one-time macOS Keychain grant, the provider's `state.reason` and `state.remedyCommand` are set *and* an agent-directed line is added to the top-level `help` list; the same happens for a refreshable-but-expired Grok token, and notably not for a Pi-owned credential, "because Grok cannot refresh Pi-owned credentials".
So the hint is suppressed precisely when it would be wrong, which is the same discipline as the count-line logic in gh-axi and the severity filter in lavish-axi.

### 1.10 npm-axi

- URL: https://github.com/SSBrouhard/npm-axi
- Surveyed at commit `f64fd7bc88caf1ded2a068b99c10ba309d8a7514`, 2026-07-21, nearest tag `v0.1.1`.
- Files read: `README.md`, `src/help.ts`, `src/format.ts`, `src/args.ts`, `src/registry.ts`, `src/commands/search.ts`, `src/commands/view.ts`, `src/commands/versions.ts`, `src/commands/downloads.ts`, `test/search.test.ts`, `test/view.test.ts`, `test/helpers.ts`.
- The smallest tool in the CLI half of the sample (530 lines of source, 4 data commands), and the only one that publishes an explicit mapping from its own features to the AXI principle list, which is directly comparable to Tokenist's factor list. Its README table is reproduced in section 3.

**Output format** (docs, `README.md:28-90`; source, `src/commands/*.ts`).
One format, TOON via `axi-sdk-js`, no `--json`.
Handlers return plain objects and the SDK encodes them, so the shape is chosen per command: `search` returns `{count, packages, help}`, `view` returns `{package, help?}`, `versions` returns `{latest, count, versions}`, `downloads` returns `{downloads}`.
Optional fields are conditionally assigned rather than emitted as null (`if (license) pkgOut.license = license`), so absent data does not appear.
Dates are truncated to `YYYY-MM-DD` from the registry's ISO timestamps (source, `isoDate`), and whitespace in every free-text field is collapsed to single spaces before rendering (source, `collapseWhitespace`), which is the same "do not let markdown expand a row" instinct as GitHub's CSV mode.

Verbatim, the list-shaped output (docs, `README.md:32-42`), 518 bytes / 148 tokens:

```
count: 5 of 585437 total
packages[5]{name,version,description}:
  unstated-next,1.1.0,200 bytes to never think about React state management libraries ever again
  @risingstack/react-easy-state,6.3.0,React state management with a minimal API. Made with ES6 Proxies.
  constate,4.0.0,Yet another React state management library that lets you work with local state and scale up to globa …
  ...
help[2]:
  Run `npm-axi view <name>` for details
  Run `npm-axi search "react state management" --limit 35` for more results
```

And the detail-shaped output (docs, `README.md:47-64`), 411 bytes / 124 tokens:

```
package:
  name: axios
  version: 1.17.0
  license: MIT
  description: Promise based HTTP client for the browser and node.js
  dependencies: 4
  weeklyDownloads: 118010181
  homepage: "https://axios-http.com"
  repository: "https://github.com/axios/axios"
  published: 2026-06-03
  readme: First ~800 chars of the README...
    readmeChars: 54720
help[1]: Run `npm-axi view axios --full` to see complete README
```

Field projection is aggressive and is the tool's stated principle 2 ("Minimal default schemas"): `search` keeps 3 fields per record, `view` keeps at most 11 including two derived ones.
Two hard caps are in the source: descriptions are truncated to 100 characters with a trailing `…` (`truncateLine`, `src/commands/search.ts:28`), and READMEs to 800 characters with the original length reported alongside as `readmeChars` and a `--full` escape hatch named in the `help` block (`src/commands/view.ts:23`, `:53-66`).
On measurement, I can give an honest ratio only for the tool's own test fixture, because the repo mocks the registry with trimmed objects rather than recording real ones: for the 2-row fixture at `test/search.test.ts:7-14`, the mocked registry JSON is 247 bytes / 59 tokens and the TOON rendering of the same two rows is 184 bytes / 54 tokens, a 1.09x ratio.
That number should not be quoted as the tool's compaction dose.
The real `/-/v1/search` response carries roughly a dozen more keys per object (score, searchScore, publisher, maintainers, links, keywords, date, and more), none of which the declared `SearchObject` interface even models (source, `src/registry.ts:6-12`), so the shipped saving against the live registry is dominated by discarding those fields, not by the syntax.
The README's own claim is the generic one, "~40% fewer tokens than JSON", 1.67x, the same figure chrome-devtools-axi cites.

**Disclosure** (source, `src/help.ts`).
Two tiers, and both are small: `TOP_LEVEL_HELP` is 632 bytes / 144 tokens, listing 5 commands one line each with their key flag inline, and the 5 per-command help entries are 125 to 309 chars each, median 301 chars / 77 tokens, 330 tokens for the whole set.
Each per-command entry is the same four parts: a usage line, two or three lines of prose about what the output contains, a `Flags:` block with defaults and maxima ("Max results (default 20, max 250)"), and two examples.
So a full read of every help text in this tool costs less than half of what a single `--json` provider report costs in quota-axi, which is a fair illustration of how cheap layered CLI help is when the surface is small.
The third channel is ambient: `setup hooks` installs `SessionStart` hooks for three agents, and an installable skill exists for on-demand loading; the README frames them as alternatives, "You only need one of these".
With no arguments the tool prints its identity plus the local `./package.json` dependencies, "live context with no network call", which is its principle 8 ("Content first").

**Error style** (source, `src/registry.ts:39-70`, `src/commands/search.ts:12-16`, `src/commands/view.ts:18-21`).
The AXI three-part block, with four codes in use: `VALIDATION_ERROR`, `NOT_FOUND`, `NETWORK`, `REGISTRY`.
Exit codes are documented as `0`/`1`/`2` with `2` for validation, matching the other AXI tools, and the README states "no prompts" as part of the same principle.
Verbatim (source):

```
error: package "reactt" not found in the npm registry
code: NOT_FOUND
help[1]:
  Run `npm-axi search "reactt"` to find similar packages
```

```
error: a search query is required
code: VALIDATION_ERROR
help[1]:
  npm-axi search "<query>" [--limit 20]
```

```
error: could not reach the npm registry
code: NETWORK
help[1]:
  Check your network connection and try again
```

```
error: the npm registry returned an unexpected response
code: REGISTRY
help[1]:
  Try again in a moment
```

The `NOT_FOUND` case turns a dead end into a next call with the same argument, which is the recovery-oriented pattern also used by Netdata ("use the `list_nodes` tool") and context7 ("use the 'resolve-library-id'").
Note also the treatment of the empty result, which this tool calls out as its own principle ("Definitive empty states"): `search` with no matches returns `{ packages: '0 packages found for "zzzznotreal"' }` (fixture, `test/search.test.ts:34-38`), a successful response with a sentence in the payload slot rather than an empty array, so the agent cannot mistake an empty list for a failed parse.
One inconsistency worth recording: the flag parser silently clamps a bad `--limit` to the default instead of rejecting it (`parseLimit` returns the fallback for anything non-numeric or below 1, source `src/args.ts:41-51`), which is the opposite choice from gh-axi's "a repeated flag with a missing or empty value fails with a validation error instead of being silently dropped".

**Composability** (source, `src/commands/*.ts`).
Read-only, no authentication, stdout carries only the encoded object, output is line-oriented for the list commands.
`--limit` is push-down filtering on the request (clamped at 250 for search, 100 for versions), and `--full` is the only response-shaping flag.
No stdin input, no field selection, no server-side query language.

**Aggregation** (source, `src/commands/view.ts:34-46`, `src/commands/search.ts:36`, `src/commands/downloads.ts`).
Four pre-computed values, and each replaces a call or a computation the agent would otherwise make: `dependencies` is `Object.keys(manifest.dependencies).length` rather than the dependency map; `weeklyDownloads` is fetched from a second endpoint and folded into the same `view` response, so "is this maintained" is one call rather than two; `count: N of M total` carries the registry's total match count beside the page; `readmeChars` reports the size of what was truncated.
`versions` additionally returns `latest` beside the page so the most-asked field is not buried in the rows.

**Hints** (source, `src/commands/search.ts:30-35`, `src/commands/view.ts:67-70`).
Conditional and arithmetic rather than static.
`search` always suggests `view <name>`, and adds a "more results" line only when `total > packages.length && limit < MAX_LIMIT`, with the suggested limit computed as `min(limit + 30, 250)` so the next command is a concrete, valid escalation rather than advice (fixture, `test/search.test.ts:28-32`, asserting `--limit 32` after a `--limit 2` call).
`view` emits its `--full` hint only when the README was actually truncated.
This is the smallest hint budget in the CLI sample, one or two lines of about 10 to 20 tokens, against lavish-axi's 100 to 250.

## 2. Median tables

Read these as a sample of five, not a population. n=5 means the median is the third value; where the five disagree I give the range instead, as the brief asks.
All token counts are `cl100k_base`.

### MCP servers

| property | context7 | github-mcp-server | playwright-mcp | netdata | markitdown-mcp | median / count |
|---|---|---|---|---|---|---|
| tools advertised | 2 | 115 | 69 (25 by default) | 13 | 1 | **13** |
| whole surface presented up front | yes | no, toolset flags | no, `--caps` flags | yes | yes | 3 of 5 yes |
| tool-description median chars | 1,218 | 69 | 34 | 214 | 88 | **88** |
| tool-description median tokens | 244 | 13 | 6 | 36 | 22 | **22** |
| tool-description range chars | 429-2,006 | 17-1,115 | 14-340 | 72-314 | 88 | |
| descriptions carry examples | yes | in operands | some | some | no | 4 of 5 some or yes |
| descriptions document errors | no | no | no | no | no | **0 of 5** |
| every operand typed | yes | 114 of 115 | yes | yes | yes | **5 of 5** |
| every operand described | yes | 114 of 115 | most | yes | **no** | 4 of 5 |
| enums declared anywhere | no | 56 of 115 tools | 16 uses | yes | no | 3 of 5 |
| `required` declared | yes | 108 of 115 | yes | yes | yes | **5 of 5** |
| nested object or array-item fields declared | n/a | 5 of 7 tools | yes | prose only | n/a | 2 of 3 applicable |
| `additionalProperties` constrained | no | no | no | no | no | **0 of 5** |
| response envelope | none | 3 keys (`items`,`totalCount`,`pageInfo`) | `###`-titled markdown sections | 4 keys, upstream API envelope | none | 3 of 5 have one |
| pretty-printed | n/a, text | no, minified | n/a, text (`json` mode pretty) | no, minified | n/a, text | 0 of 2 JSON servers pretty |
| null or absent fields written out | no | no | no | no | n/a | **0 of 4** |
| timestamps | dropped | ISO-8601 | n/a | epoch integers | n/a | 1 ISO, 1 epoch |
| one measured list response | 70 tok / 1 record | 101 tok / 1 record; 780 tok / 10 | 100 tok / 4 rows | 262 tok / 4 rows | 75 tok / 5-row table |
| envelope share of a small list | 0% | ~15% | n/a | **~45%** | 0% | |
| pagination | none | cursor and `page`/`per_page`, 29 of 115 tools | none | none | none | **1 of 5** |
| total count returned | no | yes | counts of suppressed items only | no | no | **1 of 5** |
| has-more indicator | no | yes | no | no | no | **1 of 5** |
| other volume control | prose call cap | `fields` selection on 11 tools | `depth`, `filename` offload, default filters | `cardinality_limit` (max 500), `points` | none | 4 of 5 have one |
| error carries a machine code | no, message only | yes, both tiers | no | yes, JSON-RPC | no | 2 of 5 |
| error names the offending field or value | yes | yes | yes | yes | no | 4 of 5 |
| error enumerates valid values | sometimes | yes, `candidates` | no | via a named tool | no | 2 of 5 |
| error names a next step | yes | rarely | yes | yes | no | 3 of 5 |
| failures surfaced as MCP errors | **no**, plain results | yes, `isError` | yes, `isError` | yes, JSON-RPC error | uncaught exception | 3 of 5 |
| pre-computed aggregates in responses | bucketed labels only | narrow (`sub_issues_summary`, counts) | counts (console errors, hidden rows) | yes, whole tools | none | 3 of 5 |
| summary of what the caller must act on | no | no | yes, `Page` section | partial | no | 1 of 5 |
| hint content attached to success | yes, conditional notice | **no** | yes, three kinds | yes, 159-327 tok advisories | no | 3 of 5 |
| composite or workflow operations | no, prose-sequenced pair | yes, 16 method-dispatch tools | yes | yes | n/a | 3 of 4 applicable |

The three numbers most worth carrying into the pole-setting argument:
the median MCP tool description is **88 chars / 22 tokens**, not a paragraph;
**no** server in the sample documents error codes in a description or constrains `additionalProperties`;
and only **one of five** paginates, while **four of five** have some other volume control, so "no pagination" is normal practice but "no volume control at all" is not.

### AXI-style CLI tools

| property | gh-axi | chrome-devtools-axi | lavish-axi | quota-axi | npm-axi | median / count |
|---|---|---|---|---|---|---|
| commands | 15 groups | 35 | 10 | 2 | 5 | **10** |
| default output format | TOON | TOON + text | TOON | TOON | TOON | **5 of 5 TOON** |
| separate machine format flag | no | no | no | `--json` | no | **1 of 5** |
| separate human format | none | none | none | none | none | **0 of 5** |
| lists are header-plus-rows | yes | n/a | yes | yes | yes | 4 of 4 applicable |
| top-level help tokens | 186 | 952 | 237 | not measured | 144 | **211** of 4 measured |
| per-command help entries | 15 | 35 | 10 | 2 | 5 | |
| per-command help median tokens | 211 | 89 | 130 | not measured | 77 | **110** of 4 measured |
| whole help corpus tokens | 3,977 | 3,768 | 1,218 | not measured | 330 | 1,218 to 3,977 |
| always-loaded skill tokens | 1,785 | 1,005 | ships one | ships one | ships one | 1,005 to 1,785 |
| help layers | 3 + skill | 2 + skill | 2 + skill + playbooks | flags + skill | 2 + skill/hooks | **3** |
| error block is message + `code:` + `help[n]:` | yes | yes | yes | yes | yes | **5 of 5** |
| closed set of error codes | 9 | 7 | shared SDK set | shared SDK set | 4 | |
| error names the offending value | yes | yes | yes | yes | yes | **5 of 5** |
| error enumerates the valid set | yes | partly | n/a | yes | no | 2 of 4 applicable |
| error names the repairing command | yes | yes | yes | yes, `remedyCommand` field | yes | **5 of 5** |
| exit codes 0 / 1 / 2 with 2 for validation | yes | yes | yes | yes | yes | **5 of 5** |
| reads stdin | yes | yes, whole scripts | no | no | no | 2 of 5 |
| field selection on lists | `--fields` allowlist | n/a | n/a | `--provider` row scope | `--full` only | 2 of 5 |
| truncation with in-band notice and named escape | yes, 500 chars / 20k log tail | yes, 2,000 chars | yes, file paths | n/a | yes, 800 chars + `readmeChars` | **4 of 4 applicable** |
| out-of-context offload to files | temp log file | 6 flags | export and scene files | no | no | 3 of 5 |
| count line with a total | `count: N of M total` | n/a | n/a | n/a | `count: N of M total` | 2 of 2 applicable |
| refuses to print a total it cannot trust | yes | n/a | n/a | yes, drops stale aggregates | no | 2 of 3 |
| pre-computed aggregates | yes, 4 kinds | yes, per-command bundling | yes, over time and findings | yes, the whole product | yes, 4 values | **5 of 5** |
| hints on every response | yes | yes | yes | yes | conditional | **5 of 5** |
| hint budget per response, tokens | 20-41 | 15-30 | **100-250** | ~30 static plus conditional | 10-20 | **~30**, range 10-250 |
| hints computed from returned content | table-keyed, repo-substituted | **yes, parsed from payload** | outcome-keyed | state-keyed | arithmetic on counts | 3 of 5 conditional on data |
| own claimed compaction dose | 2 to 3.2x measured here | ~1.67x claimed | not claimed | 1.33 to 2x syntax, 3.3x with field drop | ~1.67x claimed | **1.3x to 2x syntax** |

The CLI half of the sample is internally consistent to the point of being one design, which is expected: four of the five share `axi-sdk-js` and the same author, so treat them as one datapoint about a convention rather than five independent observations of practice.
The convention, stated as a checklist, is npm-axi's own README table (docs, `README.md:120-133`), reproduced verbatim because it is the closest thing the outside world has published to Tokenist's factor list:

| # | Principle | In npm-axi |
| --- | --- | --- |
| 1 | Token-efficient output | TOON on stdout via `axi-sdk-js` |
| 2 | Minimal default schemas | `search` returns name, version, description |
| 3 | Content truncation | README preview with `readmeChars` + `--full` |
| 4 | Pre-computed aggregates | total counts, dependency count, weekly downloads |
| 5 | Definitive empty states | `0 packages found for "<query>"` |
| 6 | Structured errors & exit codes | TOON errors; `0`/`1`/`2` exit codes; no prompts |
| 7 | Ambient context | `setup hooks` + installable skill |
| 8 | Content first | no-args lists the local project's dependencies |
| 9 | Contextual disclosure | next-step `help` lines on lists |
| 10 | Consistent help | `npm-axi <command> --help` |

Three of those ten have no counterpart in Tokenist's six factors: definitive empty states (5), ambient context (7), and content-first zero-argument behaviour (8).

### Cross-cutting rendering measurements

Collected in one place because section 3 leans on them.
All are on identical facts, varying only the rendering.

| comparison | rows | ratio in tokens | source |
|---|---|---|---|
| pretty JSON to minified JSON | 1 issue | 1.55x | github-mcp-server |
| pretty JSON to minified JSON | 30 records | 1.61x | gh-axi comparison set |
| minified JSON to CSV with `#` preamble | 1 issue | 1.03x | github-mcp-server, shipped feature |
| minified JSON to CSV with `#` preamble | 10 issues | 1.33x | github-mcp-server, shipped feature |
| minified JSON to TOON table | 4 quota windows | 1.33x | quota-axi README |
| pretty JSON to TOON table | 4 quota windows | 2.00x | quota-axi README |
| minified JSON to TOON table | 30 issues | 2.00x | gh-axi comparison set |
| pretty JSON to TOON table | 30 issues | 3.21x | gh-axi comparison set |
| minified JSON to labelled text lines | 1 library record | 1.70x | context7, shipped rendering |
| CSV to Markdown table | 5 records | 0.77x (Markdown costs more) | markitdown comparison set |
| CSV to minified JSON | 5 records | 0.67x (JSON costs more) | markitdown comparison set |
| TOON list, data only, to the same list plus a `help` block | 2 rows | 0.54x (hints double a tiny response) | gh-axi |
| TOON list, data only, to the same list plus a `help` block | 30 rows | 0.93x | gh-axi |

Two patterns hold across every row above.
First, **row count decides the dose**: the identical rendering change measures 1.03x at one row and 1.33x at ten (GitHub's CSV), or 1.33x at four rows and 2.0x at thirty (TOON against minified JSON), because column names and preambles are fixed costs amortised over rows.
Second, **the large ratios are not the syntax**: the biggest measured gap in the sample, quota-axi's 3.3x, decomposes into 1.33x from syntax and the remainder from dropping 10 of 14 fields; and the honest syntax-only range across all five renderings is **1.3x to 2.0x against minified JSON, 2.0x to 3.2x against pretty-printed**.

## 3. Implications for Tokenist poles

Written after sections 1 and 2, having then read `docs/modules/interface-layer.md` sections 2.1 to 2.3 and the factor table at section 2.
Each subsection says what the survey implies for the off pole, what it implies for the on pole, and one recommendation: keep, adjust with the change stated, or flag a divergence.
Two standing caveats.
The MCP half of the sample is five independent vendors and can carry a claim about practice; the CLI half is four tools sharing one SDK and one author plus one third-party imitator, so it can carry a claim about a *convention* and not about the field.
And n=5 does not support a tight median: where the five disagree I give the range.

Two findings cut across every factor and are stated once here.

**Row count decides every rendering dose.**
Every rendering treatment in the survey measures near 1.0x on a single-record response and reaches its headline ratio only in the tens of rows, because column names, envelopes, preambles, and hint blocks are fixed costs.
Tokenist's F1 dose table averages bytes per response across every reference-path response of all 90 tasks, which mixes one-record `get_ticket` responses with paged list responses.
That average is honest but it hides the fact that the treatment is nearly inert on the detail-shaped half of the corpus, and correctness effects are most plausible on exactly the tasks where the treatment is inert.

**Almost all the measured factor effects in practice come from dropping fields, not from changing syntax.**
The syntax-only range across five shipped renderings is 1.3x to 2.0x against minified JSON and 2.0x to 3.2x against pretty-printed.
Every larger published figure in the survey decomposes into a smaller syntax term plus a field-selection term.
Any Tokenist factor whose dose is reported as a single ratio should report the decomposition, because the two halves are separately actionable and only one of them is a presentation change.

### 3.1 F1 Compaction

**What the survey says about the off pole.**
Partly supported, partly unattested, and the unattested parts are the two doing most of the work.

The envelope is supported.
Netdata passes its dashboard API payload straight through, envelope and all: `{api, agents, versions, contexts}`, where `agents` carries per-agent provenance and `versions` five cache-invalidation hashes, and on a four-item list that preamble is about 45 percent of the response and does not shrink as the list grows.
GitHub keeps a slimmer three-key envelope (`items`, `totalCount`, `pageInfo`).
So `{api_version, status, data, error, pagination}` is a fair, if slightly fuller, model of the fuller end of practice.

Nulls written out is **not** supported.
Zero of the four MCP servers with structured responses emit absent fields.
GitHub tags nearly every field of every `Minimal*` type `omitempty`; context7 skips any field that is absent or sentinel; playwright drops empty sections entirely; lavish-axi and npm-axi use spread guards and conditional assignment.
This is the one place where the current off pole is not modelling any surveyed server.

Pretty-printing is **not** supported at the tool boundary.
Both JSON-emitting MCP servers minify (`json.Marshal`, `BUFFER_JSON_OPTIONS_MINIFY`).
The doc's justification is that pretty-printing is what "every client that shows them to a human" does, which is true of a dashboard but is not what arrives in a model's context.
Measured, this choice alone is worth 1.55x to 1.61x, so it is a large share of the achieved 1.94x to 2.47x.

**What the survey says about the on pole.**
The on pole is a competent implementation and slightly ahead of practice, which is the right side to err on.
TOON itself appears nowhere outside the AXI family; the two vendor-shipped compaction treatments are GitHub's CSV mode (dot-notation columns, arrays joined with `;`, metadata hoisted into a `#` preamble, `body` whitespace-normalised) and context7's labelled text lines.
Both are row-shaped renderings of the same kind, and GitHub's is feature-flagged and instrumented for exactly the reason Tokenist exists.
Measured on identical facts, TOON and CSV land in the same band: 1.33x at four rows, 1.33x at ten, 2.0x at thirty against minified JSON.
Round-trip-checked TOON with a minified-JSON fallback is a defensible superset of that.

**Recommendation: adjust, in three specific ways.**

1. Drop written-out nulls from the off pole, or keep them and report their contribution separately.
   Nothing in the sample writes them, so they are the clearest strawman component.
   If they stay, the exposure report should carry `f1_off_bytes_nulls_dropped` alongside `f1_off_bytes` so a reader can see the ratio with and without.
2. Record a third reference rendering per response: minified JSON with the envelope kept and nulls dropped.
   That gives the campaign three ratios instead of one - envelope-and-nulls, syntax, and total - which is exactly the decomposition quota-axi's own documentation makes and the only way to answer "is this effect a strawman" from the data rather than from argument.
3. Report the F1 dose split by response shape, list-shaped versus single-record, not only as a per-suite mean.
   The survey predicts the list half will show 2x to 3x and the detail half near 1.1x, and the Support suite's low 1.94x is consistent with a shape mix rather than only with free text.

**Flag a divergence.**
Two shipped compaction levers have no representation in F1 at all: caller-driven field selection (GitHub's `fields` enum on 11 tools, whose description names the cost of the heaviest fields; gh-axi's `--fields` allowlist) and hard truncation with an in-band notice and a named escape hatch (gh-axi 500 chars and a 20,000-char log tail with a temp-file path, chrome-devtools-axi 2,000 chars, npm-axi 800 chars plus `readmeChars` plus `--full`, playwright's `filename` offload on 11 tools).
Four of the five CLIs and two of the five MCP servers ship truncation-with-escape.
Tokenist's F1 changes the rendering of a whole response and never truncates or lets the caller choose fields, so the benchmark is measuring the minority lever.
This is worth stating in the write-up whatever the F1 result, because a null on rendering says nothing about the levers practitioners actually reach for.

### 3.2 F2 Aggregation

**What the survey says about the off pole.**
"One tool per op" is *more* granular than practice, and this is a real, quantified gap.
GitHub ships 115 tools where an unconsolidated surface would be about 170: sixteen tools take a `method` enum dispatching to 71 sub-operations (`pull_request_read` with 9 methods, `projects_write` with 7, `issue_write` with `create`/`update`).
Netdata does the same with `execute_function`, which dispatches to named live-data functions.
So the surveyed default is not one tool per operation; it is operations grouped behind a dispatch operand to keep the surface small.

**What the survey says about the on pole.**
Strongly supported, and Tokenist's six composites are closer to shipped practice than the doc's own defence claims.
Each surveyed vendor's real composites do exactly what the doc says: work an agent otherwise buys with turns.
`chrome-devtools-axi open` navigates, waits, snapshots, counts refs, and suggests, replacing two MCP calls.
Netdata's three weights tools each encapsulate a baseline-versus-problem-window comparison.
quota-axi's `effectiveAvailability` computes the effective figure across bounding windows and returns which windows bound it.
gh-axi's dashboard runs two queries in parallel and returns both.
GitHub's `projects_write.update_project_items` resolves names to ids then mutates per item.
Two features of Tokenist's composites are independently attested as the right design: returning *why* an action could not be taken (`allocate_orders` naming the warehouses that would fit) matches quota-axi's `boundedBy` / `limitingWindowIds` and GitHub's `candidates`; and `alert_summary` counting over every page matches gh-axi's `checksSummary` reduction and GitHub's `totalCount`.

**Recommendation: keep, with one measurement guard.**
Do not change the composites and do not change "one tool per op" as the off pole - the un-consolidated extreme is a legitimate lower anchor and consolidation is a confound Tokenist deliberately does not vary.
But note in the write-up that the off pole is below median practice on surface granularity, so an F2 effect is partly an effect against an unusually fine-grained surface.

The guard: two of the six composites (`alert_summary`, `stock_shortfall`) exist mainly to avoid walking pages.
Only one of five MCP servers returns a total count, so an off pole with no totals is attested, but it means F2's measured effect for those two composites is partly a pagination artifact rather than an aggregation one.
Record, per suite, whether the off-pole list operations return a total count and a has-more flag, and report the F2 effect with those two composites separated from the four decision-making ones.

### 3.3 F3 Summaries

**What the survey says about the off pole.**
Well supported.
"Payload only" is the median: four of five MCP servers have no summary of what the caller must act on, and GitHub - the most heavily engineered server in the sample - has none at all on success.
This is the off pole with the least strawman risk of the six.

**What the survey says about the on pole.**
Supported, with two refinements from the one server that does it well.
Playwright appends a `Page` section to any response after a state change, and it is written to surface exceptions rather than to restate the payload: console output is *counted* (`Console: 3 errors, 1 warnings`) rather than included, and the HTTP status line appears only when the status is not 2xx.
The second refinement is suppression: quota-axi drops `effectivePercentRemaining` and `limitingWindowIds` entirely on a stale report rather than presenting a stale number as headroom, gh-axi drops a total smaller than the page on screen because the search index lags, and lavish-axi returns only layout findings that pass a severity filter while "cosmetic, intentional, transient, tiny, and uncertain observations stay silent".
Three independent tools implement the same rule: a summary you cannot compute correctly must be absent, not approximate.

**Recommendation: keep, and add the suppression rule as a testable property.**
Keep the derivation from op metadata; it matches practice.
Add two things.
First, a summary-correctness invariant: where a summary field cannot be computed from the facts the operation returned (a count across pages the response did not cover, a percentage with an unknown denominator), F3-on must omit the field rather than emit a partial value, and a test should assert that.
Without it, F3-on can score better by asserting something the payload does not support, which would be a measurement artifact rather than an interface effect.
Second, consider whether F3-on should attach an exception-oriented state line to *every* response rather than only to operations with declared count metadata, since the one shipped implementation is unconditional and cheap (the whole `Page` section is four lines).
If that is too large a change this late, record it as a known narrowing of the treatment.

### 3.4 F4 Actionable errors

This is the factor where the survey most clearly contradicts the current pole, and the correction is cheap.

**What the survey says about the off pole.**
"Bare code + message" is below median practice.
Four of five MCP servers name the offending field or value in their ordinary, untuned error path.
GitHub: `missing required parameter: run_id`.
Playwright: `Request #7 not found. Use browser_network_requests to see available indexes.`, `Element with role "button" and accessible name "Submit" not found`, `Expected value "42", but got "41"`.
Netdata: `Invalid time range: 'after' (1784900000) must be earlier than 'before' (1784800000) when both are absolute timestamps.`
Context7: `The library you are trying to access does not exist. Please try with a different library ID.`
Only markitdown-mcp - a 137-line wrapper with no error handling whatsoever - sits at Tokenist's off pole, and even it inherits an installation-fixing message from its library.
Meanwhile only two of five servers attach a machine code at all, so "code + message" overstates the code side of the off pole while understating the message side.

**What the survey says about the on pole.**
Strongly supported, essentially field for field.
GitHub's `StructuredResolutionError` serialises as `{"error": <kind>, "name": <offending value>, "field": ..., "candidates": [<valid values>], "hint": <prose>}` across six kinds, and its source comment states the purpose in Tokenist's own terms: "Agents can parse the JSON body to self-correct without re-prompting."
Netdata's messages name the rule, the offending value, a worked example, and the discovery tool.
All five CLIs emit message plus code plus a `help[n]:` block naming the repairing command, and quota-axi goes further with a machine-readable `remedyCommand` field and documentation telling callers to branch on `authStatus` / `status` / `reason` and "not on human error prose alone".

**Recommendation: adjust the off pole, and it is the highest-value change in this report.**
Move "names the offending field and value" from the on pole into the off pole.
Concretely, the off rendering should be a code plus a message that identifies what was wrong with which value - `refund_amount 250.00 exceeds the limit`, not `VALIDATION_ERROR: invalid request` - and the on-pole delta should be exactly the three things the sample's untuned errors do *not* carry: the enumerated valid values or candidate set, the precondition or state that caused the failure, and the named alternative operation.
That preserves a real, guideline-sized contrast (two of five servers enumerate valid values; three of five name a next step) while removing the part of the contrast that no surveyed server would concede.
If this change is made, the F4 dose should be re-measured and reported as the token and field delta between the two error renderings, because the delta will shrink and reviewers will otherwise compare it against the withdrawn Stage 1 numbers.

**Also worth adopting.**
Two error-shape details from the sample are cheap and improve the on pole's realism rather than its strength: a closed, documented set of error kinds (GitHub 6, the AXI CLIs 4 to 9) so the taxonomy is enumerable, and a `remedy`-style field carrying a literal command or operation name rather than prose, which is what makes an alternative machine-usable.

### 3.5 F5 Hints

**What the survey says about the off pole.**
Attested but a minority: three of five MCP servers attach some hint content to a successful response, so "none" is the practice of two of five (GitHub, markitdown).
GitHub is the important one, because it is the most engineered server in the sample and it deliberately puts guidance only in descriptions and errors, never on success.
So the off pole is defensible without adjustment.

**What the survey says about the on pole.**
Supported, and Tokenist's dose is well calibrated.
"One to three next-step options" is exactly the gh-axi `help[n]:` block, measured at 20 to 41 tokens, and npm-axi's one-to-two lines at 10 to 20 tokens.
The range in the wild is wide: netdata attaches 159 to 327 tokens of interpretation advisory to a successful query, and lavish-axi attaches 100 to 250 tokens of procedure, so Tokenist sits at the cheap end of a 10-to-330-token spread.
The important shipped property is conditionality, which Tokenist's declared (condition, suggested op) rule pairs already have: gh-axi gives different hints for an empty list than a full one, npm-axi computes the next `--limit` arithmetically and only when more results exist, chrome-devtools-axi parses the returned snapshot and names the actual element ref, playwright appends a `part="response-body"` pointer only when a body exists, and quota-axi suppresses its Grok remedy precisely when the credential cannot be refreshed.

**Recommendation: keep, and record the hint cost so the F1-F5 interaction is visible.**
No change to either pole.
One addition: record hint bytes and hint tokens per run.
Measured on gh-axi, a two-line `help` block is 41 tokens, which is 46 percent of a two-row list response and 6 percent of a thirty-row one.
In the factorial, F5-on therefore *adds* to the response size that F1-on removes, and on the detail-shaped half of the task corpus the two treatments are of comparable magnitude and opposite sign.
Without a recorded hint cost, an F1 by F5 interaction will be uninterpretable.

A second, smaller note: chrome-devtools-axi is the only surveyed tool whose hints are computed from the payload rather than selected from a table, and it is also the one whose hints can name a specific entity the agent needs.
Tokenist's rules are surface-declared, which is the right call for genericity, but it means the on pole cannot produce the strongest shipped form of hint.
State that as a bounded treatment rather than as the guideline in full.

### 3.6 F6 Progressive disclosure

**What the survey says about the off pole.**
The answer depends on what is being compared, and the doc's justifying sentence is too strong as written.

Compared on tool descriptions alone, the off pole is far above practice: the median MCP tool description in the sample is 88 chars / 22 tokens, the mean is under 120 chars, and the longest description in five servers and 200 tools is 2,006 chars.
Compared on the whole injected surface - description plus JSON Schema with per-operand types and descriptions, which is what actually enters the model's context - the off pole is in range or slightly below.
GitHub's 115 committed tool schemas total 139,851 bytes / 39,505 tokens, which is about 344 tokens per tool including its schema.
Tokenist's off-pole interface document is 6,668 to 18,278 bytes for a suite of ten to sixteen operations, roughly 1,700 to 4,600 tokens, against roughly 3,400 to 5,500 tokens for the same tool count at GitHub's rate.
So the magnitude is defensible; it is the composition that diverges.

One component is unattested: **no server in the sample documents error codes in a tool description or schema.**
Zero of five.
Tokenist's off pole includes "every error code the operation can return with the message and precondition its taxonomy gives", and the doc says "That is what a real MCP server ships".
On this sample, that sentence is wrong for the error catalogue and right for the operand block.
The operand block is well attested: GitHub declares types, descriptions, enums, `required`, and nested item properties, with operand descriptions carrying formats and worked examples; playwright has 137 operand descriptions totalling 1,721 tokens against 747 tokens for all 69 tool descriptions combined.
Worked example calls are attested in operand text but not as a separate rendered example per operation.

**What the survey says about the on pole.**
Supported, and the shape is right, but practice runs a leaner index and a deeper ladder.
Playwright ships a genuine three-level ladder with the routing stated in the descriptions: `browser_network_requests` returns numbered one-line rows and says "Use browser_network_request with the number to get full details"; that returns headers and general metadata plus a pointer; `part="response-body"` returns one body.
Lavish-axi's playbook index is 100 tokens against a 3,512-token corpus, about 3 percent, and its documentation makes opening the drill-down mandatory in prose.
The AXI CLIs' per-command help is 77 to 211 tokens median against whole corpora of 330 to 3,977 tokens, so a targeted read costs 3 to 20 percent of the corpus.
Tokenist's on-pole abstract is 2,104 to 2,945 bytes against 6,668 to 18,278, that is 16 to 32 percent of the corpus, a much fatter index than any surveyed ladder, which caps the achievable ratio at the measured 2.5x to 6.2x.

**Recommendation: adjust the off pole's composition, keep its magnitude, keep the on pole.**

1. Narrow the doc's claim at `interface-layer.md:89`.
   "That is what a real MCP server ships" holds for the operand block and not for the error catalogue; no surveyed server ships error documentation up front.
   Either move the error catalogue behind `help <operation>` in both poles, which makes the off pole match the sample and shrinks the dose honestly, or keep it and label it explicitly as a deliberate exceedance of measured practice with this survey as the citation.
   The first is more defensible; the second is acceptable if the doc says so out loud.
2. If the surface must stay large enough for disclosure to be measurable - which is the doc's stated reason for choosing option 1 and is sound - get the size from the attested component rather than the unattested one: a full JSON-Schema-equivalent operand block per operation, with types, requirement, enums, and a worked example, is worth about 344 tokens per tool in shipped practice and needs no exceedance to reach the off pole's current magnitude.
3. Consider a leaner abstract.
   A first sentence per operation is 16 to 32 percent of the corpus; every surveyed index is 3 to 20 percent.
   Not a correctness problem, but it is the difference between a 3x and a 10x dose, and the doc already reports the ratio per run so the change would be visible.

**Flag a divergence, and this one matters for how an F6 null is read.**
The dominant shipped form of progressive disclosure is not description collapsing at all - it is **surface gating**.
GitHub groups 115 tools into 26 toolsets of which 6 are on by default, plus `--read-only` and `--tools`, and its README states the purpose in this benchmark's terms: "Enabling only the toolsets that you need can help the LLM with tool choice and reduce the context size."
Playwright puts 44 of its 69 tools behind `--caps`, so about two thirds of its surface is hidden by default.
Both keep the *tool count* variable and the descriptions fixed; Tokenist does the opposite, holding the tool list constant for capability parity and varying the description depth.
That is the correct choice for this experiment - varying the tool list would vary capability and break invariant 1 - but it means F6 as implemented tests the minority form of the guideline.
Whatever Stage 1's rerun finds, the write-up should say that the surveyed practice of progressive disclosure is mostly startup-time surface gating, that Tokenist cannot test it without breaking capability parity, and that the F6 result therefore bounds the description-depth form only.

### 3.7 Practices in the sample that no factor covers

Recorded because the survey turned them up and the factor redesign was the last cheap moment to notice them.
None of these is a recommendation to add a factor; F1-F6 are locked.

- **Definitive empty states.** npm-axi names this as its own principle and returns `0 packages found for "<query>"` in the payload slot rather than an empty array, so an empty result cannot be confused with a parse failure. No Tokenist factor varies empty-result rendering, and the checkers score final state, so this is invisible to the benchmark either way.
- **Truncation disclosure.** Playwright's `Note: 12 static requests not shown, run with "static" option to see them.` and gh-axi's `full_log` path with a grep hint tell the agent what was suppressed and how to get it. Four of five CLIs do this. Tokenist neither truncates nor discloses truncation.
- **Ambient context.** Every AXI CLI ships a `SessionStart` hook and an always-loaded skill of 1,005 to 1,785 tokens. If Tokenist's CLI arm's generated skill document is in that range, then the CLI arm pays a fixed briefing cost comparable to a small MCP schema injection, and `surface_briefing_bytes` is the number that decides whether the transport comparison is fair. Worth checking that the two arms' fixed costs are reported side by side in the exposure report.
- **Machine-readable remedy fields.** quota-axi returns `state.reason` (a code), `state.remedyCommand` (a literal command), and `state.authStatus` alongside human prose, and documents that callers must branch on the codes. Tokenist's F4 on pole renders alternatives as text; a named operation field would be the stronger form.
- **The vendors' own transport claims.** Microsoft's playwright-mcp README argues that CLI invocations "avoid loading large tool schemas and verbose accessibility trees into the model context" and recommends its CLI over its MCP server for coding agents. gh-axi's own benchmark claims 46,462 versus 47,076 input tokens against raw `gh` - under 2 percent - with the entire claimed benefit in success rate (100 versus 86 percent), and its 3.8x claim is against MCP schema injection, not against a response rendering. Both are vendor claims with LLM-judge scoring and should be cited as motivation, never as evidence, but they set the expectation that Tokenist's transport factor will move turns and success more than tokens.

### 3.8 Summary of recommendations

| Factor | Verdict | The change |
|---|---|---|
| F1 Compaction | **adjust** | Drop written-out nulls from the off pole (0 of 4 servers write them) or report their contribution separately; record a third minified-envelope reference so the dose decomposes into envelope-and-nulls versus syntax; report the dose split by list-shaped versus single-record responses. Flag that field selection and truncation, the two levers practice actually ships, are outside F1. |
| F2 Aggregation | **keep** | No pole change. Note that "1 tool per op" is finer-grained than practice (GitHub consolidates ~170 operations into 115 tools). Guard: record whether off-pole lists return totals, and report `alert_summary` and `stock_shortfall` separately from the four decision-making composites, since those two partly measure pagination avoidance. |
| F3 Summaries | **keep** | No pole change; "payload only" is the median (4 of 5). Add a summary-correctness invariant so F3-on omits a field it cannot compute rather than approximating it, matching the suppression discipline three surveyed tools implement independently. |
| F4 Actionable errors | **adjust** | Move "names the offending field and value" into the off pole; leave valid-values, precondition, and named alternative as the on-pole delta. 4 of 5 servers name the offending value in their untuned path, so the current off pole is below practice. Re-measure the dose after the change. Adopt a closed error-kind set and a literal `remedy`/alternative field. |
| F5 Hints | **keep** | No pole change; "none" is attested (2 of 5) and the 1-3 option dose matches the cheap end of practice (10-41 tokens against a 10-330 range). Record hint bytes per run: at small responses a hint block is ~46 percent of the response, so F5-on opposes F1-on and the interaction is otherwise uninterpretable. |
| F6 Progressive disclosure | **adjust** | Narrow the "that is what a real MCP server ships" claim: the operand block is attested, the up-front error catalogue is not (0 of 5). Either move the error catalogue behind `help` in both poles, or keep it and label it as a deliberate exceedance citing this survey. Optionally lean the abstract (currently 16-32 percent of the corpus against 3-20 percent in practice). **Flag** that practice's dominant disclosure mechanism is startup-time surface gating, which Tokenist cannot test without breaking capability parity, so the F6 result bounds the description-depth form only. |
