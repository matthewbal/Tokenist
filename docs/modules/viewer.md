# Module: Results Viewer

Phase 6, `viewer/`.
Static site on GitHub Pages that lets anyone browse every published campaign down to raw transcripts.
The credibility play: every claim in the write-up is clickable down to the evidence.

## 1. Architecture

- Pure static: no server, no build step, and no database in the browser. Everything the site reads is plain JSON written by `packages.harness export`: three index files for the list and aggregate pages, and one file per run fetched only when someone drills into it.
- Plain HTML and JS, no bundler and no framework; this is the repo's only JavaScript.
- The sketch here was originally `campaign.sqlite` loaded through sql.js. That was dropped once the campaign files were real: a campaign passes GitHub's 100 MB limit somewhere inside the factorial, and sql.js has to fetch the whole database before it can draw anything, so the first page would wait on tens of megabytes to show four numbers. The sqlite file stays the source of truth and is published beside the JSON for anyone who wants to query it directly. See `viewer/README.md`.

**The bulk-data question, settled 2026-07-30.** Nearly all of a campaign export is `runs/`, one file per run holding that run's whole evidence trail. Stage 1's is 1 GB across 2,160 files; the index files (`overview.json`, `cells.json`, `runs.json`) are about 1 MB together.
Decision: the summaries are committed to the repo, and the run directory, the campaign database, and the report are published as release artifacts per campaign with a manifest naming each one's checksum, because git history is forever and a benchmark that reruns its stages would carry a new gigabyte every time while only ever serving the latest.
Third-party auditability is preserved either way: the release artifact is the same bytes the drill-down reads, and `manifest.json` is committed beside the summaries so the checksums are in git even though the payload is not.
The first release is Stage 1's, and it is the repaired campaign rather than the withdrawn one that preceded it.

## 2. Views (drill-down order)

1. **Campaign index** - list of published campaigns with stage, model, run counts, headline numbers.
2. **Campaign overview** - factor effect plot with confidence intervals, cost/correctness frontier per cell, per-suite panels. Charts follow the dataviz skill conventions used elsewhere.
3. **Cell matrix** - 16 cells x transports: success rate, median imputed cost, call counts; click a cell for its runs.
4. **Run list** - filterable by suite, task shape, outcome, cell; sortable by cost, calls, failures.
5. **Run detail** - the payoff view: full tool-call transcript (call, rendered response exactly as the agent saw it, errors), checker timeline with the first-pass marker, usage breakdown, final-state snapshot diff.

## 3. Notes

- Rendered responses are stored per run, so the viewer shows exactly what a TOON-on or hints-on cell looked like; this doubles as the qualitative gallery for the write-up.
- Everything is shareable by URL (hash-routed to campaign/run/call) since results are public anyway.
- Keep the sqlite files under GitHub's 100 MB limit per campaign; transcripts compress well, and the export step can split large campaigns.
