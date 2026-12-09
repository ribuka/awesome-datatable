# instructions

- A repository for awesome-datatable: a polars table filtered, sorted, and paged on the server and shown with htmx.
- Always respond in Japanese.
- This repository is in development (0.x); backward compatibility is NOT required.
  - NEVER add or keep compatibility layers, deprecated aliases, or re-exports for old import paths.
  - When the public API (`__all__` of `awesome_datatable`), a template macro, a query parameter, or a CSS/JS name changes, update `README.md` and the tests in the same change.
- Coding rules for every language (keeping the code easy to change): [.agents/docs/common/coding.md](.agents/docs/common/coding.md)

## Working tree

- NEVER edit, create, or delete tracked files on the local `main` branch unless the user explicitly asks for that edit on `main`.
  - Investigation-only requests are read-only: no file edits at all, except scratch files under `tmp/<task-name>/`.
  - If a code or doc change seems necessary, propose it and wait for instructions, or create a branch or worktree first.

## Component rules

- `docs/spec.md` holds the design of the large-table component (`awesome_datatable_large`) with its reasons, and the measurement results. Read the relevant sections before working on that component.
  - When you are making a change on a branch and a decision is made or a measurement is taken, update `docs/spec.md` in the same change.
  - For investigation, questions, or review requests, do NOT edit `docs/spec.md`. Report findings in your reply (or an Issue comment) instead.
- The package imports only the standard library, polars, and Jinja2 (`tests/test_table_imports.py`); it never depends on a web framework or on an application that uses it.
- The component loads no external resource (scripts, stylesheets, fonts, icons, or images from a CDN or any other URL).
  Keep icons as inline SVG in the templates or as files shipped in `static/` (`tests/test_no_external_resources.py`).
- `README.md` is the documentation of the component; update it whenever the component gains or changes a feature.

## Python

- Always use `uv run -m`.
- NEVER use `python -m`.
- Coding rules: [.agents/docs/common/python.md](.agents/docs/common/python.md), with these exceptions for this repository:
  - The `__init__.py` of `awesome_datatable` and of `awesome_datatable_large` is a thin, explicit re-export of the package's public API (`__all__`; `tests/test_public_api.py`). Keep every other module's names imported from the module that defines them.
  - ruff here checks the rule groups in `[tool.ruff.lint]` of `pyproject.toml` (`tests/test_lint_config.py`), not the complexity limits, `RUF100`, or `ARG` that python.md's "Lint" section describes.

## Tests

- Adding or changing tests: [.agents/docs/common/testing.md](.agents/docs/common/testing.md)
- Running pytest (a targeted run, the Codex sandbox): [.agents/docs/common/pytest.md](.agents/docs/common/pytest.md)
- Adding, changing, or running the template tests or the E2E tests (how they are built, the demo app, the `table_config` marker): "Development" in [README.md](README.md#development)

### Verification commands

- Run lint: `uv run -m ruff check .`
- Run tests: `uv run -m pytest --tb=short -q`
- Run E2E tests (needs Chrome): `uv run -m pytest -m e2e -n logical --tb=short -q`
- CI runs all of them on every pull request to main.

## Docs

- Writing READMEs and docs (read before editing any README.md, a file under docs/, AGENTS.md, or a file under .agents/docs/): [.agents/docs/common/docs.md](.agents/docs/common/docs.md)
  - Exception: the root `README.md` is the full reference of the component (see "Component rules"), not the three-part README that docs.md describes.

## Github

- Commit: [.agents/docs/common/commit.md](.agents/docs/common/commit.md)
- NEVER include session URLs in pull request descriptions.

### Applications that use this repository

- Applications depend on this repository through a git source pinned by their `uv.lock`.
- A change that an application needs is merged here first; the application then runs `uv lock --upgrade-package awesome-datatable` in its own pull request.

## Temporary files

- Create all temporary scripts and investigation files under `tmp/<task-name>/` at the repository root (one subdirectory per task), never directly in `tmp/`.
- When the task is complete, delete only the files you created, then the empty `tmp/<task-name>/` with `rmdir`. NEVER delete `tmp/` itself or other subdirectories: other agents may be using them.
