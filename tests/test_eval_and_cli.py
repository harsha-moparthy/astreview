import json
import subprocess
import sys
from pathlib import Path

import pytest

from astreview.evalharness import load_corpus, render_report, run_eval
from astreview.llm import HeuristicProvider

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "bench" / "corpus"


@pytest.fixture(scope="module")
def corpus():
    if not any(CORPUS.glob("*.json")):
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_corpus.py")], check=True
        )
    return load_corpus(CORPUS)


def test_corpus_loads_with_labels(corpus):
    assert len(corpus) >= 10
    labeled = [c for c in corpus if c.bugs]
    benign = [c for c in corpus if not c.bugs]
    assert len(labeled) >= 6
    assert len(benign) >= 3  # renames/formatting/docstrings: FP honeypots


def test_eval_pipeline_beats_baseline_precision(corpus):
    report = run_eval(corpus, HeuristicProvider())
    p, b = report["pipeline"], report["baseline"]
    assert p["precision"] > b["precision"], report
    assert p["recall"] >= 0.7, report
    assert p["tokens_sent"] < b["tokens_sent"], report


def test_eval_report_renders(corpus):
    report = run_eval(corpus, HeuristicProvider())
    md = render_report(report)
    assert "| precision |" in md
    assert "Per case" in md


def test_cli_review_json(tmp_path, corpus):
    case = next(c for c in corpus if c.name == "01-mutable-default")
    old_dir, new_dir = tmp_path / "old", tmp_path / "new"
    for files, root in ((case.old_files, old_dir), (case.new_files, new_dir)):
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "astreview.cli",
            "review",
            "--old",
            str(old_dir),
            "--new",
            str(new_dir),
            "--provider",
            "heuristic",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert any(f["rule_id"] == "mutable-default-arg" for f in payload["findings"])


def test_cli_semdiff(tmp_path):
    old_dir, new_dir = tmp_path / "old", tmp_path / "new"
    old_dir.mkdir()
    new_dir.mkdir()
    (old_dir / "a.py").write_text("def make(x):\n    return x\n")
    (new_dir / "a.py").write_text("def build(x):\n    return x\n")
    proc = subprocess.run(
        [sys.executable, "-m", "astreview.cli", "semdiff",
         "--old", str(old_dir), "--new", str(new_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "pure_rename" in proc.stdout
