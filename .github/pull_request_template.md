<!-- One change per pull request. How to: CONTRIBUTING.md, "Open a pull request". -->

## What changes, and why

<!-- What was wrong or missing, and what happens now, for the person who uses Datalyst. -->

## How it was tested

<!-- The commands you ran and their results, and what you tried in the browser. Say what you did not test. -->

## Checklist

- [ ] `uv run ruff check . && uv run ruff format --check .` passes
- [ ] `uv run pytest tests/unit -q -n 4` passes
- [ ] The integration tests of what I changed pass
- [ ] New behaviour has a test. For a bug fix, the test fails without the fix
- [ ] The documentation is up to date
- [ ] I looked at it in the browser, or people don't see this change
- [ ] There are no passwords, keys or private data in the code, the tests or the screenshots
