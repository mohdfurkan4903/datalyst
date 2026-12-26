"""The start of a process of its own (core/isolated.py): python -m
datalyst.core.isolated_process <module> <arguments>

Its answer goes out over the standard output, and nothing else may: also a library
that isn't written in Python prints there now and then, some while they load. So this
comes before the module is imported."""

import importlib
import os
import sys
from typing import IO

STANDARD_OUTPUT, STANDARD_ERROR = 1, 2


def main() -> None:
    module, *arguments = sys.argv[1:]
    with _keep_for_answers() as answers:
        importlib.import_module(module).main(arguments, answers)


def _keep_for_answers() -> IO[bytes]:
    """The way out for answers. Whatever is printed from now on goes to the errors."""
    answers = os.fdopen(os.dup(STANDARD_OUTPUT), "wb")
    os.dup2(STANDARD_ERROR, STANDARD_OUTPUT)
    return answers


if __name__ == "__main__":
    main()
