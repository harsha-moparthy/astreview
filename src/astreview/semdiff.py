"""Tree-sitter based semantic diff.

Extracts function/class symbols from both file versions and classifies each
symbol-level change: added, removed, signature change, behavior change, pure
rename, docstring-only, or formatting-only. Formatting is distinguished from
behavior by comparing comment-stripped token streams, not raw text.
"""

from __future__ import annotations

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from .model import ChangeKind, Symbol, SymbolChange

_LANGUAGE = Language(tspython.language())


def _parser() -> Parser:
    return Parser(_LANGUAGE)


def parse_source(source: str) -> Node:
    """Parse Python source, returning the tree-sitter root node."""
    tree = _parser().parse(source.encode("utf-8"))
    return tree.root_node


def _node_text(node: Node) -> str:
    return node.text.decode("utf-8") if node.text else ""


def _tokens(node: Node, skip_docstring: Node | None = None) -> list[str]:
    """Comment-stripped structural token stream under `node`.

    Named nodes contribute their type (structure), leaves contribute their
    text. Separator commas are dropped: a trailing comma added by a
    reformatter is not a behavior change, while `(1,)` vs `(1)` still
    differs because the tuple node type differs.
    """
    out: list[str] = []

    def walk(n: Node) -> None:
        if n.type == "comment":
            return
        if skip_docstring is not None and n.id == skip_docstring.id:
            return
        if n.child_count == 0:
            text = _node_text(n)
            if text and text != ",":
                out.append(text)
            return
        if n.type == "parenthesized_expression":
            # Transparent: precedence is already encoded by tree nesting, so
            # wrapping an expression in parens (line reflow) is formatting.
            for child in n.children:
                if child.type not in {"(", ")"}:
                    walk(child)
            return
        if n.is_named:
            out.append(f"({n.type}")
            for child in n.children:
                walk(child)
            out.append(")")
        else:
            for child in n.children:
                walk(child)

    walk(node)
    return out


def _docstring_node(body: Node) -> Node | None:
    """First statement of a body when it is a bare string literal."""
    for child in body.children:
        if child.type == "comment":
            continue
        if child.type == "expression_statement" and child.child_count == 1:
            expr = child.children[0]
            if expr.type == "string":
                return child
        return None
    return None


def _function_signature(node: Node) -> str:
    """Name-independent signature: parameters plus return annotation."""
    params = node.child_by_field_name("parameters")
    ret = node.child_by_field_name("return_type")
    sig = " ".join(_tokens(params)) if params else "()"
    if ret is not None:
        sig += " -> " + " ".join(_tokens(ret))
    return sig


def extract_symbols(source: str) -> list[Symbol]:
    """All function/method/class symbols with qualified names."""
    root = parse_source(source)
    symbols: list[Symbol] = []

    def walk(node: Node, prefix: str) -> None:
        for child in node.children:
            if child.type in {"function_definition", "class_definition"}:
                name_node = child.child_by_field_name("name")
                name = _node_text(name_node) if name_node else "<anon>"
                qualname = f"{prefix}{name}"
                body = child.child_by_field_name("body")
                doc_node = _docstring_node(body) if body else None
                docstring = _node_text(doc_node) if doc_node else ""
                body_tokens = tuple(_tokens(body, skip_docstring=doc_node)) if body else ()
                if child.type == "function_definition":
                    kind = "function"
                    signature = _function_signature(child)
                else:
                    kind = "class"
                    supers = child.child_by_field_name("superclasses")
                    signature = " ".join(_tokens(supers)) if supers else ""
                symbols.append(
                    Symbol(
                        qualname=qualname,
                        kind=kind,
                        start_line=child.start_point[0] + 1,
                        end_line=child.end_point[0] + 1,
                        signature=signature,
                        docstring=docstring,
                        body_tokens=body_tokens,
                        source=_node_text(child),
                    )
                )
                if body is not None:
                    walk(body, f"{qualname}.")
            elif child.type in {
                "decorated_definition",
                "if_statement",
                "try_statement",
                "with_statement",
                "block",
            }:
                walk(child, prefix)

    walk(root, "")
    return symbols


def _classify_pair(path: str, old: Symbol, new: Symbol) -> SymbolChange | None:
    """Classify a name-matched symbol pair; None when nothing changed."""
    spans = {
        "path": path,
        "old_name": old.qualname,
        "new_name": new.qualname,
        "old_span": (old.start_line, old.end_line),
        "new_span": (new.start_line, new.end_line),
    }
    if old.signature != new.signature:
        return SymbolChange(
            kind=ChangeKind.SIGNATURE_CHANGE,
            detail=f"`{old.signature}` -> `{new.signature}`",
            **spans,
        )
    if old.body_tokens != new.body_tokens:
        return SymbolChange(kind=ChangeKind.BEHAVIOR_CHANGE, **spans)
    if old.docstring != new.docstring:
        return SymbolChange(kind=ChangeKind.DOCSTRING_ONLY, **spans)
    if old.source != new.source:
        return SymbolChange(kind=ChangeKind.FORMATTING_ONLY, **spans)
    return None


def semantic_diff(path: str, old_source: str, new_source: str) -> list[SymbolChange]:
    """Classify all symbol-level changes between two versions of a file."""
    old_syms = {s.qualname: s for s in extract_symbols(old_source)}
    new_syms = {s.qualname: s for s in extract_symbols(new_source)}
    changes: list[SymbolChange] = []

    for qualname in old_syms.keys() & new_syms.keys():
        change = _classify_pair(path, old_syms[qualname], new_syms[qualname])
        if change is not None:
            changes.append(change)

    removed = {q: s for q, s in old_syms.items() if q not in new_syms}
    added = {q: s for q, s in new_syms.items() if q not in old_syms}

    # Rename detection: an added symbol whose signature and comment-stripped
    # body both match a removed one is a pure rename, not an add+remove.
    matched_removed: set[str] = set()
    matched_added: set[str] = set()
    for rq, rsym in removed.items():
        for aq, asym in added.items():
            if aq in matched_added:
                continue
            if (
                rsym.kind == asym.kind
                and rsym.signature == asym.signature
                and rsym.body_tokens == asym.body_tokens
                and rsym.body_tokens  # empty bodies are not evidence
            ):
                changes.append(
                    SymbolChange(
                        kind=ChangeKind.PURE_RENAME,
                        path=path,
                        old_name=rq,
                        new_name=aq,
                        old_span=(rsym.start_line, rsym.end_line),
                        new_span=(asym.start_line, asym.end_line),
                        detail=f"`{rq}` renamed to `{aq}`",
                    )
                )
                matched_removed.add(rq)
                matched_added.add(aq)
                break

    for rq, rsym in removed.items():
        if rq not in matched_removed:
            changes.append(
                SymbolChange(
                    kind=ChangeKind.REMOVED,
                    path=path,
                    old_name=rq,
                    new_name=None,
                    old_span=(rsym.start_line, rsym.end_line),
                    new_span=None,
                )
            )
    for aq, asym in added.items():
        if aq not in matched_added:
            changes.append(
                SymbolChange(
                    kind=ChangeKind.ADDED,
                    path=path,
                    old_name=None,
                    new_name=aq,
                    old_span=None,
                    new_span=(asym.start_line, asym.end_line),
                )
            )

    changes.sort(key=lambda c: (c.new_span or c.old_span or (0, 0))[0])
    return changes


def enclosing_symbol(symbols: list[Symbol], line: int) -> Symbol | None:
    """Innermost symbol containing a 1-based line number."""
    best: Symbol | None = None
    for sym in symbols:
        if sym.start_line <= line <= sym.end_line and (
            best is None or sym.end_line - sym.start_line < best.end_line - best.start_line
        ):
            best = sym
    return best
