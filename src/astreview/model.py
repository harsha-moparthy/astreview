"""Shared data model: diffs, symbols, semantic changes, findings."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class ChangeKind(StrEnum):
    """Classification of a symbol-level change between two file versions."""

    ADDED = "added"
    REMOVED = "removed"
    SIGNATURE_CHANGE = "signature_change"
    BEHAVIOR_CHANGE = "behavior_change"
    PURE_RENAME = "pure_rename"
    DOCSTRING_ONLY = "docstring_only"
    FORMATTING_ONLY = "formatting_only"
    MODULE_LEVEL = "module_level_change"


class Category(StrEnum):
    """Finding categories reported on review comments."""

    BUG = "bug"
    ERROR_HANDLING = "error_handling"
    SECURITY = "security"
    PERFORMANCE = "performance"
    MAINTAINABILITY = "maintainability"


@dataclass(frozen=True)
class Hunk:
    """One unified-diff hunk with line mappings into old and new files."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: tuple[str, ...]  # raw hunk body lines, each prefixed with ' ', '+', or '-'

    @property
    def added_lines(self) -> list[int]:
        """New-file line numbers introduced or modified by this hunk."""
        out: list[int] = []
        new_ln = self.new_start
        for line in self.lines:
            if line.startswith("+"):
                out.append(new_ln)
                new_ln += 1
            elif line.startswith("-"):
                continue
            else:
                new_ln += 1
        return out

    @property
    def removed_lines(self) -> list[int]:
        """Old-file line numbers deleted by this hunk."""
        out: list[int] = []
        old_ln = self.old_start
        for line in self.lines:
            if line.startswith("-"):
                out.append(old_ln)
                old_ln += 1
            elif line.startswith("+"):
                continue
            else:
                old_ln += 1
        return out


@dataclass(frozen=True)
class FileDiff:
    """All hunks for one file path."""

    path: str
    hunks: tuple[Hunk, ...]
    is_new_file: bool = False
    is_deleted_file: bool = False

    @property
    def added_lines(self) -> list[int]:
        out: list[int] = []
        for h in self.hunks:
            out.extend(h.added_lines)
        return out


@dataclass(frozen=True)
class Symbol:
    """A function/method/class extracted from source."""

    qualname: str
    kind: str  # "function" | "class"
    start_line: int  # 1-based, inclusive
    end_line: int  # 1-based, inclusive
    signature: str
    docstring: str
    body_tokens: tuple[str, ...]  # normalized token stream, comments stripped
    source: str


@dataclass(frozen=True)
class SymbolChange:
    """One classified symbol-level change."""

    kind: ChangeKind
    path: str
    old_name: str | None
    new_name: str | None
    old_span: tuple[int, int] | None  # (start, end) in old file
    new_span: tuple[int, int] | None  # (start, end) in new file
    detail: str = ""


@dataclass
class Finding:
    """A review comment anchored to new-file lines."""

    path: str
    line: int
    end_line: int
    category: Category
    confidence: float
    message: str
    source: str  # "rule" | "llm"
    rule_id: str = ""

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "line": self.line,
            "end_line": self.end_line,
            "category": str(self.category),
            "confidence": round(self.confidence, 3),
            "message": self.message,
            "source": self.source,
            "rule_id": self.rule_id,
        }


@dataclass
class ReviewResult:
    """Full output of one review run."""

    findings: list[Finding] = field(default_factory=list)
    changes: list[SymbolChange] = field(default_factory=list)
    skipped_hunks: list[str] = field(default_factory=list)  # human-readable skip reasons
    llm_calls: int = 0
    tokens_sent: int = 0
    tokens_received: int = 0

    @property
    def estimated_cost_usd(self) -> float:
        """Rough cost at reference rates ($3/M input, $15/M output)."""
        return self.tokens_sent / 1e6 * 3.0 + self.tokens_received / 1e6 * 15.0
