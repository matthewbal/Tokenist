"""PreToolUse gate that keeps a CLI run inside the interface it is being measured on.

This is a safety boundary, not the definition of the arm. Both transports must reach the
same facts through the same engine, so the rule is that data comes from `tokenist`: the
first command of any pipeline is the interface itself, and redirection, command
substitution, variable expansion, subshells and `;` are refused, because each is a route to
state the interface does not expose, including the run's own database path and the private
config that names the cell.

What the arm is allowed to do with a result once it has it is the transport's own
capability, and it is deliberately generous: the filters below are the ones that ship on
any Linux system, so an agent that pipes into them is doing what a real operator would.
`jq` is excluded on purpose. It is not standard, and assuming it would credit the CLI arm
with a tool many deployments do not have.

Verified against Claude Code 2.1.220: permissions alone cannot draw any of these lines.
With only `Bash(tokenist *)` allowed under `dontAsk`, `tokenist x | grep y` runs and a bare
`grep` runs too, because some read-only commands are permission-free. Command substitution
is refused by Claude Code itself whatever the allowlist says, which is why it is not
supported here either.
"""

import json
import shlex
import sys

# Standard on any Linux system, so a CLI agent can rely on them the way an operator does.
FILTERS = ("grep", "awk", "sed", "head", "tail", "sort", "uniq", "wc", "cut", "tr")
# xargs is a filter whose child is another command, so it is allowed only when that child
# is the interface itself. It is what makes fan-out possible without a shell loop.
FANOUT = "xargs"
SEPARATORS = ("|", "&&")
INTERFACE = "tokenist"

REASON = (f"Commands must start with {INTERFACE}, and may pipe into "
          + ", ".join((*FILTERS, FANOUT))
          + " or chain with &&. Redirection, substitution, variable expansion, and other "
            "programs are unavailable.")


# Ways a filter can be turned into a general-purpose file reader. `awk 'BEGIN{system(...)}'`
# and `getline < "file"` are the realistic ones, and neither appears in honest filtering.
ESCAPES = ("system(", "getline", "exec(", "|&")

# D3: a filter reads from the pipe. Every flag below makes one read or write a path instead, which
# is the same hole as a bare `cat` with extra steps. They are per filter, because the same letter
# means different things: `grep -i` is case-insensitive and `sed -i` edits a file in place, `uniq -f`
# skips fields and `grep -f` reads patterns from a file.
FILE_FLAGS = {
    "grep": ("-f", "--file"),
    "awk": ("-f", "--file", "--exec"),
    "sed": ("-i", "--in-place", "-f", "--file"),
    "sort": ("-o", "--output", "--files0-from", "--compress-program"),
    "head": ("--files0-from",),
    "tail": ("-f", "-F", "--follow"),
    "wc": ("--files0-from",),
}
# Flags that consume the next token, so its value is not a positional operand. Without this a
# legitimate `head -n 5` or `grep -e firing` would read as a filter with a file argument.
VALUE_FLAGS = {
    "grep": ("-e", "-m", "-A", "-B", "-C", "--regexp", "--max-count"),
    "awk": ("-F", "-v", "--field-separator", "--assign"),
    "sed": ("-e", "--expression"),
    "head": ("-n", "-c", "--lines", "--bytes"),
    "tail": ("-n", "-c", "--lines", "--bytes"),
    "cut": ("-d", "-f", "-b", "-c", "--delimiter", "--fields", "--bytes", "--characters"),
    "sort": ("-k", "-t", "-S", "--key", "--field-separator"),
    "uniq": ("-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"),
    "tr": (),
    "wc": (),
}
# How many bare operands a filter's own semantics need. `awk`, `sed`, and `grep` take a program or
# a pattern; `tr` takes two character sets. Everything else takes none, so a bare word after one
# is a filename, and the rest of the pipeline was reading a file rather than a result.
PROGRAM_OPERANDS = {"awk": 1, "sed": 1, "grep": 1, "tr": 2}
# sed commands that name a file: read one in (`r`, `R`), write one out (`w`, `W`), or run a shell
# (`e`). `s///w out` is the same hole reached through a flag on the substitute command.
SED_FILE_COMMANDS = set("rRwWe")
# The flags a substitution may carry: global, print, the two case and multiline modifiers, and an
# occurrence number. `w` writes a file and `e` runs a shell, and neither is in this set.
SED_SUBSTITUTE_FLAGS = set("gpiImM0123456789")


def _literal(token: str) -> bool:
    """Whether a token is single-quoted, and therefore inert to the shell.

    `awk '{print $1}'` is the ordinary way to use awk, so a blanket ban on `$` would have
    left the CLI arm with filters it could not drive. Inside single quotes a POSIX shell
    expands nothing, so the content is passed to the filter verbatim.
    """
    return len(token) >= 2 and token[0] == token[-1] == "'"


def _segments(command: str) -> list[list[str]] | None:
    """Split a command into pipeline segments, or None if it uses anything else."""
    lexer = shlex.shlex(command, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in SEPARATORS:
            segments.append([])
        elif any(escape in token.lower() for escape in ESCAPES):
            return None
        elif not _literal(token) and any(character in token for character in "><;&()$`"):
            return None
        else:
            segments[-1].append(token)
    return segments if all(segments) else None


def _child(segment: list[str]) -> str | None:
    """The program a fan-out segment runs, which must be named as its own bare token."""
    for token in segment[1:]:
        if not token.startswith("-") and token != "{}":
            return token
    return None


def _unquote(token: str) -> str:
    return token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"" else token


def _sed_is_inert(program: str) -> bool:
    """Whether a sed program only transforms the stream (D3).

    Splitting on `;` can mis-split a program whose regex contains one, which can only make this
    stricter, never looser: a mis-split piece either starts with a safe command or is refused.
    """
    for piece in program.replace("\n", ";").split(";"):
        body = piece.strip().lstrip("0123456789,~+$ ")
        while body.startswith("/"):  # a /regex/ address, which may itself contain escapes
            index, escaped = 1, False
            while index < len(body) and (escaped or body[index] != "/"):
                escaped = body[index] == "\\" and not escaped
                index += 1
            body = body[index + 1:].lstrip("I M !0123456789,$ ")
        body = body.lstrip("!{} ")
        if not body:
            continue
        if body[0] in SED_FILE_COMMANDS:
            return False
        if body[0] in "sy" and len(body) > 1:
            delimiter = body[1]
            parts, index, escaped = [""], 2, False
            while index < len(body) and len(parts) < 3:
                character = body[index]
                if escaped:
                    parts[-1] += character
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == delimiter:
                    parts.append("")
                else:
                    parts[-1] += character
                index += 1
            flags = body[index:].strip()
            if set(flags) - SED_SUBSTITUTE_FLAGS:
                return False
    return True


def _operands_are_inert(segment: list[str]) -> bool:
    """Whether a filter is filtering its input rather than reading a path (D3).

    `head FILE`, `grep -f PATTERNS`, `awk -f PROGRAM`, `sort -o OUT`, `sed 'r /etc/passwd'`, and
    `awk '{print}' FILE` all turn a filter into a general-purpose reader or writer, which reaches
    state the interface does not expose - including the run's own database and the config naming
    its cell. So a filter may carry option flags and only the bare operands its own semantics need.
    """
    name = segment[0]
    positional: list[str] = []
    pending_value = False
    for token in segment[1:]:
        if pending_value:
            pending_value = False
            continue
        if token.startswith("-") and token != "-":
            if any(token == flag or token.startswith(flag + "=") or
                   (len(flag) == 2 and token.startswith(flag)) for flag in FILE_FLAGS.get(name, ())):
                return False
            # A sed expression given with `-e` is still a program, so it is left to fall through
            # as an operand and is checked as one rather than skipped as a flag's value.
            pending_value = token in VALUE_FLAGS.get(name, ()) and not (
                name == "sed" and token in ("-e", "--expression"))
            continue
        positional.append(token)
    if len(positional) > PROGRAM_OPERANDS.get(name, 0):
        return False
    if name == "sed":
        return all(_sed_is_inert(_unquote(token)) for token in positional if token)
    if name == "awk":
        # Redirection inside a quoted program is invisible to the shell-token scan, so `print >
        # "file"` and `print | "sh"` are refused here, where the program is read as a program.
        return not any(character in _unquote(token) for token in positional for character in "><|")
    return True


def _allowed_segment(segment: list[str]) -> bool:
    if segment[0] == FANOUT:
        return _child(segment) == INTERFACE
    if segment[0] == INTERFACE:
        return True
    return segment[0] in FILTERS and _operands_are_inert(segment)


def decision(command: str, private: str = "") -> str | None:
    """Return None to allow the command, or the reason it is denied.

    `private` names the run's own directory, which holds the suite database and the config
    that names the cell. An agent cannot discover that path, since every command that is
    not the interface is refused, but naming it is refused explicitly as well: reading it
    would both bypass the engine and unblind the run.
    """
    if private and private in command:
        return REASON
    segments = _segments(command.strip())
    if not segments or segments[0][0] != INTERFACE:
        return REASON
    return None if all(_allowed_segment(segment) for segment in segments[1:]) else REASON


def invoked_operations(command: str) -> list[tuple[str, bool]]:
    """The operations a command names, in order, each flagged if it fans out.

    Token attribution needs this because one call can make several invocations: `&&`
    chaining names each operation once, and `xargs` repeats one an unknown number of times.
    """
    segments = _segments(command.strip()) or []
    operations: list[tuple[str, bool]] = []
    for segment in segments:
        fanout = segment[0] == FANOUT and _child(segment) == INTERFACE
        if segment[0] != INTERFACE and not fanout:
            continue
        # A help request reaches no engine, so counting it would let it consume the
        # attribution of the next real call of the same operation.
        if {"--help", "-h"} & set(segment):
            continue
        words = segment[segment.index(INTERFACE) + 1:]
        name = next((word for word in words if not word.startswith("-") and word != "{}"), None)
        if name:
            operations.append((name, fanout))
    return operations


def main(argv: list[str]) -> int:
    private = argv[argv.index("--private") + 1] if "--private" in argv else ""
    payload = json.load(sys.stdin)
    reason = decision((payload.get("tool_input") or {}).get("command") or "", private)
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
