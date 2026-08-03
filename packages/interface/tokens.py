"""An offline token estimate, so a dose can be quoted in the unit the claim is about (3.7).

Every dose in this repository was a byte ratio, and the claim is about tokens: bytes and tokens
diverge exactly where compaction operates, because the punctuation JSON spends its size on is
close to one token per character while the words a tabular encoding keeps are close to four
characters per token. A byte ratio therefore understates F1 and overstates F6.

Claude's tokenizer is not available offline and the runs execute on a subscription rather than a
metered key, so this is a declared structural approximation and not a measurement: letters chunk
into subwords, digits chunk more finely, and each punctuation mark stands alone. It is validated
once against billed context on the calibration probe (`reconcile_tokens` in the analysis package),
and the published tables carry both units with the measured correspondence beside them.
"""

from __future__ import annotations

import re

# Word runs, digit runs, and everything else one character at a time, which is the boundary
# structure every BPE vocabulary shares even where its merges differ.
_CHUNK = re.compile(r"[A-Za-z]+|\d+|\s+|[^\sA-Za-z\d]")
LETTERS_PER_TOKEN = 4
DIGITS_PER_TOKEN = 3


def approx_tokens(text: str) -> int:
    """A structural token estimate for one rendered string.

    Whitespace is not free (a newline is a token, a run of indentation is usually one more), so
    it is counted rather than stripped: indentation is a large part of what the verbose pole
    spends, and a measure that ignored it would credit compaction with less than it removes.
    """
    total = 0
    for match in _CHUNK.finditer(text):
        piece = match.group()
        first = piece[0]
        if first.isalpha():
            total += -(-len(piece) // LETTERS_PER_TOKEN)
        elif first.isdigit():
            total += -(-len(piece) // DIGITS_PER_TOKEN)
        elif first.isspace():
            total += piece.count("\n") + (1 if piece.strip("\n") else 0)
        else:
            total += 1
    return total
