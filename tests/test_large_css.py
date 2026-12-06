"""Tests that large_table.css shares the look of the htmx table through the --dt-* variables.

The CSS is read with regular expressions (no CSS parser is a dependency):
both files keep their rules flat, with at most one ``@media`` around them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from awesome_datatable import STATIC_DIR as TABLE_STATIC_DIR
from awesome_datatable_large import STATIC_DIR as LARGE_STATIC_DIR

LIGHT = ("", ":where(.dt-root)")
DARK = (
    "@media (prefers-color-scheme: dark)",
    ':where(.dt-root:not([data-dt-theme="light"], [data-dt-theme="light"] *))',
)
THEME_DARK = ("", ':where(.dt-root[data-dt-theme="dark"], [data-dt-theme="dark"] .dt-root)')
REDUCED_MOTION = ("@media (prefers-reduced-motion: reduce)", ":where(.dt-root)")
# Where the htmx table keeps the defaults of the shared variables.
SHARED_BLOCKS = {
    "light": LIGHT,
    "dark": DARK,
    "theme-dark": THEME_DARK,
    "reduced-motion": REDUCED_MOTION,
}
# Where large_table.css keeps the defaults of its own --dt-large-* variables.
LARGE_BLOCK = ("", ":where(.dt-large, .dt-large-column-index)")
LARGE_PREFIX = "--dt-large-"

# Color keywords that are not a color of their own.
ALLOWED_COLOR_WORDS = frozenset({"transparent", "currentcolor", "inherit"})
# CSS named colors and system colors, separated by white space.
COLOR_NAME_TEXT = """
    aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond
    blue blueviolet brown burlywood cadetblue chartreuse chocolate coral
    cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
    darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
    darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey
    darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
    firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod
    gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
    lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
    lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
    lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue
    lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue
    mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen
    mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin
    navajowhite navy oldlace olive olivedrab orange orangered orchid
    palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru
    pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown
    salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray
    slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet
    wheat white whitesmoke yellow yellowgreen
    accentcolor accentcolortext activetext buttonborder buttonface buttontext
    canvas canvastext field fieldtext graytext highlight highlighttext linktext
    mark marktext selecteditem selecteditemtext visitedtext
"""
COLOR_NAMES = frozenset(COLOR_NAME_TEXT.split())
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
COLOR_FUNCTION = re.compile(
    r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix|light-dark)\(", re.IGNORECASE
)
# A word standing alone, not a part of a hyphenated name such as a variable.
WORD = re.compile(r"(?<![\w-])[A-Za-z]+(?![\w(-])")
VARIABLE_USE = re.compile(r"var\(\s*(--dt-[\w-]+)")


@dataclass(frozen=True)
class Rule:
    """A style rule of a style sheet.

    Attributes
    ----------
    media : str
        Prelude of the ``@media`` around the rule, or ``""``.
    selector : str
        Selector of the rule.
    declarations : dict[str, str]
        Value of each property, in the order written.
    """

    media: str
    selector: str
    declarations: dict[str, str]

    @property
    def block(self) -> tuple[str, str]:
        """Return the media and the selector, the key of a block of defaults."""
        return (self.media, self.selector)


def _squeeze(text: str) -> str:
    """Return a text with its runs of white space made one space, trimmed."""
    return " ".join(text.split())


def parse_rules(css: str) -> list[Rule]:
    """Read the style rules of a style sheet.

    Parameters
    ----------
    css : str
        Text of the style sheet, whose rules are flat or inside one at-rule.

    Returns
    -------
    list[Rule]
        The rules in order, comments removed and white space squeezed.
    """
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    rules: list[Rule] = []
    open_preludes: list[str] = []
    start = 0
    for brace in re.finditer(r"[{}]", text):
        chunk = text[start : brace.start()]
        start = brace.end()
        if brace.group() == "{":
            open_preludes.append(_squeeze(chunk))
            continue
        selector = open_preludes.pop()
        if selector.startswith("@"):
            continue
        declarations = {}
        for declaration in chunk.split(";"):
            name, colon, value = declaration.partition(":")
            if colon:
                declarations[name.strip()] = _squeeze(value)
        media = open_preludes[-1] if open_preludes else ""
        rules.append(Rule(media, selector, declarations))
    return rules


def defaults(rules: list[Rule], block: tuple[str, str]) -> dict[str, str]:
    """Return the variables a block of defaults declares.

    Parameters
    ----------
    rules : list[Rule]
        Rules of a style sheet.
    block : tuple[str, str]
        Media and selector of the block.

    Returns
    -------
    dict[str, str]
        Value of each ``--dt-*`` variable the rules of the block declare;
        empty when the style sheet has no such block.
    """
    return {
        name: value
        for rule in rules
        if rule.block == block
        for name, value in rule.declarations.items()
        if name.startswith("--dt-")
    }


def literal_colors(css: str) -> list[str]:
    """Find colors written without a variable outside the blocks of defaults.

    Parameters
    ----------
    css : str
        Text of a style sheet.

    Returns
    -------
    list[str]
        ``<selector> { <property>: <value> }`` for each declaration outside
        the blocks of defaults whose value holds a hexadecimal color, a color
        function, or a color name other than ``transparent``,
        ``currentColor``, and ``inherit``.
    """
    default_blocks = {*SHARED_BLOCKS.values(), LARGE_BLOCK}
    found = []
    for rule in parse_rules(css):
        if rule.block in default_blocks:
            continue
        for name, value in rule.declarations.items():
            words = {word.lower() for word in WORD.findall(value)} - ALLOWED_COLOR_WORDS
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value) or words & COLOR_NAMES:
                found.append(f"{rule.selector} {{ {name}: {value} }}")
    return found


@pytest.fixture(scope="module")
def table_css() -> str:
    """Return the text of the htmx table's datatable.css."""
    return (TABLE_STATIC_DIR / "datatable.css").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def large_css() -> str:
    """Return the text of large_table.css."""
    return (LARGE_STATIC_DIR / "large_table.css").read_text(encoding="utf-8")


def _shared(variables: set[str]) -> set[str]:
    """Return the variables without the large table's own ``--dt-large-*``."""
    return {name for name in variables if not name.startswith(LARGE_PREFIX)}


@pytest.mark.parametrize("block", SHARED_BLOCKS)
def test_defaults_match_the_htmx_table(table_css: str, large_css: str, block: str) -> None:
    """Every default of large_table.css has the value of datatable.css's same block."""
    table = defaults(parse_rules(table_css), SHARED_BLOCKS[block])
    large = defaults(parse_rules(large_css), SHARED_BLOCKS[block])
    shared = {name: value for name, value in large.items() if not name.startswith(LARGE_PREFIX)}

    assert shared == {name: table.get(name) for name in shared}


def test_the_blocks_of_the_htmx_table_are_found(table_css: str) -> None:
    """The reader finds datatable.css's blocks, so the comparisons are not empty."""
    rules = parse_rules(table_css)

    for block in SHARED_BLOCKS.values():
        assert defaults(rules, block), block


def test_used_variables_have_the_defaults_of_the_htmx_table(table_css: str, large_css: str) -> None:
    """The shared variables used have light defaults, and dark ones where the htmx table has them."""
    table_rules = parse_rules(table_css)
    large_rules = parse_rules(large_css)
    used = _shared(set(VARIABLE_USE.findall(re.sub(r"/\*.*?\*/", "", large_css, flags=re.DOTALL))))

    assert used <= set(defaults(table_rules, LIGHT))
    for block in SHARED_BLOCKS.values():
        table = set(defaults(table_rules, block))
        assert set(defaults(large_rules, block)) == table & used, block


def test_large_variables_have_defaults(large_css: str) -> None:
    """The ``--dt-large-*`` variables used have defaults in their own block, and only there."""
    rules = parse_rules(large_css)
    text = re.sub(r"/\*.*?\*/", "", large_css, flags=re.DOTALL)
    used = {name for name in VARIABLE_USE.findall(text) if name.startswith(LARGE_PREFIX)}

    assert used
    assert set(defaults(rules, LARGE_BLOCK)) == used
    for block in SHARED_BLOCKS.values():
        assert not {name for name in defaults(rules, block) if name.startswith(LARGE_PREFIX)}


def test_variables_are_declared_only_in_the_blocks_of_defaults(large_css: str) -> None:
    """No other rule of large_table.css sets a variable."""
    default_blocks = {*SHARED_BLOCKS.values(), LARGE_BLOCK}

    assert [
        (rule.selector, name)
        for rule in parse_rules(large_css)
        if rule.block not in default_blocks
        for name in rule.declarations
        if name.startswith("--")
    ] == []


def test_no_literal_colors(large_css: str) -> None:
    """Outside the blocks of defaults, large_table.css writes colors only as var(--dt-*)."""
    assert literal_colors(large_css) == []


@pytest.mark.parametrize(
    "css",
    [
        ".a { color: #fff; }",
        ".a { background: #1a73e8cc; }",
        ".a { border: 1px solid rgb(0 0 0); }",
        ".a { box-shadow: 0 0 1px rgba(0, 0, 0, 0.5); }",
        ".a { fill: hsl(0 0% 50%); }",
        ".a { outline-color: Red; }",
        ".a { background: var(--dt-bg, white); }",
        ".a { color: CanvasText; }",
        "@media (prefers-color-scheme: dark) { .a { color: #000; } }",
        ':where(.dt-root.dt-large) { --dt-fg: #000; }',
    ],
)
def test_literal_colors_are_found(css: str) -> None:
    """A color written without a variable outside the blocks of defaults is found."""
    assert len(literal_colors(css)) == 1


@pytest.mark.parametrize(
    "css",
    [
        ".a { color: var(--dt-fg); background: transparent; }",
        ".a { fill: currentColor; color: inherit; }",
        ".a { border-bottom: 1px solid var(--dt-border); box-shadow: inset 0 -2px 0 var(--dt-accent); }",
        ".a { font-family: var(--dt-mono-font); text-align: left; }",
        ":where(.dt-root) { --dt-fg: #1f2328; --dt-menu-shadow: 0 4px 16px rgb(0 0 0 / 0.15); }",
        (
            '@media (prefers-color-scheme: dark) { :where(.dt-root:not([data-dt-theme="light"], '
            '[data-dt-theme="light"] *)) { --dt-fg: #e6edf3; } }'
        ),
        ':where(.dt-root[data-dt-theme="dark"], [data-dt-theme="dark"] .dt-root) { --dt-fg: #e6edf3; }',
        "/* color: red; */ .a { color: var(--dt-muted); }",
    ],
)
def test_colors_through_variables_pass(css: str) -> None:
    """Variables, the allowed keywords, the blocks of defaults, and comments pass."""
    assert literal_colors(css) == []
