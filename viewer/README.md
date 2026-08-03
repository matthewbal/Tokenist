# Results viewer

Phase 6. A static site over the JSON that `packages.harness export` writes, published as-is.
No server, no build step, no bundler, and no database in the browser.

## Running it

```bash
uv run python -m packages.harness export --campaign <campaign.sqlite> --directory viewer/data/<id>
cd viewer && python3 -m http.server 8777      # then open http://localhost:8777/
```

Add the campaign to `campaigns.json` under the same `id`, and it appears on the index.

## Why plain JSON rather than sql.js

The module doc sketched loading `campaign.sqlite` in the browser through sql.js.
Two things ruled against it once the campaign files were real.
A campaign passes GitHub's 100 MB limit somewhere inside the factorial, and sql.js has to fetch the whole database before it can render anything, so the first page would wait on tens of megabytes to draw four numbers.
Exporting one file per run instead means the index pages load a few hundred kilobytes and a run's evidence is a single fetch of its own file, which is both faster and simpler than a WASM database that has to be kept in step with the schema.
The sqlite file stays the source of truth and is published beside the JSON for anyone who wants to query it directly.

## What is committed and what is not

`viewer/data/` is generated, so it is ignored by default and a published campaign is un-ignored by name.
Publishing one is a deliberate act rather than a side effect of running an export.

For `stage-1` the three index files and `manifest.json` are committed, about 1 MB, which is everything the campaign, cell, and run-list pages need.
`runs/` is not: 2,160 run files come to 1 GB, and re-running the stage would carry another one, so it ships as the campaign's release artifact instead.
Drill-down into a single run therefore needs that artifact unpacked here first:

```bash
tar -xzf stage-1-runs.tar.gz -C viewer/data/stage-1/
```

`manifest.json` names each asset with its sha256, so a downloaded copy can be checked against the one that was published.

## Colour

Charts follow the dataviz skill's reference palette.
The two categorical slots and both surfaces were run through its validator in light and dark before anything was drawn; every check passes on the all-pairs list.
Dark mode is a selected set of steps for the dark surface, not an inverted light one.
