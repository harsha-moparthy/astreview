"""LLM review providers.

`Provider` is the seam: the pipeline hands it a prompt and expects a JSON list
of findings back. Three implementations:

- `MockProvider`  -- canned responses for unit tests.
- `HeuristicProvider` -- deterministic pattern-based stand-in so the full
  pipeline, eval harness, and CI run offline with zero keys. Findings it
  produces are intentionally the kind an LLM catches and rules do not.
- `OpenAICompatProvider` -- any OpenAI-compatible chat endpoint via httpx.

Token counts are estimated at 4 chars/token (documented approximation; the
eval reports relative cost between pipeline and baseline, not invoices).
"""

from __future__ import annotations

import json
import os
import re
from typing import Protocol

from .model import Category, Finding

SYSTEM_PROMPT = """You are a precise code reviewer. You receive one diff hunk \
plus surrounding context. Report only findings you are confident about; a muted \
bot helps nobody, and false positives get bots muted. Respond with a JSON array, \
each element: {"line": <new-file line>, "end_line": <line>, "category": \
"bug|error_handling|security|performance|maintainability", "confidence": <0..1>, \
"message": "<one concise sentence>"}. Return [] when nothing rises to comment level."""

_VALID_CATEGORIES = {str(c) for c in Category}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str:
        """Return the model's raw text response."""
        ...


class MockProvider:
    """Returns queued responses in order; repeats the last one when exhausted."""

    name = "mock"

    def __init__(self, responses: list[str] | None = None) -> None:
        self._responses = responses or ["[]"]
        self._i = 0
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        resp = self._responses[min(self._i, len(self._responses) - 1)]
        self._i += 1
        return resp


# (regex, category, confidence, message) -- patterns an LLM reviewer plausibly
# flags and the mechanical rules deliberately do not cover.
_HEURISTIC_PATTERNS: tuple[tuple[re.Pattern[str], Category, float, str], ...] = (
    (
        re.compile(r"except Exception\b(?!.*log)", re.IGNORECASE),
        Category.ERROR_HANDLING,
        0.6,
        "Broad `except Exception` may hide unrelated failures; narrow it or re-raise.",
    ),
    (
        re.compile(r"/\s*len\("),
        Category.BUG,
        0.65,
        "Division by `len(...)` raises ZeroDivisionError on empty input; guard it.",
    ),
    (
        re.compile(r"\bopen\((?!.*\bwith\b)"),
        Category.MAINTAINABILITY,
        0.55,
        "`open()` outside a `with` block can leak the file handle on error paths.",
    ),
    (
        re.compile(r"range\(len\("),
        Category.MAINTAINABILITY,
        0.5,
        "`range(len(...))` indexing; iterate directly or use `enumerate`.",
    ),
    (
        re.compile(r"time\.sleep\("),
        Category.PERFORMANCE,
        0.5,
        "Blocking `time.sleep` in library code; consider backoff or async waits.",
    ),
    (
        re.compile(r"\+ ?str\(|str\(.*\) ?\+"),
        Category.MAINTAINABILITY,
        0.4,
        "Manual string concatenation; an f-string is clearer and less error-prone.",
    ),
    (
        re.compile(r"\[\s*-?\d+\s*\]\s*$"),
        Category.BUG,
        0.45,
        "Hard index into a sequence; raises IndexError when the sequence is empty.",
    ),
)


class HeuristicProvider:
    """Deterministic offline reviewer used for tests, demos, and the eval harness."""

    name = "heuristic"

    def complete(self, system: str, user: str) -> str:
        findings: list[dict] = []
        for numbered in _iter_numbered_lines(user):
            line_no, text = numbered
            for pattern, category, confidence, message in _HEURISTIC_PATTERNS:
                if pattern.search(text):
                    findings.append(
                        {
                            "line": line_no,
                            "end_line": line_no,
                            "category": str(category),
                            "confidence": confidence,
                            "message": message,
                        }
                    )
        return json.dumps(findings)


_NUMBERED_RE = re.compile(r"^\s*(\d+)\s*\|(.*)$")


def _iter_numbered_lines(prompt: str) -> list[tuple[int, str]]:
    """Extract `N | code` lines the pipeline embeds in prompts."""
    out: list[tuple[int, str]] = []
    for raw in prompt.splitlines():
        m = _NUMBERED_RE.match(raw)
        if m:
            out.append((int(m.group(1)), m.group(2)))
    return out


class OpenAICompatProvider:
    """Chat-completions client for any OpenAI-compatible endpoint."""

    name = "openai"

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.model = model or os.environ.get("ASTREVIEW_MODEL", "gpt-4o-mini")
        self.base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.timeout = timeout
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is not set; use --provider heuristic for offline")

    def complete(self, system: str, user: str) -> str:
        import httpx

        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


def get_provider(name: str) -> Provider:
    if name == "mock":
        return MockProvider()
    if name == "heuristic":
        return HeuristicProvider()
    if name == "openai":
        return OpenAICompatProvider()
    raise ValueError(f"unknown provider: {name}")


def parse_findings(path: str, raw: str, valid_lines: set[int] | None = None) -> list[Finding]:
    """Parse a model response into Findings, dropping malformed entries.

    Models wrap JSON in prose or fences often enough that this extracts the
    first JSON array found. Findings outside `valid_lines` (when given) are
    dropped: an anchor the diff never touched is a hallucinated location.
    """
    text = raw.strip()
    if not text.startswith("["):
        m = re.search(r"\[.*\]", text, re.DOTALL)
        if m is None:
            return []
        text = m.group(0)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []

    findings: list[Finding] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            line = int(item["line"])
            category = str(item.get("category", "maintainability"))
            confidence = float(item.get("confidence", 0.5))
            message = str(item["message"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if category not in _VALID_CATEGORIES or not message:
            continue
        if valid_lines is not None and line not in valid_lines:
            continue
        end_line = int(item.get("end_line", line))
        findings.append(
            Finding(
                path=path,
                line=line,
                end_line=max(line, end_line),
                category=Category(category),
                confidence=min(1.0, max(0.0, confidence)),
                message=message,
                source="llm",
            )
        )
    return findings
