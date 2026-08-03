/* Tokenist results viewer.
 *
 * A static site over the JSON that `packages.harness export` writes. There is no server and
 * no database in the browser: the three index files carry every list and aggregate, and a
 * run's evidence is one fetch of its own file. Routing is by hash so any view is shareable.
 */

const view = document.getElementById("view");
const crumbs = document.getElementById("crumbs");
const cache = new Map();

const CELL_NAMES = { F000000: "all-off", F111111: "all-on" };
const FACTOR_NAMES = {
  compaction: "F1 compaction", aggregation: "F2 aggregation", summaries: "F3 summaries",
  actionable_errors: "F4 actionable errors", hints: "F5 hints",
  progressive_disclosure: "F6 progressive disclosure",
};

/* ---------- small helpers ---------- */

const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined) continue;
    if (key === "class") node.className = value;
    else if (key === "html") node.innerHTML = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
};

/* replaceChildren stringifies null into a visible "null", so conditional sections are
   filtered out here rather than at every call site. */
const show = (node, ...children) => node.replaceChildren(...children.flat().filter(Boolean));

const pct = (n, d) => (d ? `${Math.round((n / d) * 100)}%` : "-");
const num = (v, digits = 0) => (v === null || v === undefined ? "-" : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }));
const usd = (v) => (v === null || v === undefined ? "-" : `$${Number(v).toFixed(4)}`);
const cellLabel = (cell) => CELL_NAMES[cell] || cell;
const short = (id) => id.slice(0, 10);

async function loadJSON(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(path).then((response) => {
      if (!response.ok) throw new Error(`${path}: ${response.status}`);
      return response.json();
    }));
  }
  return cache.get(path);
}

/* The campaign manifest is the one hand-maintained file: it names what has been published. */
async function manifest() {
  try {
    return await loadJSON("campaigns.json");
  } catch {
    return { campaigns: [{ id: "stage-1", title: "Stage 1 headline screen", path: "data/stage-1" }] };
  }
}

/* ---------- tooltip layer ---------- */

const tooltip = el("div", { class: "tooltip", role: "status" });
document.body.append(tooltip);

function bindTip(node, render) {
  const place = (event) => {
    tooltip.innerHTML = render();
    tooltip.classList.add("on");
    const box = tooltip.getBoundingClientRect();
    const x = Math.min(event.clientX + 14, window.innerWidth - box.width - 8);
    const y = Math.max(event.clientY - box.height - 12, 8);
    tooltip.style.left = `${x}px`;
    tooltip.style.top = `${y}px`;
  };
  node.addEventListener("pointerenter", place);
  node.addEventListener("pointermove", place);
  node.addEventListener("pointerleave", () => tooltip.classList.remove("on"));
}

/* ---------- charts ----------
 * Every chart here answers one question, carries a legend whenever it draws two series, and
 * ships a table beside it so identity is never colour alone. */

const SVG = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs = {}) => {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  }
  return node;
};

function legend(entries) {
  return el("div", { class: "legend" }, entries.map(([name, colour]) =>
    el("span", { class: "key" }, el("span", { class: "swatch", style: `background:${colour}` }), name)));
}

/* Magnitude on a discrete grid, so one hue light to dark rather than a rainbow. */
function heatmap(cells, { rows, cols, value, label, title }) {
  const cellW = 108, cellH = 42, padL = 150, padT = 24;
  const width = padL + cols.length * cellW, height = padT + rows.length * cellH;
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title });
  const steps = ["--seq-050", "--seq-100", "--seq-200", "--seq-300", "--seq-450", "--seq-550", "--seq-700"];

  cols.forEach((col, x) => {
    const text = svgEl("text", { x: padL + x * cellW + cellW / 2, y: padT - 10, "text-anchor": "middle" });
    text.textContent = col;
    svg.append(text);
  });
  rows.forEach((row, y) => {
    const text = svgEl("text", { x: padL - 12, y: padT + y * cellH + cellH / 2 + 4, "text-anchor": "end" });
    text.textContent = row;
    text.classList.add("label");
    svg.append(text);
  });

  rows.forEach((row, y) => cols.forEach((col, x) => {
    const found = cells.find((c) => c.row === row && c.col === col);
    if (!found) return;
    const v = value(found);
    const stepIndex = Math.min(steps.length - 1, Math.max(0, Math.round(v * (steps.length - 1))));
    // A 2px surface gap between fills keeps adjacent cells from reading as one block.
    const rect = svgEl("rect", {
      x: padL + x * cellW + 1, y: padT + y * cellH + 1, width: cellW - 2, height: cellH - 2,
      rx: 6, fill: `var(${steps[stepIndex]})`, stroke: "var(--surface-1)", "stroke-width": 2,
    });
    bindTip(rect, () => label(found));
    svg.append(rect);
    // Direct label on every cell: the grid is small, and it makes the ramp legible without
    // asking anyone to read colour as a number. The high end of the ramp is far from the
    // surface in both modes, so the label flips to the surface colour there.
    const text = svgEl("text", {
      x: padL + x * cellW + cellW / 2, y: padT + y * cellH + cellH / 2 + 5, "text-anchor": "middle",
    });
    text.classList.add(stepIndex >= 3 ? "on-fill" : "on-surface");
    text.textContent = label(found).replace(/<[^>]+>/g, " ").trim().split("\n")[0];
    svg.append(text);
  }));
  return svg;
}

/* Two measures of different scale never share an axis, so cost and correctness are the two
 * dimensions of one scatter rather than two lines on a dual axis. */
function scatter(points, { xLabel, yLabel, series }) {
  const width = 720, height = 340, padL = 62, padB = 46, padT = 34, padR = 124;
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const xMax = Math.max(...xs, 0) * 1.08 || 1;
  const yMin = 0, yMax = 1;
  const px = (x) => padL + (x / xMax) * (width - padL - padR);
  const py = (y) => height - padB - ((y - yMin) / (yMax - yMin)) * (height - padB - padT);
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${yLabel} against ${xLabel}` });

  for (let i = 0; i <= 4; i += 1) {
    const y = py(i / 4);
    svg.append(svgEl("line", { x1: padL, x2: width - padR, y1: y, y2: y, class: "gridline" }));
    const text = svgEl("text", { x: padL - 10, y: y + 4, "text-anchor": "end" });
    text.textContent = `${(i / 4) * 100}%`;
    svg.append(text);
  }
  svg.append(svgEl("line", { x1: padL, x2: width - padR, y1: py(0), y2: py(0), class: "axis" }));
  for (let i = 0; i <= 4; i += 1) {
    const value = (xMax / 4) * i;
    const text = svgEl("text", { x: px(value), y: height - padB + 18, "text-anchor": "middle" });
    text.textContent = num(value, value < 1 ? 3 : 0);
    svg.append(text);
  }
  const xTitle = svgEl("text", { x: (padL + width - padR) / 2, y: height - 8, "text-anchor": "middle" });
  xTitle.textContent = xLabel;
  xTitle.classList.add("axis-title");
  svg.append(xTitle);
  // Above the plot rather than beside the top tick, which it would otherwise sit on top of.
  const yTitle = svgEl("text", { x: padL - 52, y: 14, "text-anchor": "start" });
  yTitle.textContent = yLabel;
  yTitle.classList.add("axis-title");
  svg.append(yTitle);

  // Cells cluster hard when a bundle barely moves the numbers, which is exactly the case
  // worth reading, so labels go in the right gutter on leader lines instead of piling up
  // on top of each other and the dots.
  const ordered = [...points].sort((a, b) => b.y - a.y || a.x - b.x);
  const gutterX = width - padR + 12;
  const spacing = 18;
  const top = Math.max(padT + 6, py(Math.max(...ys)) - ((ordered.length - 1) * spacing) / 2);
  ordered.forEach((point, index) => {
    const cx = px(point.x), cy = py(point.y);
    const ty = top + index * spacing;
    svg.append(svgEl("path", {
      d: `M${cx + 10} ${cy} L${gutterX - 8} ${ty - 4}`,
      stroke: "var(--grid)", "stroke-width": 1, fill: "none",
    }));
    const dot = svgEl("circle", {
      cx, cy, r: 8, fill: series[point.series], stroke: "var(--surface-1)", "stroke-width": 2,
    });
    bindTip(dot, () => point.tip);
    svg.append(dot);
    const text = svgEl("text", { x: gutterX, y: ty, "text-anchor": "start" });
    text.textContent = point.label;
    text.classList.add("label");
    bindTip(text, () => point.tip);
    svg.append(text);
  });
  return svg;
}

/* Magnitude by category: bars from a zero baseline, grouped so the paired contrast is read
 * across a 2px gap rather than across the chart. */
function groupedBars(groups, { series, seriesColours, format = (v) => pct(v, 1) }) {
  const barH = 20, gap = 2, groupGap = 18, padL = 168, padR = 64, padT = 6;
  const height = padT + groups.length * (series.length * barH + gap * (series.length - 1) + groupGap);
  const width = 720;
  const px = (v) => padL + v * (width - padL - padR);
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Pass rate by group" });

  for (let i = 0; i <= 4; i += 1) {
    const x = px(i / 4);
    svg.append(svgEl("line", { x1: x, x2: x, y1: padT, y2: height - 22, class: "gridline" }));
    const text = svgEl("text", { x, y: height - 6, "text-anchor": "middle" });
    text.textContent = `${(i / 4) * 100}%`;
    svg.append(text);
  }

  let y = padT;
  groups.forEach((group) => {
    const label = svgEl("text", { x: padL - 12, y: y + (series.length * barH) / 2 + 4, "text-anchor": "end" });
    label.textContent = group.name;
    label.classList.add("label");
    svg.append(label);
    series.forEach((name, index) => {
      const value = group.values[name] ?? 0;
      const top = y + index * (barH + gap);
      const rect = svgEl("rect", {
        x: padL, y: top, width: Math.max(px(value) - padL, 2), height: barH,
        // Rounded data-end only, anchored to the baseline.
        rx: 4, fill: seriesColours[name], stroke: "var(--surface-1)", "stroke-width": 2,
      });
      bindTip(rect, () => `<div class="t-title">${group.name}</div>${name}: ${format(value)}${group.detail ? `<br>${group.detail[name] ?? ""}` : ""}`);
      svg.append(rect);
      const text = svgEl("text", { x: px(value) + 8, y: top + barH / 2 + 4 });
      text.textContent = format(value);
      svg.append(text);
    });
    y += series.length * barH + gap * (series.length - 1) + groupGap;
  });
  return svg;
}

function table(headers, rows) {
  return el("div", { class: "card", style: "padding:0;overflow:auto" },
    el("table", {},
      el("thead", {}, el("tr", {}, headers.map((h) =>
        el("th", { class: typeof h === "object" && h.num ? "num" : "" }, typeof h === "object" ? h.name : h)))),
      el("tbody", {}, rows.map((cells) =>
        el("tr", {}, cells.map((cell) =>
          el("td", { class: cell && cell.num ? "num" : "" }, cell && cell.node ? cell.node : (cell && cell.value !== undefined ? cell.value : cell))))))));
}

/* ---------- views ---------- */

function setCrumbs(parts) {
  crumbs.innerHTML = "";
  parts.forEach((part) => crumbs.append(el("span", {}, part.href ? el("a", { href: part.href }, part.name) : part.name)));
}

async function renderIndex() {
  const { campaigns } = await manifest();
  setCrumbs([{ name: "Campaigns" }]);
  const cards = await Promise.all(campaigns.map(async (campaign) => {
    let overview = null;
    try { overview = await loadJSON(`${campaign.path}/overview.json`); } catch { /* not published yet */ }
    const counts = overview ? overview.counts : {};
    const finished = counts.finished || 0;
    return el("a", { class: "card", href: `#/c/${campaign.id}`, style: "text-decoration:none;color:inherit;display:block" },
      el("h3", {}, campaign.title),
      el("div", { class: "muted", style: "font-size:13px" },
        overview ? `${overview.meta.stage || "?"} · ${overview.total} runs · ${finished} finished · ${overview.suites.join(", ")}`
                 : "not published yet"));
  }));
  show(view,
    el("h1", {}, "Published campaigns"),
    el("p", { class: "sub" }, "Every claim on this site is clickable down to the transcript that produced it."),
    el("div", { class: "grid cols-2" }, cards));
}

async function renderCampaign(id) {
  const { campaigns } = await manifest();
  const campaign = campaigns.find((c) => c.id === id);
  if (!campaign) return renderMissing(`No campaign "${id}" in campaigns.json`);
  const [overview, cells, runs] = await Promise.all([
    loadJSON(`${campaign.path}/overview.json`),
    loadJSON(`${campaign.path}/cells.json`),
    loadJSON(`${campaign.path}/runs.json`),
  ]);
  setCrumbs([{ name: "Campaigns", href: "#/" }, { name: campaign.title }]);

  const finished = runs.filter((r) => r.status === "finished");
  const passed = finished.filter((r) => r.checker_passed).length;
  const cost = runs.reduce((total, run) => total + (run.imputed_cost_usd || 0), 0);
  const transports = overview.transports;
  const cellIds = overview.cells;
  const seriesColours = { [cellIds[0]]: "var(--series-1)", [cellIds[1]]: "var(--series-2)" };

  const tiles = el("div", { class: "grid cols-4" },
    tile("Runs", overview.total, `${finished.length} finished`),
    tile("Checker passed", pct(passed, finished.length), `${passed} of ${finished.length} finished runs`),
    tile("Imputed cost", `$${cost.toFixed(2)}`, `about ${usd(cost / (runs.length || 1))} a run`),
    tile("Unparsed usage", overview.usage_unparsed, overview.usage_unparsed ? "excluded from cost" : "every run has real token counts"));

  const matrixCells = cells.map((row) => ({
    row: `${cellLabel(row.cell)} · ${row.cell}`, col: row.transport, ...row,
  }));
  const matrix = heatmap(matrixCells, {
    rows: [...new Set(matrixCells.map((c) => c.row))],
    cols: transports,
    value: (c) => (c.finished ? c.passed / c.finished : 0),
    label: (c) => `${pct(c.passed, c.finished)}`,
    title: "Pass rate by cell and transport",
  });
  const matrixTip = cells.map((row) => [
    cellLabel(row.cell), row.transport,
    { num: true, value: row.runs }, { num: true, value: `${row.passed}/${row.finished}` },
    { num: true, value: pct(row.passed, row.finished) },
    { num: true, value: num(row.mean_context_tokens) },
    { num: true, value: num(row.mean_tool_calls, 1) },
    { num: true, value: usd(row.mean_imputed_cost_usd) },
    { node: el("a", { href: `#/c/${id}/runs?cell=${row.cell}&transport=${row.transport}` }, "runs") },
  ]);

  const points = cells.filter((row) => row.finished).map((row) => ({
    x: row.mean_imputed_cost_usd || 0,
    y: row.finished ? row.passed / row.finished : 0,
    series: row.cell,
    label: `${cellLabel(row.cell)} · ${row.transport}`,
    tip: `<div class="t-title">${cellLabel(row.cell)} · ${row.transport}</div>`
       + `pass ${pct(row.passed, row.finished)}<br>imputed ${usd(row.mean_imputed_cost_usd)} a run<br>`
       + `${num(row.mean_context_tokens)} context tokens`,
  }));

  const suiteGroups = overview.suites.map((suite) => {
    const values = {}; const detail = {};
    cellIds.forEach((cell) => {
      const row = overview.by_suite.find((s) => s.suite === suite && s.cell === cell);
      values[cell] = row && row.runs ? row.passed / row.runs : 0;
      detail[cell] = row ? `${row.passed} of ${row.runs} runs` : "no runs";
    });
    return { name: suite, values, detail };
  });

  const shapeGroups = (overview.shapes || []).map((shape) => {
    const values = {}; const detail = {};
    cellIds.forEach((cell) => {
      const row = (overview.by_shape || []).find((s) => s.shape === shape && s.cell === cell);
      values[cell] = row && row.runs ? row.passed / row.runs : 0;
      detail[cell] = row ? `${row.passed} of ${row.runs} runs` : "no runs";
    });
    return { name: shape, values, detail };
  });

  show(view,
    el("h1", {}, campaign.title),
    el("p", { class: "sub" },
      `${overview.meta.stage || "?"} · ${overview.models.join(", ")} · ${overview.suites.length} ${overview.suites.length === 1 ? "suite" : "suites"} · `,
      el("a", { href: `#/c/${id}/runs` }, "browse all runs")),
    tiles,
    el("h2", {}, "Pass rate by cell and transport"),
    el("div", { class: "card" }, matrix),
    table(["cell", "transport", { name: "runs", num: true }, { name: "passed", num: true },
           { name: "pass rate", num: true }, { name: "mean context tokens", num: true },
           { name: "mean calls", num: true }, { name: "mean imputed", num: true }, ""], matrixTip),
    el("h2", {}, "Cost against correctness"),
    el("p", { class: "muted", style: "font-size:13px;margin-top:-4px" },
      "Each point is one cell on one transport. Cost is imputed per run; correctness is the checker pass rate."),
    el("div", { class: "card" },
      legend(cellIds.map((cell) => [`${cellLabel(cell)} (${cell})`, seriesColours[cell]])),
      scatter(points, { xLabel: "mean imputed cost per run (USD)", yLabel: "pass rate", series: seriesColours })),
    el("h2", {}, "Pass rate by suite"),
    el("div", { class: "card" },
      legend(cellIds.map((cell) => [`${cellLabel(cell)} (${cell})`, seriesColours[cell]])),
      groupedBars(suiteGroups, { series: cellIds, seriesColours })),
    shapeGroups.length ? el("h2", {}, "Pass rate by task shape") : null,
    shapeGroups.length ? el("p", { class: "muted", style: "font-size:13px;margin-top:-4px" },
      "Shapes do not share a baseline. A shape whose bundle-off bar is already near 100% has no "
      + "room left for the interface to help, so a flat pair there is a ceiling, not a null result.") : null,
    shapeGroups.length ? el("div", { class: "card" },
      legend(cellIds.map((cell) => [`${cellLabel(cell)} (${cell})`, seriesColours[cell]])),
      groupedBars(shapeGroups, { series: cellIds, seriesColours })) : null,
    el("h2", {}, "Campaign provenance"),
    el("div", { class: "card" }, provenance(overview.meta)));
}

function tile(label, value, note) {
  return el("div", { class: "card tile" },
    el("div", { class: "label" }, label), el("div", { class: "value" }, String(value)),
    note ? el("div", { class: "note" }, note) : null);
}

function provenance(meta) {
  const list = el("dl", { class: "kv" });
  const order = ["stage", "design_matrix", "design_matrix_sha256", "interface_code_sha256",
                 "generator_versions", "knowledge_probe_status", "pricing_snapshot"];
  order.filter((key) => meta[key]).forEach((key) => {
    list.append(el("dt", {}, key), el("dd", {}, el("code", {}, meta[key])));
  });
  return list;
}

async function renderRuns(id, query) {
  const { campaigns } = await manifest();
  const campaign = campaigns.find((c) => c.id === id);
  if (!campaign) return renderMissing(`No campaign "${id}"`);
  const [runs, overview] = await Promise.all([
    loadJSON(`${campaign.path}/runs.json`),
    loadJSON(`${campaign.path}/overview.json`),
  ]);
  setCrumbs([{ name: "Campaigns", href: "#/" }, { name: campaign.title, href: `#/c/${id}` }, { name: "Runs" }]);

  const state = {
    suite: query.get("suite") || "", cell: query.get("cell") || "", transport: query.get("transport") || "",
    shape: query.get("shape") || "", outcome: query.get("outcome") || "",
    task: query.get("task") || "", sort: query.get("sort") || "task",
  };

  const controls = el("div", { class: "controls" });
  const picker = (name, label, options) => {
    const select = el("select", { "aria-label": label });
    select.append(el("option", { value: "" }, label));
    options.forEach((option) => {
      const node = el("option", { value: option }, option);
      if (state[name] === option) node.setAttribute("selected", "selected");
      select.append(node);
    });
    select.addEventListener("change", () => { state[name] = select.value; apply(); });
    return select;
  };
  const search = el("input", { type: "search", placeholder: "filter by task", value: state.task });
  search.addEventListener("input", () => { state.task = search.value; apply(); });
  const sorter = picker("sort", "sort by task", ["task", "cost", "context tokens", "calls", "wall seconds"]);
  controls.append(
    picker("suite", "all suites", overview.suites),
    picker("shape", "all task shapes", overview.shapes || []),
    picker("cell", "all cells", overview.cells),
    picker("transport", "all transports", overview.transports),
    picker("outcome", "all outcomes", ["passed", "failed checker", "timedOut", "failed"]),
    search, sorter);

  const body = el("div", {});
  const apply = () => {
    let rows = runs.filter((run) =>
      (!state.suite || run.suite === state.suite)
      && (!state.cell || run.cell === state.cell)
      && (!state.transport || run.transport === state.transport)
      && (!state.shape || run.shape === state.shape)
      && (!state.task || run.task.includes(state.task))
      && (!state.outcome
        || (state.outcome === "passed" && run.checker_passed === 1)
        || (state.outcome === "failed checker" && run.status === "finished" && !run.checker_passed)
        || (state.outcome === run.status)));
    const key = {
      task: (r) => r.task, cost: (r) => -(r.imputed_cost_usd || 0),
      "context tokens": (r) => -(r.context_tokens || 0), calls: (r) => -(r.tool_calls || 0),
      "wall seconds": (r) => -(r.wall_seconds || 0),
    }[state.sort];
    rows = [...rows].sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0));
    show(body,
      el("p", { class: "muted", style: "font-size:13px" }, `${rows.length} of ${runs.length} runs`),
      table(["task", "suite", "shape", "cell", "transport", "outcome",
             { name: "calls", num: true }, { name: "context tokens", num: true },
             { name: "first pass", num: true }, { name: "imputed", num: true }, ""],
        rows.map((run) => [
          run.task, run.suite, run.shape || "-", cellLabel(run.cell), run.transport,
          { node: outcomePill(run) },
          { num: true, value: num(run.tool_calls) },
          { num: true, value: num(run.context_tokens) },
          { num: true, value: run.first_pass_tokens === null ? "-" : num(run.first_pass_tokens) },
          { num: true, value: usd(run.imputed_cost_usd) },
          { node: el("a", { href: `#/c/${id}/run/${run.run_id}` }, "open") },
        ])));
  };
  apply();
  show(view,el("h1", {}, "Runs"), controls, body);
}

function outcomePill(run) {
  if (run.status !== "finished") return el("span", { class: "pill fail" }, run.status);
  return run.checker_passed
    ? el("span", { class: "pill pass" }, "passed")
    : el("span", { class: "pill warn" }, "not solved");
}

async function renderRun(id, runId) {
  const { campaigns } = await manifest();
  const campaign = campaigns.find((c) => c.id === id);
  if (!campaign) return renderMissing(`No campaign "${id}"`);
  const detail = await loadJSON(`${campaign.path}/runs/${runId}.json`);
  const run = detail.run;
  setCrumbs([{ name: "Campaigns", href: "#/" }, { name: campaign.title, href: `#/c/${id}` },
             { name: "Runs", href: `#/c/${id}/runs` }, { name: short(runId) }]);

  const firstPass = run.first_pass_call_index;
  const factors = run.factors || {};
  const factorList = el("div", { class: "legend" }, Object.entries(FACTOR_NAMES).map(([key, name]) =>
    el("span", { class: `pill ${factors[key] ? "pass" : ""}` }, `${name}: ${factors[key] ? "on" : "off"}`)));

  const calls = detail.events.map((event) => {
    const { call, result } = event;
    const passedHere = event.checker_passed === true;
    return el("details", { class: `call${passedHere ? " first-pass" : ""}` },
      el("summary", {},
        el("span", { class: "seq" }, `#${event.sequence}`),
        el("span", { class: "op" }, call.operation),
        el("span", { class: "muted", style: "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" },
          JSON.stringify(call.arguments)),
        result.ok ? el("span", { class: "pill pass" }, "ok") : el("span", { class: "pill fail" }, "error"),
        event.checker_passed === true ? el("span", { class: "pill pass" }, "checker passed here") : null),
      el("div", { class: "body" },
        el("h3", {}, "Arguments"),
        el("pre", { class: "block" }, JSON.stringify(call.arguments, null, 2)),
        el("h3", {}, "Response, exactly as the agent saw it"),
        el("pre", { class: "block" }, JSON.stringify(result.error ?? result.data, null, 2))));
  });

  const usage = detail.usage || {};
  show(view,
    el("h1", {}, run.task),
    el("p", { class: "sub" },
      `${run.suite} · ${run.shape || "shape not recorded"} · seed ${run.seed} · ${cellLabel(run.cell)} · ${run.transport} · ${run.model}`),
    run.status !== "finished"
      ? el("div", { class: "notice" }, `This run ended as ${run.status}. ${run.last_error || ""}`)
      : null,
    el("div", { class: "grid cols-4" },
      tile("Outcome", run.checker_passed ? "passed" : "not solved",
        firstPass === 0 ? "correct before spending anything" : firstPass ? `first passed at call ${firstPass}` : "never passed"),
      tile("Context tokens", num(run.context_tokens), `${num(run.tool_calls)} model tool calls`),
      tile("First-pass tokens", run.first_pass_tokens === null ? "-" : num(run.first_pass_tokens), "billed context to first correct state"),
      tile("Imputed cost", usd(usage.imputed_cost_usd), usage.usage_parsed ? usage.pricing_label : "usage not parsed")),
    el("h2", {}, "Task prompt"),
    el("div", { class: "card" }, el("pre", { class: "block", style: "margin:0" }, run.prompt)),
    el("h2", {}, "Interface cell"),
    el("div", { class: "card" }, factorList),
    el("h2", {}, `Tool calls (${detail.events.length})`),
    calls.length ? el("div", {}, calls) : el("p", { class: "muted" }, "This run made no interface calls."),
    el("h2", {}, "Usage"),
    el("div", { class: "card" }, el("dl", { class: "kv" },
      ["input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "turns"]
        .flatMap((key) => [el("dt", {}, key), el("dd", {}, num(usage[key]))]))),
    el("h2", {}, "Raw transcript"),
    el("p", { class: "muted", style: "font-size:13px;margin-top:-4px" },
      "The stream exactly as Claude Code emitted it, including stderr."),
    el("div", { class: "card", style: "padding:0" },
      el("pre", { class: "block", style: "margin:0;border:none;max-height:600px" },
        detail.transcript ? detail.transcript.content : "no transcript stored")),
    el("h2", {}, "Final database state"),
    el("div", { class: "card", style: "padding:0" },
      el("pre", { class: "block", style: "margin:0;border:none" }, detail.final_snapshot || "no snapshot stored")));
}

function renderMissing(message) {
  setCrumbs([{ name: "Campaigns", href: "#/" }]);
  show(view,el("h1", {}, "Not found"), el("p", { class: "muted" }, message));
}

/* ---------- routing ---------- */

async function route() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, search] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  const query = new URLSearchParams(search || "");
  try {
    if (parts[0] !== "c") return await renderIndex();
    if (parts[2] === "run") return await renderRun(parts[1], parts[3]);
    if (parts[2] === "runs") return await renderRuns(parts[1], query);
    return await renderCampaign(parts[1]);
  } catch (error) {
    renderMissing(String(error && error.message ? error.message : error));
  }
}

document.getElementById("theme").addEventListener("click", () => {
  const now = document.documentElement.getAttribute("data-theme");
  const next = now === "dark" ? "light" : now === "light" ? "" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("tokenist-theme", next);
});
document.documentElement.setAttribute("data-theme", localStorage.getItem("tokenist-theme") || "");

window.addEventListener("hashchange", route);
route();
