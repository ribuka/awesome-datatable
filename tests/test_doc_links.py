"""Tests that the relative links of the documents lead to existing files and headings.

The documents are ``README.md``, ``AGENTS.md``, and every Markdown file under
``docs/``. Links to other sites are not checked.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).parents[1]
DOCUMENTS = (
    REPOSITORY / "README.md",
    REPOSITORY / "AGENTS.md",
    *sorted((REPOSITORY / "docs").rglob("*.md")),
)
FENCE = re.compile(r"^ *(`{3,}|~{3,}).*?^ *\1[`~]* *$", re.MULTILINE | re.DOTALL)
INLINE_CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
LINK = re.compile(r"""\]\(([^)\s]+)(?:\s+(?:"[^"]*"|'[^']*'))?\)|<img\b[^>]*?\bsrc="([^"]*)\"""")
HEADING = re.compile(r"^#{1,6} +(.+?) *$", re.MULTILINE)
EXTERNAL = ("http:", "https:", "mailto:")


def heading_ids(text: str) -> set[str]:
    """Return the IDs that GitHub gives the headings of a Markdown text.

    Parameters
    ----------
    text : str
        Markdown text.

    Returns
    -------
    set[str]
        Each heading in lower case, without punctuation, its spaces as
        ``-``; a repeated one ends in ``-1``, ``-2``, and so on.
    """
    ids: set[str] = set()
    for heading in HEADING.findall(FENCE.sub("", text)):
        shown = re.sub(r"<[^>]+>|\]\([^)]*\)", "", heading)
        base = re.sub(r"[^\w\- ]", "", shown.lower()).replace(" ", "-")
        candidate, repeats = base, 0
        while candidate in ids:
            repeats += 1
            candidate = f"{base}-{repeats}"
        ids.add(candidate)
    return ids


def broken_links(document: Path) -> list[str]:
    """Return the relative links of a document that lead nowhere.

    Parameters
    ----------
    document : Path
        Markdown file.

    Returns
    -------
    list[str]
        The links, as written, whose file or directory does not exist or
        whose ``#`` part is not a heading of the Markdown file they lead to.
        Links in code are not read.
    """
    text = INLINE_CODE.sub("", FENCE.sub("", document.read_text(encoding="utf-8")))
    broken = []
    for match in LINK.finditer(text):
        link = match[1] or match[2] or ""
        if link.startswith(EXTERNAL):
            continue
        path, _, anchor = link.partition("#")
        target = document.parent / path if path else document
        if not target.exists() or (
            anchor
            and target.suffix == ".md"
            and anchor not in heading_ids(target.read_text(encoding="utf-8"))
        ):
            broken.append(link)
    return broken


@pytest.mark.parametrize(
    "document", DOCUMENTS, ids=lambda path: path.relative_to(REPOSITORY).as_posix()
)
def test_every_relative_link_of_a_document_leads_somewhere(document: Path) -> None:
    """No document links to a missing file or heading."""
    assert broken_links(document) == []


@pytest.mark.parametrize(
    "link",
    [
        "other.md",
        "other.md#a-heading-of-it",
        "other.md#値の一覧2-3",
        "other.md#twice-1",
        "#here",
        "folder",
        "https://example.com/missing.md#x",
    ],
)
def test_a_link_to_something_that_exists_is_not_broken(tmp_path: Path, link: str) -> None:
    """Files, headings (also repeated or Japanese ones), directories, and other sites pass."""
    (tmp_path / "folder").mkdir()
    (tmp_path / "other.md").write_text(
        "# A `heading` of it!\n\n## 値の一覧（2-3）\n\n## Twice\n\n## Twice\n", encoding="utf-8"
    )
    document = tmp_path / "document.md"
    document.write_text(f"# Here\n\nSee [it]({link}).\n", encoding="utf-8")
    assert broken_links(document) == []


@pytest.mark.parametrize(
    "text",
    [
        "[it](missing.md)",
        "[it](missing.md#here)",
        '[it](missing.md "Title")',
        "[it](missing.md 'Title')",
        "[it](#missing)",
        "[it](document.md#twice-1)",
        "[it](document.md#in-code)",
        '<img src="missing.png" alt="">',
    ],
)
def test_a_link_to_something_missing_is_broken(tmp_path: Path, text: str) -> None:
    """A missing file, image, or heading is reported as the link is written."""
    document = tmp_path / "document.md"
    document.write_text(f"# Here\n\n```sh\n# In code\n```\n\n{text}\n", encoding="utf-8")
    links = broken_links(document)
    assert len(links) == 1
    assert links[0] in text


@pytest.mark.parametrize("text", ["`[it](missing.md)`", "```md\n[it](missing.md)\n```"])
def test_a_link_in_code_is_not_read(tmp_path: Path, text: str) -> None:
    """A link written as an example in code may lead nowhere."""
    document = tmp_path / "document.md"
    document.write_text(f"{text}\n", encoding="utf-8")
    assert broken_links(document) == []
