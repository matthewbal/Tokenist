"""Claude final-result parsing and explicitly imputed pricing."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .bash_guard import invoked_operations

PRICING_SNAPSHOT = json.loads((Path(__file__).with_name("pricing.json")).read_text())
DEFAULT_PRICING = PRICING_SNAPSHOT["models"]["haiku"]
CONTEXT_CLASSES = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

@dataclass
class ParsedUsage:
    usage_parsed: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    turns: int | None = None
    imputed_cost_usd: float | None = None
    pricing_label: str = "imputed"

    @property
    def context_tokens(self) -> int | None:
        """The scale the token curve is on, so a run's budget and its first pass compare.

        Output is excluded because the stream reports it only in aggregate: per-message
        counts are mid-stream snapshots, so no output figure can be attributed to a call.
        """
        if not self.usage_parsed:
            return None
        return sum((self.input_tokens or 0, self.cache_creation_input_tokens or 0,
                    self.cache_read_input_tokens or 0))

def _messages(text: str) -> list[Any]:
    try:
        value = json.loads(text)
        return value if isinstance(value, list) else [value]
    except json.JSONDecodeError:
        values = []
        for line in text.splitlines():
            try: values.append(json.loads(line))
            except json.JSONDecodeError: pass
        return values

RATE_WORDS = ("rate limit", "rate_limit", "429", "overloaded", "usage limit", "quota")

def stream(text: str) -> list[Any]:
    """Every parsed message in a stream-json transcript, array or NDJSON."""
    return [x for x in _messages(text) if isinstance(x, dict)]

def final_result(text: str) -> dict[str, Any] | None:
    """The single final `result` message, never an aggregate over the array."""
    return next((x for x in reversed(_messages(text)) if isinstance(x, dict) and x.get("type") == "result"), None)

def rate_limited(detail: str) -> bool:
    """Match rate-limit wording in an error detail only, never in raw stream output."""
    lowered = (detail or "").lower()
    return any(word in lowered for word in RATE_WORDS)

def parse_usage(text: str, pricing: dict[str, float] | None = None, model: str = "haiku") -> ParsedUsage:
    result = final_result(text)
    usage = result.get("usage") if result else None
    if not isinstance(usage, dict) or not all(
        isinstance(usage.get(key), int) and not isinstance(usage.get(key), bool)
        for key in ("input_tokens", "output_tokens")
    ): return ParsedUsage(False)
    def token(name):
        value = usage.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0
    inp, out = token("input_tokens"), token("output_tokens")
    create, read = token("cache_creation_input_tokens"), token("cache_read_input_tokens")
    turns = result.get("num_turns")
    try: model_pricing = next(value for name,value in PRICING_SNAPSHOT["models"].items() if name in model.lower())
    except StopIteration: model_pricing = None
    p = pricing or model_pricing
    if p is None: return ParsedUsage(True, inp, out, create, read, turns if isinstance(turns, int) else None, None, "imputed-price-missing")
    cost = (inp*p["input"] + out*p["output"] + create*p["cache_creation"] + read*p["cache_read"])/1_000_000
    return ParsedUsage(True, inp, out, create, read, turns if isinstance(turns, int) else None, cost)


def context_tokens(usage: Any) -> int:
    """Billed context tokens in one usage object: fresh input, cache writes, cache reads."""
    return sum(value for key, value in usage.items()
               if key in CONTEXT_CLASSES and isinstance(value, int) and not isinstance(value, bool)) \
        if isinstance(usage, dict) else 0


def tool_token_timeline(text: str) -> list[tuple[list[tuple[str, bool]], int]]:
    """Each tool call's operations, in order, with cumulative context tokens at that call.

    Two properties of the stream drive this. An assistant message is emitted once per
    content block, all blocks carrying the same id and the same usage snapshot, so usage is
    counted once per id; deduplicated that way the context classes reconcile exactly with
    the final result message. Each snapshot's `output_tokens` does not: it is taken while
    the message is still streaming and reads as a handful of tokens against a real several
    hundred, so output cannot be placed on this curve at all and is reported per run only.

    The curve is therefore context tokens, which is both the larger part of the spend and
    the part an interface can actually change.
    """
    timeline: list[tuple[list[tuple[str, bool]], int]] = []
    total = 0
    counted: set[str] = set()
    for item in _messages(text):
        if not isinstance(item, dict) or item.get("type") != "assistant":
            continue
        message = item.get("message", item)
        if not isinstance(message, dict):
            continue
        identifier = str(message.get("id") or id(item))
        if identifier not in counted:
            counted.add(identifier)
            total += context_tokens(message.get("usage", {}))
        content = message.get("content", [])
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                timeline.append((_called_operations(block), total))
    return timeline


def composition_counts(text: str, filters: tuple[str, ...] = (), fanout: str = "xargs") -> dict[str, int]:
    """How often the model composed a shell pipeline, counted from what it actually issued.

    Composition is the CLI arm's entire side of the transport trade, so its rate belongs
    beside every transport estimate rather than in a different campaign's write-up: Stage 1
    piped in 2.5 percent of Bash calls while the conclusions quoted a gate run's 17 percent.
    """
    counts = {"bash_calls": 0, "composed_calls": 0, "piped_calls": 0,
              "chained_calls": 0, "fanout_calls": 0, "filter_calls": 0}
    for item in _messages(text):
        if not isinstance(item, dict) or item.get("type") != "assistant":
            continue
        message = item.get("message", item)
        content = message.get("content", []) if isinstance(message, dict) else []
        for block in content if isinstance(content, list) else []:
            if not (isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Bash"):
                continue
            command = str((block.get("input") or {}).get("command", ""))
            counts["bash_calls"] += 1
            piped, chained = "|" in command, "&&" in command
            counts["piped_calls"] += int(piped)
            counts["chained_calls"] += int(chained)
            counts["composed_calls"] += int(piped or chained)
            counts["fanout_calls"] += int(fanout in command)
            counts["filter_calls"] += int(any(name in command for name in filters))
    return counts


def _called_operations(block: dict[str, Any]) -> list[tuple[str, bool]]:
    """The engine operations one tool call makes, each flagged if it fans out."""
    name = str(block.get("name", ""))
    if name.startswith("mcp__tokenist__"):
        return [(name.removeprefix("mcp__tokenist__"), False)]
    if name == "Bash":
        return invoked_operations(str((block.get("input") or {}).get("command", "")))
    return []
