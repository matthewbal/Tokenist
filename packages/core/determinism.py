import hashlib
import random
from datetime import UTC, datetime, timedelta


def namespace_seed(seed: int, namespace: str) -> int:
    """Derive an independent 256-bit seed without consuming another stream."""
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if not namespace:
        raise ValueError("namespace must not be empty")
    material = f"tokenist:v1:{seed}:{namespace}".encode()
    return int.from_bytes(hashlib.sha256(material).digest(), "big")


def namespace_rng(seed: int, namespace: str) -> random.Random:
    return random.Random(namespace_seed(seed, namespace))


def frozen_utc_timestamp(seed: int) -> datetime:
    """Map a seed to a stable UTC second in the fixed 2020-2029 interval."""
    seconds = namespace_seed(seed, "frozen-now") % (10 * 365 * 24 * 60 * 60)
    return datetime(2020, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)


def shifted(moment: datetime, **delta: int) -> datetime:
    """Deterministic clock arithmetic for suite code, which may not import datetime.

    Generators need history: an order book where every row was placed at the frozen instant
    has no age to ask questions about. The purity check forbids suite modules from importing
    datetime at all, because that is where a live clock read would come from, so the
    arithmetic lives here where the same check reads it as a project helper.
    """
    return moment + timedelta(**delta)
