#!/usr/bin/env python3
"""PreToolUse hook on Bash: keep whole files and whole-tree diffs out of the context.

CLAUDE.md "Reading and output" asks for the Read tool, one file at a time, and for
`git diff --stat` before `git diff -- <file>`. This hook enforces it: a Bash output stays
in the context for every later call, so one stray `cat` costs far more than its size.

Exit 0 = allow; exit 2 = block, and stderr goes back to Claude.
Runs on macOS's /usr/bin/python3 (3.9), standard library only.
"""

from __future__ import annotations

import json
import re
import shlex
import sys

MAX_LINES = 100  # a narrower `sed -n` range or `head`/`tail` count is a targeted read
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
KEYWORDS = {"do", "then", "else", "elif", "{", "!", "time"}
DIFF_SUMMARY = {
    "--stat", "--shortstat", "--numstat", "--name-only", "--name-status",
    "--check", "--quiet", "--exit-code", "--dirstat", "--summary",
}
HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")  # not <<<


def strip_heredocs(command: str) -> str:
    """Drop heredoc bodies: their text is data (a commit message, a file), not commands."""
    out: list[str] = []
    ends: list[str] = []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        out.append(line)
        ends = [m.group(2) for m in HEREDOC.finditer(line)]
    return "\n".join(out)


def simple_commands(command: str) -> list[tuple[list[str], bool]]:
    """Split into simple commands, each with whether its output goes into a pipe."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    tokens = list(lexer)
    result: list[tuple[list[str], bool]] = []
    current: list[str] = []
    for tok in tokens + [";"]:
        if tok in OPERATORS:
            if current:
                result.append((current, tok in ("|", "|&")))
            current = []
        else:
            current.append(tok)
    return result


def words_and_redirects(cmd: list[str]) -> tuple[list[str], bool, bool]:
    """The command's words without redirects; whether stdout goes to a file; whether it reads `<`."""
    words: list[str] = []
    to_file = reads_input = False
    i = 0
    while i < len(cmd):
        tok = cmd[i]
        if tok in (">", ">>", "&>", ">|", "<", "<<", "<<<", ">&", "<&"):
            stderr = bool(words) and words[-1] == "2" and tok in (">", ">>", ">&")
            if stderr:
                words.pop()
            elif tok in (">", ">>", "&>", ">|"):
                to_file = True
            elif tok == "<":
                reads_input = True
            i += 2
            continue
        words.append(tok)
        i += 1
    while words and (words[0] in KEYWORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words.pop(0)
    return words, to_file, reads_input


def operands(args: list[str]) -> list[str]:
    return [a for a in args if not a.startswith("-") or a == "-"]


def count_arg(args: list[str]) -> int | None:
    """The line count of `head`/`tail`: -n N, -nN, -N, --lines=N; None when it's `+N` (to the end)."""
    for i, a in enumerate(args):
        value = None
        if a in ("-n", "--lines") and i + 1 < len(args):
            value = args[i + 1]
        elif a.startswith("--lines="):
            value = a.split("=", 1)[1]
        elif re.match(r"^-n\S+$", a):
            value = a[2:]
        elif re.match(r"^-\d+$", a):
            value = a[1:]
        if value is not None:
            if value.startswith("+"):
                return None
            return int(value) if value.isdigit() else None
    return 10


def sed_too_wide(script: str) -> bool:
    """A `sed -n` script prints too much unless every print is a numeric range of MAX_LINES or fewer."""
    prints = [p.strip() for p in script.split(";") if p.strip()]
    for part in prints:
        m = re.match(r"^(\d+)(?:,(\d+))?p$", part)
        if not m:
            return True
        start, end = int(m.group(1)), int(m.group(2) or m.group(1))
        if end - start + 1 > MAX_LINES:
            return True
    return False


def check(cmd: list[str], piped: bool) -> str | None:
    words, to_file, reads_input = words_and_redirects(cmd)
    if not words:
        return None
    name, args = words[0], words[1:]
    if piped or to_file:
        return None  # the output is filtered, or written to a file

    if name == "cat" and (operands(args) or reads_input):
        return "`cat` prints whole files into the context"

    if name in ("head", "tail"):
        files = [a for a in operands(args) if not a.lstrip("+").isdigit()]
        n = count_arg(args)
        if (files or reads_input) and (n is None or n > MAX_LINES):
            return f"`{name}` over {MAX_LINES} lines of a file"

    if name == "sed" and ("-n" in args or "--quiet" in args):
        rest = [a for a in args if a not in ("-n", "--quiet", "-E", "-r")]
        if len(rest) >= 2 and sed_too_wide(rest[0]):
            return f"`sed -n` over more than {MAX_LINES} lines"

    if name == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c") else 1
        if i < len(args) and args[i] == "diff":
            diff_args = args[i + 1 :]
            summary = any(a.split("=", 1)[0] in DIFF_SUMMARY for a in diff_args)
            paths = "--" in diff_args and diff_args.index("--") < len(diff_args) - 1
            if not summary and not paths:
                return "a whole-tree `git diff`"
    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    command = (data.get("tool_input") or {}).get("command")
    if data.get("tool_name") != "Bash" or not isinstance(command, str):
        return 0
    try:
        commands = simple_commands(strip_heredocs(command))
    except ValueError:
        return 0  # unbalanced quotes: let the shell report it
    for cmd, piped in commands:
        reason = check(cmd, piped)
        if reason:
            print(
                f"Blocked by .claude/hooks/read-guard.py: {reason}. "
                "Read files with the Read tool, one per call, with offset and limit for one part; "
                f"`head`/`tail`/`sed -n` up to {MAX_LINES} lines, or pipe into `grep` or `tail -n 40`. "
                "Diffs: `git diff --stat` first, then `git diff -- <file>` (CLAUDE.md, Reading and output).",
                file=sys.stderr,
            )
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
