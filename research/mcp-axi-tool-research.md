# MCP and AXI tool survey: research brief

This document defines a research task to be carried out by a separate agent.
Findings go in `research/mcp-axi-tool-research-results.md`, in the format section 5 specifies.
The links in section 6 are supplied by the author; survey exactly those tools, and note in the results if one is unreachable or undocumented.

## 1. Goal

Tokenist measures the effect of six interface guidelines by rendering the same facts two ways per factor: an "off" pole meant to represent what a typical deployment ships without the guideline, and an "on" pole meant to be a competent implementation of it.
Today both poles are the benchmark designer's guesses, anchored on two hand-picked API examples.
An effect measured against a guessed baseline is an effect against a strawman or a shadow, and nobody can tell which.

The goal of this research is to replace the guesses with measurements:

1. What do real MCP servers actually ship, so the off poles can be set to the measured median of practice and cited.
2. What do well-regarded AXI-style CLI tools actually do, so the on poles reflect shipped conventions rather than our reading of the guideline text.

The consumer of this research is the factor redesign, which adjusts the treatment renderings and re-measures the doses against these findings; the outcome is `research/tooling-realism-assessment.md` and `docs/modules/interface-layer.md` sections 2.1 to 2.6.

## 2. What to examine, per MCP server

For each server in the links list, record:

- **Surface size and disclosure**: how many tools; are they all presented up front or behind search/help; is there any layering of documentation.
- **Description length**: characters per tool description, median and range; do descriptions carry examples, operand documentation, error documentation, or one line.
- **Input schema richness**: are operands typed; are enums declared; are required fields marked; are nested object and array item fields declared or collapsed to opaque objects; is `additionalProperties` constrained.
- **Response style**: is there an envelope (status, metadata, pagination wrapper) or a bare payload; pretty-printed or minified; are null fields written out; are timestamps ISO or epoch; how large is a typical list response (capture one real example and measure it).
- **Pagination convention**: cursor, offset, or none; is a total count or has-more indicator returned; default and maximum page sizes.
- **Error style**: what does a failed call return; code only, code and message, or structured detail; do errors name the offending field, valid values, or a suggested next step; capture one real error verbatim.
- **Guideline presence**: any pre-computed summaries or aggregate fields in responses; any suggested-next-step or hint content anywhere; any composite or workflow operations beyond CRUD, and what they encapsulate.

## 3. What to examine, per AXI-style CLI tool

For each CLI in the links list, record:

- **Output format**: default human format versus machine format; is there a `--format json` or similar; is tabular output the default for lists; how compact is a typical list (capture one real example and measure it).
- **Disclosure**: structure and length of `--help`; is help layered (short usage, subcommand help, man-style depth); how does a user or agent discover operands.
- **Error style**: what a failed invocation prints; is it actionable (names the problem, the field, the fix) or bare; exit code conventions; capture one real error verbatim.
- **Composability**: does it read stdin and write clean stdout; are outputs line-oriented and filter-friendly; any built-in filtering, field selection, or query flags that substitute for external filters.
- **Aggregation**: subcommands that encapsulate multi-step workflows, and what they encapsulate.
- **Hints**: any suggested-next-command output after success or failure.

## 4. Method and rules

- This is a source-and-docs survey, not a live one: clone each repo into a temporary location, read its source, schemas, tests, fixtures, and documentation, and delete the clone when its section is written.
  Do not install, build, or execute anything surveyed.
- Label every finding's provenance: "source" (read from the code that builds the response or schema), "docs" (README or published documentation), or "fixture" (a test's recorded example).
- Capture verbatim evidence: for every tool, at least one example list-shaped response or output and one example error, quoted in the results with the file or URL it came from.
  Where no example exists anywhere, reconstruct one from the response-building code and label it "reconstructed".
- Measure sizes in both bytes and tokens, and state which tokenizer was used for the token counts.
- Name the version, commit, or date of everything surveyed, and the URL.
- **Do not read Tokenist's suite, task, or interface code before forming findings.**
  The survey exists to calibrate our poles against outside reality, and reading our implementation first anchors the survey on the thing it is meant to check.
  After the per-tool findings and the median tables are written, read `docs/modules/interface-layer.md` sections 2.1 to 2.3 and only then write the implications section.

## 5. Output format for the results document

`research/mcp-axi-tool-research-results.md`, in this order:

1. **Per-tool findings**: one section per surveyed tool, following the checklists in sections 2 and 3, with the verbatim captures.
2. **Median tables**: one for MCP servers, one for CLIs, rolling up the measurable properties (description length, schema richness as yes/no counts, response size, envelope presence, error content, pagination style, totals presence).
3. **Implications for Tokenist poles**: for each factor F1 through F6, one short subsection stating what the survey says the off pole should look like, what it says about the on pole, and a concrete recommendation: keep the current rendering, adjust it (say how), or flag that the surveyed practice diverges from both poles.
   Where the sample disagrees internally, say so and give the range rather than forcing a median.

## 6. Links

Supplied by the author. Survey exactly these.

### MCP servers

https://github.com/upstash/context7
https://github.com/github/github-mcp-server
https://github.com/microsoft/playwright-mcp
https://github.com/netdata/netdata/blob/master/src/web/mcp/README.md
https://github.com/microsoft/markitdown/tree/main/packages/markitdown-mcp

### AXI-style CLI tools

https://github.com/kunchenguid/gh-axi
https://github.com/kunchenguid/chrome-devtools-axi
https://github.com/kunchenguid/lavish-axi
https://github.com/kunchenguid/quota-axi
https://github.com/SSBrouhard/npm-axi

