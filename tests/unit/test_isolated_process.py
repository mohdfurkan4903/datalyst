"""What a library prints never ends up in the answer of a locked process."""

import json

import pytest

from datalyst.core import isolated

PRINTS_WHILE_IT_LOADS = """
import json, os, sys

os.write(1, b"2026-12-26 a library in another language\\n")
print("a library in Python")


def main(arguments, answers):
    os.write(1, b"2026-12-26 and again\\n")
    for line in sys.stdin:
        answers.write(json.dumps({"told": json.loads(line), "with": arguments}).encode())
        answers.write(b"\\n")
        answers.flush()
    sys.exit(3)
"""


@pytest.fixture
def module(tmp_path, monkeypatch):
    (tmp_path / "talkative.py").write_text(PRINTS_WHILE_IT_LOADS)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    return "talkative"


def test_of_one_answer(module):
    done = isolated.run(module, ["a"], {"n": 1}, 20)
    assert json.loads(done.stdout) == {"told": {"n": 1}, "with": ["a"]}
    assert done.returncode == 3
    assert b"a library in Python" in done.stderr and b"and again" in done.stderr


def test_of_one_answer_after_the_other(module):
    helper = isolated.Helper(module, {"n": 0})
    try:
        assert helper.ask({"n": 1}, 20)["told"] == {"n": 0}
        assert helper.ask({"n": 2}, 20)["told"] == {"n": 1}
    finally:
        helper.end()
