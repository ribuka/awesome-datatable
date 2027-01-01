# instructions

- A repository for awesome-datatable: a polars table filtered, sorted, and paged on the server and shown with htmx.
- Always respond in Japanese.
- This repository is in development (0.x), and the applications that use it pin a version, so backward compatibility is not required. When you rename or move something, update every reference and delete the old name instead of leaving a compatibility layer, deprecated alias, or re-export behind.
  - When the public API (`__all__` of `awesome_datatable`), a template macro, a query parameter, or a CSS/JS name changes, update the docs (see "Component rules") and the tests in the same change.
- Coding rules for every language (keeping the code easy to change): [.agents/docs/common/coding.md](.agents/docs/common/coding.md)

## Working tree

- Do not edit, create, or delete tracked files on the local `main` branch unless the user explicitly asks for that edit on `main`.
  - Investigation-only requests are read-only: no file edits at all, except scratch files under `tmp/<task-name>/`.
  - If a code or doc change seems necessary, propose it and wait for instructions, or create a branch or worktree first.

## Component rules

- `docs/spec.md` holds the design of the large-table component (`awesome_datatable_large`) with its reasons, and the measurement results. Read the relevant sections before working on that component.
  - When you are making a change on a branch and a decision is made or a measurement is taken, update `docs/spec.md` in the same change.
  - For investigation, questions, or review requests, leave `docs/spec.md` unchanged and report findings in your reply (or an Issue comment).
- The package imports only the standard library, polars, and Jinja2 (`tests/test_table_imports.py`); it never depends on a web framework or on an application that uses it.
- The component loads no external resource (scripts, stylesheets, fonts, icons, or images from a CDN or any other URL).
  Keep icons as inline SVG in the templates or as files shipped in `static/` (`tests/test_no_external_resources.py`).
- `docs/` is the documentation of the components, one file per topic, listed in [README.md](README.md#docs) (the large table: [docs/large/README.md](docs/large/README.md#docs)); update the file of the topic whenever a component gains or changes a feature.

## Python

- Run Python through `uv run -m` (for example `uv run -m pytest`), not `python -m`: uv runs the project's locked environment, while `python` is whichever interpreter is on PATH.
- Coding rules: [.agents/docs/common/python.md](.agents/docs/common/python.md)
- The public API is the `__all__` of `awesome_datatable` (`tests/test_public_api.py`) and of `awesome_datatable_large`. The latter does not re-export `LargeTableReader`, so that an application can import the package without loading polars.

## Tests

- Adding or changing tests: [.agents/docs/common/testing.md](.agents/docs/common/testing.md)
- Running pytest (a targeted run, the Codex sandbox): [.agents/docs/common/pytest.md](.agents/docs/common/pytest.md)
- Adding, changing, or running the template tests or the E2E tests (how they are built, the demo app, the `table_config` marker): [docs/development.md](docs/development.md#development)

### Verification commands

- Run lint: `uv run -m ruff check .`
- Run type check: `uv run -m ty check`
- Run tests: `uv run -m pytest --tb=short -q`
- Run E2E tests (needs Chrome): `uv run -m pytest -m e2e -n 4 --tb=short -q`
- CI runs all of them on every pull request to main.
- Running the whole suite locally is fine. Do not repeat tests locally under load: do not start processes that only burn CPU, and do not repeat tests with more than 4 xdist workers.
  - Reason: the development PC has restarted unexpectedly during heavy work.
  - Allowed locally: repeating a test on its own without `-n`, and deterministic reproductions (such as delaying an event).

## Docs

- Writing READMEs and docs (read before editing any README.md, a file under docs/, AGENTS.md, or a file under .agents/docs/): [.agents/docs/common/docs.md](.agents/docs/common/docs.md)

## Github

- Commit: [.agents/docs/common/commit.md](.agents/docs/common/commit.md)
- Do not include session URLs in pull request descriptions.

### Applications that use this repository

- Applications depend on this repository through a git source pinned by their `uv.lock`.
- A change that an application needs is merged here first; the application then runs `uv lock --upgrade-package awesome-datatable` in its own pull request.

## Temporary files

- Create all temporary scripts and investigation files under `tmp/<task-name>/` at the repository root (one subdirectory per task), never directly in `tmp/`.
- When the task is complete, delete only the files you created, then the empty `tmp/<task-name>/` with `rmdir`. Leave `tmp/` itself and other subdirectories in place: other agents may be using them.
