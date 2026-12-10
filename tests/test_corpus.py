"""Independent AI-generated corpus (Codex), reviewed: every text must compile exactly to its expected rule."""
import json
import pathlib

import pytest

from app.compiler import compile_text
from tests.corpus_check import norm

CORPUS = json.loads((pathlib.Path(__file__).parent / "data" / "codex_corpus.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("item", CORPUS, ids=[str(i) for i in range(len(CORPUS))])
def test_corpus(item):
    assert norm(compile_text(item["text"])) == norm(item["expected"])
