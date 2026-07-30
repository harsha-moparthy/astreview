"""Per-hunk context retrieval.

Gives the reviewer the enclosing symbol in full plus the signatures and
docstrings of same-file symbols it calls -- enough to judge a change without
pasting the whole file. A repoctx-style cross-file engine can be plugged in
by swapping `build_context`.
"""

from __future__ import annotations

from .model import Hunk, Symbol
from .semdiff import enclosing_symbol, extract_symbols

MAX_CONTEXT_CHARS = 6000


def _callees(sym: Symbol, all_symbols: list[Symbol]) -> list[Symbol]:
    """Same-file symbols whose bare name appears in the symbol's token stream."""
    tokens = set(sym.body_tokens)
    out: list[Symbol] = []
    for other in all_symbols:
        if other.qualname == sym.qualname:
            continue
        bare = other.qualname.rsplit(".", 1)[-1]
        if bare in tokens:
            out.append(other)
    return out


def build_context(path: str, new_source: str, hunk: Hunk) -> str:
    """Context block handed to the LLM alongside the hunk."""
    symbols = extract_symbols(new_source)
    lines = hunk.added_lines
    anchor = lines[0] if lines else hunk.new_start
    sym = enclosing_symbol(symbols, anchor)

    parts: list[str] = [f"File: {path}"]
    if sym is not None:
        parts.append(f"Enclosing {sym.kind} `{sym.qualname}` (lines {sym.start_line}-"
                     f"{sym.end_line}):\n```python\n{sym.source}\n```")
        callees = _callees(sym, symbols)[:5]
        if callees:
            sigs = "\n".join(
                f"- `{c.qualname}{c.signature if c.kind == 'function' else ''}`"
                + (f": {c.docstring[:120]}" if c.docstring else "")
                for c in callees
            )
            parts.append(f"Same-file symbols referenced by it:\n{sigs}")
    else:
        src_lines = new_source.splitlines()
        lo = max(0, anchor - 10)
        hi = min(len(src_lines), anchor + 10)
        snippet = "\n".join(src_lines[lo:hi])
        parts.append(f"Surrounding lines {lo + 1}-{hi}:\n```python\n{snippet}\n```")

    text = "\n\n".join(parts)
    return text[:MAX_CONTEXT_CHARS]
