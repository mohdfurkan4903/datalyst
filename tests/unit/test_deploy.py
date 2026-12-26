"""The Docker files in ``deploy``."""

import subprocess
from pathlib import Path

import pytest
import yaml

COMPOSE = Path(__file__).parents[2] / "deploy" / "compose.yaml"


@pytest.mark.parametrize(
    ("programs", "started"),
    [
        (["sleep", "pocket-tts"], "pocket-tts serve --host 0.0.0.0 --port 8200"),
        (["sleep"], "sleep infinity"),
    ],
)
def test_an_image_without_the_voice_still_starts(tmp_path, programs, started):
    """A service that can't start stops all the others from starting."""
    for name in programs:
        program = tmp_path / name
        program.write_text(f'#!/bin/sh\necho "{name} $@"\n')
        program.chmod(0o755)
    voice = yaml.safe_load(COMPOSE.read_text())["services"]["voice"]
    assert voice["entrypoint"] == ["sh", "-c"]
    done = subprocess.run(
        ["/bin/sh", "-c", *voice["command"]],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert done.stdout.splitlines()[-1] == started
