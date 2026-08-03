import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, Sequence


class InvalidCursor(ValueError):
    pass


@dataclass(frozen=True)
class Page:
    items: Sequence[Any]
    next_cursor: str | None
    # How many rows the query matched, not how many this page carries. Every paginated
    # enterprise API returns one (PagerDuty's `total`, Zendesk's `count`), and withholding it
    # made "how many alerts are firing for team-2" a test of whether the agent noticed
    # `next_cursor` rather than of anything the six guidelines vary. No factor touches cursor
    # continuation, so a corpus whose hardest live failure was unaddressable by every
    # treatment could not say anything about the treatments.
    total_count: int = 0
    # Where this page starts, as every paginated enterprise API says one way or another
    # (Zendesk's page number, an offset query parameter). It is what makes "how much of this
    # result have I still not seen" answerable on any page rather than only the first.
    offset: int = 0


class CursorCodec:
    def __init__(self, key: bytes, *, context: str):
        if not key or not context:
            raise ValueError("cursor key and context are required")
        self._key = key
        self._context = context

    def encode(self, offset: int, query: Any = None) -> str:
        payload = json.dumps(
            {"c": self._context, "o": offset, "q": self._query_hash(query)},
            sort_keys=True, separators=(",", ":"),
        ).encode()
        signature = hmac.digest(self._key, payload, "sha256")[:16]
        return base64.urlsafe_b64encode(payload + signature).decode().rstrip("=")

    def decode(self, cursor: str, query: Any = None) -> int:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            payload, signature = raw[:-16], raw[-16:]
            if not hmac.compare_digest(signature, hmac.digest(self._key, payload, "sha256")[:16]):
                raise InvalidCursor("cursor signature is invalid")
            data = json.loads(payload)
            if data != {"c": self._context, "o": data.get("o"), "q": self._query_hash(query)}:
                raise InvalidCursor("cursor does not match this query")
            offset = data["o"]
            if not isinstance(offset, int) or offset < 0:
                raise InvalidCursor("cursor offset is invalid")
            return offset
        except InvalidCursor:
            raise
        except Exception as exc:
            raise InvalidCursor("cursor is malformed") from exc

    @staticmethod
    def _query_hash(query: Any) -> str:
        encoded = json.dumps(query, sort_keys=True, separators=(",", ":"), default=str).encode()
        return hashlib.sha256(encoded).hexdigest()[:16]


def paginate(items: Sequence[Any], page_size: int, codec: CursorCodec, *, cursor: str | None = None, query: Any = None) -> Page:
    if page_size < 1:
        raise ValueError("page_size must be positive")
    offset = codec.decode(cursor, query) if cursor else 0
    page = items[offset:offset + page_size]
    next_offset = offset + len(page)
    return Page(items=page, next_cursor=codec.encode(next_offset, query) if next_offset < len(items) else None,
                total_count=len(items), offset=offset)
