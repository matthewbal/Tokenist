"""Deterministic response, summary, error, and hint rendering."""

import json
from typing import Any

from toon_format import decode as decode_toon
from toon_format import encode as encode_toon

from packages.interface.tokens import approx_tokens
from spec.errors import OFF_POLE_KEYS, ON_POLE_KEYS, kind_of, renderable_details
from spec.factors import InterfaceModel
from spec.operations import OperationError, OperationResult
from spec.surface import OperationSpec


# The off condition is the median of what MCP servers measurably ship (1.5a): a status envelope
# with pagination beside the payload rather than inside it, minified, with absent fields omitted.
#
# It used to be pretty-printed at two spaces with nulls written out, calibrated against a Zendesk
# ticket list and a PagerDuty incidents response as a *human* would see them. The survey killed
# that: 0 of 2 JSON-emitting servers pretty-print at the tool boundary and 0 of 4 write nulls out,
# and those two components were worth roughly 1.55x to 1.61x of a measured 1.94x to 2.47x dose.
# So most of the old F1 contrast was a strawman. The envelope itself is attested (3 of 5 servers,
# 15 to 45 percent of a small list) and stays.
#
# The verbose form is kept as a measurement anchor only, never sent, so the dose decomposes into
# an envelope-and-nulls term and a syntax term instead of being quoted as one number.
API_VERSION = "2024-10-01"
_PAGINATION_KEYS = ("next_cursor", "total_count")


def _without_nulls(value: Any) -> Any:
    """Drop null-valued keys. An absent field and a null field are the same fact."""
    if isinstance(value, dict):
        return {key: _without_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_without_nulls(item) for item in value]
    return value


def _envelope(value: Any) -> dict[str, Any]:
    """The verbose rendering: an envelope around the payload, pagination lifted beside it."""
    body = value.get("result") if isinstance(value, dict) and "result" in value else value
    annotations = {key: item for key, item in value.items() if key != "result"} if isinstance(value, dict) and "result" in value else {}
    failed = isinstance(body, dict) and isinstance(body.get("error"), dict)
    pagination = None
    if isinstance(body, dict) and any(key in body for key in _PAGINATION_KEYS):
        pagination = {key: body.get(key) for key in _PAGINATION_KEYS}
        body = {key: item for key, item in body.items() if key not in _PAGINATION_KEYS}
    return {"api_version": API_VERSION, "status": "error" if failed else "ok",
            "data": None if failed else body, "error": body["error"] if failed else None,
            "pagination": pagination, **annotations}


def _tabulated(value: Any) -> Any:
    """Give every uniform-ish list of records one column set, so it can be tabulated.

    Dropping nulls and encoding tabularly pull against each other: a stock page where some rows
    have no replacement product loses row uniformity the moment the nulls go, and the tabular
    encoder then falls back to JSON on exactly the widest response in the corpus. Measured on
    inventory, that cost the whole treatment: `get_stock` rendered at 1.01x.

    A projected table with blank cells is what practice ships (four of five surveyed CLIs print a
    header-declared table over a fixed field set), and an absent field and a null field are the
    same fact by the parity rule this layer is already built on, so restoring the union of columns
    states nothing new. The round-trip check below is what holds that: it compares the decoded
    value with nulls dropped against the trimmed original.
    """
    if isinstance(value, dict):
        return {key: _tabulated(item) for key, item in value.items()}
    if isinstance(value, list):
        rows = [_tabulated(item) for item in value]
        if len(rows) > 1 and all(isinstance(row, dict) for row in rows):
            columns = sorted({key for row in rows for key in row})
            if any(set(row) != set(columns) for row in rows):
                return [{key: row.get(key) for key in columns} for row in rows]
        return rows
    return value


def encode_compact(value: Any) -> tuple[str, bool]:
    """The on condition, and whether it used TOON.

    Nulls and the envelope go first, then TOON is taken whenever it decodes back to exactly the
    same facts and is smaller.  Gating TOON on a top-level uniform array missed the common
    enterprise shape, a record with a uniform array nested inside it, which is where the tabular
    saving is largest.
    """
    trimmed = _without_nulls(value)
    minified = json.dumps(trimmed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        tabular = encode_toon(_tabulated(trimmed))
        lossless = _without_nulls(decode_toon(tabular)) == trimmed
    except Exception:  # noqa: BLE001 - a third-party encoder must never fail a run
        return minified, False
    smaller = len(tabular.encode("utf-8")) < len(minified.encode("utf-8"))
    return (tabular, True) if lossless and smaller else (minified, False)


def encode_verbose(value: Any) -> str:
    """The pole the first repair shipped: pretty-printed, nulls written out, envelope kept.

    Attested nowhere in the survey, so it is not a pole any more. It is rendered anyway, per
    response, so the report can say how much of the old dose was pretty-printing.
    """
    return json.dumps(_envelope(value), sort_keys=True, indent=2, ensure_ascii=False)


def encode_envelope(value: Any) -> str:
    """The off pole: minified, envelope kept, absent fields omitted. The surveyed median."""
    return json.dumps(_without_nulls(_envelope(value)), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def encode_value(value: Any, compact: bool) -> str:
    return encode_compact(value)[0] if compact else encode_envelope(value)


def is_list_shaped(value: Any, minimum: int = 2) -> bool:
    """Whether a response carries a list of records, which is where compaction can pay.

    The survey's clearest quantitative finding: rendering treatments are near-inert on a single
    record and grow with row count, because envelopes, headers, and hint blocks are fixed costs.
    So the dose is reported split by this, and an F1 null on the single-record half means nothing.
    """
    if isinstance(value, dict):
        return any(is_list_shaped(item, minimum) for item in value.values())
    if isinstance(value, list):
        return len(value) >= minimum or any(is_list_shaped(item, minimum) for item in value)
    return False


def parse_rendered(text: str) -> Any:
    """Losslessly decode raw JSON or standards-based TOON output."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return decode_toon(text)


def extract_facts(text: str) -> Any:
    """Extract only engine facts, excluding treatment annotations and presentation.

    Both renderings are normalised to the same shape before comparison, because the parity
    claim is that every cell states the same facts, not that every cell writes them the same
    way. A null field and an absent field are the same fact, so nulls go on both sides.
    """
    document = parse_rendered(text)
    if isinstance(document, dict) and document.get("api_version") == API_VERSION:
        pagination = document.get("pagination") or {}
        body = document.get("error") and {"error": document["error"]}
        if body is None:
            body = document.get("data")
        document = {**body, **pagination} if isinstance(body, dict) else body
    fact = document.get("result") if isinstance(document, dict) and "result" in document else document
    if isinstance(fact, dict) and isinstance(fact.get("error"), dict):
        error = fact["error"]
        return {"error": {key: error[key] for key in ("code", "message") if key in error}}
    return _without_nulls(fact)


def help_index(model: InterfaceModel) -> list[dict[str, str]]:
    """The progressive-disclosure index: the suite's topics, and how to reach an operation."""
    index = [{"name": node.name, "summary": node.summary} for node in model.help_tree]
    if model.documentation:
        index.append({"name": "<operation>",
                      "summary": "Any operation name is a topic and returns its full entry: "
                                 "operands, an example call, and the errors it can return."})
    return index


def help_topic(model: InterfaceModel, topic: str) -> dict[str, Any] | None:
    """A help node with its children, or one operation's full entry.

    The entry is what the F6-off cell carries in the operation's description, so drilling down
    recovers exactly what the collapsed surface deferred.
    """
    pending = list(model.help_tree)
    while pending:
        node = pending.pop(0)
        if node.name == topic:
            return node.model_dump()
        pending.extend(node.children)
    if topic in model.documentation:
        return {"name": topic, "documentation": model.documentation[topic]}
    return None


def _resolve(data: Any, path: str) -> tuple[Any, bool]:
    """The value at a path, and whether the path was there at all.

    Absent and empty are different facts (1.5d): a page that returned no rows supports a count
    of zero, and a payload with no such field supports nothing.
    """
    value = data
    for component in path.strip("$.").split(".") if path.strip("$.") else ():
        if not isinstance(value, dict) or component not in value:
            return None, False
        value = value[component]
    return value, value is not None


def _path_values(data: Any, path: str) -> list[Any]:
    value, present = _resolve(data, path)
    # A path the payload does not carry has nothing to summarise. Returning a one-element list
    # of None made a failed `notify` report "notifications sent: 1", which is a summary of a
    # fact that is not there.
    if not present:
        return []
    return value if isinstance(value, list) else [value]


def _rows(data: Any, path: str) -> tuple[list[dict[str, Any]], str]:
    """The list a per-row rule reads and the field it reads from each of its rows."""
    head, _, leaf = path.rpartition(".")
    container = data
    for component in head.strip("$.").split(".") if head.strip("$.") else ():
        container = container.get(component) if isinstance(container, dict) else None
    rows = container if isinstance(container, list) else []
    return [row for row in rows if isinstance(row, dict)], leaf


def _numbers(values: list[Any]) -> list[float]:
    return [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]


def _page_incomplete(data: Any) -> bool:
    """Whether more rows exist than this response returned.

    Any rollup over the rows on screen that claims to be about the whole result set is then a
    claim the payload cannot support, which is exactly what 1.5d forbids.
    """
    if not isinstance(data, dict):
        return False
    items, total = data.get("items"), data.get("total_count")
    if not isinstance(items, list) or not isinstance(total, int):
        return False
    offset = data.get("offset")
    return total > (offset if isinstance(offset, int) else 0) + len(items)


def _present(data: Any, path: str) -> bool:
    """Whether the payload carries what a rule reads, in either of the two path forms.

    A per-row rule's path is "<list path>.<field>", which does not resolve as a path at all;
    what has to exist for it is the list, since a row missing the field is a row the rollup
    legitimately skips.
    """
    if _resolve(data, path)[1]:
        return True
    head, _, _leaf = path.rpartition(".")
    container, present = _resolve(data, head) if head else (None, False)
    return present and isinstance(container, list)


def _uncomputable(data: Any, rule) -> bool:
    """Whether the facts this response carries cannot support the rule's claim (1.5d).

    Three cases: the path is not in the payload at all; the rollup is over a page that does not
    cover the result set while claiming to be about the result set; and the denominator of a
    proportion is unknown. In each the field is omitted, never approximated. `remaining` is the
    rule *about* the incompleteness, so a short page is its subject rather than its defeat.
    """
    if rule.aggregation == "remaining":
        return False
    if not _present(data, rule.path):
        return True
    if rule.scope == "response" and (rule.path == "items" or rule.path.startswith("items.")):
        return _page_incomplete(data)
    if rule.aggregation in ("percentage", "mean"):
        rows, leaf = _rows(data, rule.path)
        kept = [row for row in rows if not (rule.unless_path and row.get(rule.unless_path))]
        source = _numbers([row.get(leaf) for row in kept]) if rule.aggregation == "mean" else _path_values(data, rule.path)
        return not source
    return False


def summaries(data: Any, operation: OperationSpec) -> dict[str, Any]:
    return summary_fields(data, operation)[0]


def summary_fields(data: Any, operation: OperationSpec) -> tuple[dict[str, Any], list[str]]:
    """The rollups this response supports, and the labels the invariant suppressed."""
    output: dict[str, Any] = {}
    suppressed: list[str] = []
    for rule in operation.summary_rules:
        if _uncomputable(data, rule):
            suppressed.append(rule.label)
            continue
        values = _path_values(data, rule.path)
        rows, leaf = _rows(data, rule.path)
        kept = [row for row in rows if not (rule.unless_path and row.get(rule.unless_path))]
        if rule.aggregation == "value":
            output[rule.label] = values[0] if len(values) == 1 else values
        elif rule.aggregation == "count":
            output[rule.label] = len(values)
        elif rule.aggregation == "sum":
            output[rule.label] = sum(_numbers(values))
        elif rule.aggregation == "percentage":
            output[rule.label] = 100 * sum(bool(value) for value in values) / len(values) if values else 0
        elif rule.aggregation == "mean":
            numbers = _numbers([row.get(leaf) for row in kept])
            output[rule.label] = round(sum(numbers) / len(numbers), 1) if numbers else 0
        elif rule.aggregation == "max":
            ranked = sorted(((row.get(leaf), row.get(rule.key_path)) for row in kept
                             if isinstance(row.get(leaf), (int, float))), key=lambda item: (-item[0], str(item[1])))
            # A superlative over no rows has no answer, and `None` is an answer-shaped absence.
            if not ranked:
                suppressed.append(rule.label)
                continue
            output[rule.label] = {"value": ranked[0][0], "of": ranked[0][1]}
        elif rule.aggregation == "tally":
            source = [row.get(leaf) for row in kept] if rows else values
            tally: dict[str, int] = {}
            for value in source:
                key = str(value)
                tally[key] = tally.get(key, 0) + 1
            output[rule.label] = tally
        elif rule.aggregation == "keyed":
            output[rule.label] = {str(row.get(rule.key_path)): row.get(leaf) for row in kept[:rule.limit]}
            if len(kept) > rule.limit:
                output[rule.label + " (not shown)"] = len(kept) - rule.limit
        elif rule.aggregation == "flagged":
            # Rows whose value fell below the value they are measured against, worst first, so
            # a long page reports the rows that need acting on rather than its own length.
            breaches = [(row.get(rule.against_path) - row.get(leaf), row) for row in kept
                        if isinstance(row.get(leaf), (int, float)) and isinstance(row.get(rule.against_path), (int, float))
                        and row.get(leaf) < row.get(rule.against_path)]
            breaches.sort(key=lambda item: (-item[0], str(item[1].get(rule.key_path))))
            output[rule.label] = {"count": len(breaches),
                                  "worst": {str(row.get(rule.key_path)): row.get(leaf)
                                            for _, row in breaches[:rule.limit]}}
        elif rule.aggregation == "remaining":
            # What is left to page through, which is the fact that decides whether to page at
            # all. The payload states where the page starts; this states how far it is from
            # the end, which every caller otherwise works out by hand.
            page = data if isinstance(data, dict) else {}
            items = page.get("items") if isinstance(page.get("items"), list) else []
            total, offset = page.get("total_count"), page.get("offset")
            if not (isinstance(total, int) and isinstance(offset, int)):
                suppressed.append(rule.label)
                continue
            left = max(0, total - offset - len(items))
            output[rule.label] = {"rows": left,
                                  "pages": -(-left // len(items)) if items and left else 0}
    return output, suppressed


def render_error(error: OperationError, actionable: bool, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """The error as the cell states it, at the two poles the survey measured.

    Off pole (1.5b): code, message, and the offending field and its value. Four of five surveyed
    MCP servers ship that much in their untuned error path, so a bare code plus message was below
    practice and made most of F4's dose a strawman. The offending value comes from the call's own
    arguments, which is mechanical and suite-generic.

    On pole (1.2): the enumerated valid values, the precondition, a named alternative operation,
    and the diagnosis details - the state that violated the constraint. Prescriptions never
    render, in either pole, because they compute the resolution the task exists to ask for.
    """
    result: dict[str, Any] = {"code": error.code, "message": error.message}
    if error.field:
        result["field"] = error.field
        offending = (arguments or {}).get(error.field)
        if offending is not None and not isinstance(offending, (dict, list, tuple)):
            result["offending_value"] = offending
    if actionable:
        result["kind"] = kind_of(error.code)
        for key in ON_POLE_KEYS[1:]:
            value = getattr(error, key)
            if value not in (None, (), []):
                result[key] = value
        result |= {key: value for key, value in renderable_details(error.details).items() if _is_guidance(value)}
    return result


def _is_guidance(value: Any) -> bool:
    """Whether a detail is guidance rather than a payload in disguise.

    Scalars and flat lists of them are what an actionable error is made of: the operator who
    is actually on call, the warehouses with room, the method still open. A list of rows is
    the result speaking, and it belongs to the response and its summary, not to the error, or
    F4's dose becomes a second copy of the payload.
    """
    if value in (None, (), [], {}):
        return False
    if isinstance(value, (list, tuple)):
        return not any(isinstance(item, (dict, list, tuple)) for item in value)
    return not isinstance(value, dict)


def render(result: OperationResult, operation: OperationSpec, model: InterfaceModel,
           arguments: dict[str, Any] | None = None) -> tuple[str, dict[str, int]]:
    """Render one response and measure what treatment actually reached the model.

    The exposure half is the manipulation check.  Stage 1 could not say whether F1 removed
    any bytes, whether a hint ever fired, or whether an actionable payload ever carried more
    than a bare code, so its nulls were uninterpretable.  Both encodings of the same fact are
    measured here, not just the one that was sent, because the treatment's dose is the
    distance between them.
    """
    error = result.error
    if error and model.renderer.actionable_errors:
        metadata = next((item.error for item in model.error_taxonomy
                         if item.error.code == error.code and
                         (not item.operation_names or operation.name in item.operation_names)), None)
        if metadata:
            error = metadata.model_copy(update={
                key: value for key, value in error.model_dump().items()
                if value not in (None, (), [], {}) or key in {"code", "message"}
            })
    fact: Any = result.data if result.ok else {"error": render_error(error, model.renderer.actionable_errors, arguments)}
    annotations: dict[str, Any] = {}
    withheld: list[str] = []
    if model.renderer.include_summaries:
        # A partial batch failure is the response most in need of a summary, and it arrives as
        # a failure carrying its per-item results, so the summary reads whichever the result
        # actually holds. An empty rollup is left out rather than rendered as an empty block.
        payload = result.data if result.ok else (result.error.details if result.error else None)
        rollup, withheld = summary_fields(payload, operation)
        if rollup:
            annotations["summary"] = rollup
    if model.renderer.include_hints:
        code = "ok" if result.ok else result.error.code
        payload = result.data if result.ok else (result.error.details if result.error else None)
        fired = [{"operation": rule.suggested_operation, "text": rule.text}
                 for rule in operation.hint_rules if rule.result_code == code
                 and (not rule.when_path or any(_path_values(payload, rule.when_path)))][:3]
        if fired:
            annotations["hints"] = fired
    value = {"result": fact, **annotations} if annotations else fact
    compact = model.renderer.response_format == "toon"
    on_text, tabular = encode_compact(value)
    text = on_text if compact else encode_value(value, False)
    summary = annotations.get("summary") or {}
    hints = annotations.get("hints") or []
    # The dose of F4 is what an error carried *beyond the off pole*, not beyond its code: since
    # 1.5b the off pole names the offending field and value too, so counting those as treatment
    # would report a dose in cells where F4 is off.
    treatment = {key: value for key, value in (fact["error"] if not result.ok else {}).items()
                 if key not in OFF_POLE_KEYS}
    actionable = bool(treatment)
    actionable_bytes = len(json.dumps(treatment, sort_keys=True).encode()) if actionable else 0
    # Three renderings of the same fact, not two (1.5a). The dose the report prints is off/on;
    # verbose/off is the envelope-and-nulls term the old pole was mostly made of, and the split
    # by response shape is what says whether a dose was measured where compaction can pay at all.
    listed = is_list_shaped(value)
    off_text = encode_envelope(value)
    off_bytes = len(off_text.encode("utf-8"))
    on_bytes = len(on_text.encode("utf-8"))
    # 1.5e: a hint block is about 46 percent of a two-row response, so F5-on pushes against F1-on
    # on exactly the detail-shaped tasks where compaction pays. Without the hint's own size on
    # record the F1-by-F5 interaction cannot be read at all.
    hint_text = encode_value({"hints": hints}, False) if hints else ""
    exposure = {
        "responses": 1,
        "rendered_bytes": len(text.encode("utf-8")),
        # 3.7: the claim is about tokens and every dose was a byte ratio. Bytes and tokens diverge
        # where compaction operates, so both units are recorded on the same responses.
        "rendered_tokens": approx_tokens(text),
        "f1_verbose_bytes": len(encode_verbose(value).encode("utf-8")),
        "f1_off_bytes": off_bytes,
        "f1_on_bytes": on_bytes,
        "f1_off_tokens": approx_tokens(off_text),
        "f1_on_tokens": approx_tokens(on_text),
        "f1_list_responses": int(listed),
        "f1_off_bytes_list": off_bytes if listed else 0,
        "f1_on_bytes_list": on_bytes if listed else 0,
        "f1_off_bytes_single": 0 if listed else off_bytes,
        "f1_on_bytes_single": 0 if listed else on_bytes,
        "f1_toon_responses": int(compact and tabular),
        "f3_summary_responses": int(bool(summary)),
        "f3_summary_fields": len(summary),
        # 1.5d: how often the treatment stayed silent because the response could not support the
        # rollup. A summary that asserts what the payload does not carry would let F3 score on an
        # artifact rather than on an interface effect, so the suppressions are counted, not hidden.
        "f3_summary_fields_suppressed": len(withheld),
        "f5_hint_responses": int(bool(hints)),
        "f5_hints": len(hints),
        "f5_hint_bytes": len(hint_text.encode("utf-8")),
        "f5_hint_tokens": approx_tokens(hint_text),
        "error_responses": int(not result.ok),
        "f4_actionable_error_responses": int(bool(actionable)),
        "f4_actionable_error_bytes": actionable_bytes,
        "f4_actionable_error_tokens": approx_tokens(json.dumps(treatment, sort_keys=True)) if actionable else 0,
    }
    return text, exposure


def render_result(result: OperationResult, operation: OperationSpec, model: InterfaceModel) -> str:
    return render(result, operation, model)[0]
