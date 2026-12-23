"""Statute links in agent-facing citations.

``citations._statute`` links a section of the US Code to Axiom unless it is
given another URL. Axiom's resolver can answer a link with a section's
ancestor, such as the whole title, and the page there then holds no section
text (indep-24 #9). These tests prove, without the network:

- every ``_statute`` call in ``api/eggnest`` either names its own URL or
  builds an Axiom link to a section Axiom resolved exactly when last checked
  (``AXIOM_EXACT``), so a new citation to a section Axiom doesn't resolve
  exactly fails here until it gets a working URL or Axiom resolves it;
- a section links to Axiom as written, a dash as a hyphen (42 USC 1395w-113),
  which Axiom's resolver matches exactly since axiom.org#414;
- 26 USC 4974, for which Axiom's resolver returns only title 26 for now,
  links to the Legal Information Institute's copy.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from eggnest.citations import _statute
from eggnest.drawdown_us import MEDICARE_CITATIONS, REQUIRED_MINIMUM_CITATIONS

PACKAGE = Path(__file__).parents[1] / "eggnest"
AXIOM = "https://axiom.org/"

# Paths Axiom's resolver (https://axiom.org/api/axiom/resolve/<path>) matched
# exactly on 2026-11-17 (indep-24 verify-r1, f9_citations.log and
# f9_pages.log; 42/1395w-113 in fix-r1, t1_resolve.log). Add a path only
# after the resolver answers "match": "exact" for it.
AXIOM_EXACT = frozenset(
    {
        "us/statute/7/2017",
        "us/statute/26/1",
        "us/statute/26/21",
        "us/statute/26/22",
        "us/statute/26/24",
        "us/statute/26/25A",
        "us/statute/26/25B",
        "us/statute/26/25C",
        "us/statute/26/25D",
        "us/statute/26/25E",
        "us/statute/26/27",
        "us/statute/26/30D",
        "us/statute/26/32",
        "us/statute/26/55",
        "us/statute/26/63",
        "us/statute/26/86",
        "us/statute/26/151",
        "us/statute/26/401",
        "us/statute/26/1401",
        "us/statute/26/1411",
        "us/statute/26/3101",
        "us/statute/42/1382",
        "us/statute/42/1395r",
        # Exact by its hyphen since axiom.org#414; checked 2026-11-17.
        "us/statute/42/1395w-113",
        "us/statute/42/1786",
    }
)


def _is_statute_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    return name == "_statute"


def statute_calls(package: Path = PACKAGE) -> list[tuple[str, int, dict]]:
    """Each ``_statute`` call in the package: file, line and its arguments,
    which must be literals so this test can read them."""
    calls = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not _is_statute_call(node):
                continue
            where = f"{path.relative_to(package.parent)}:{node.lineno}"
            try:
                args = [ast.literal_eval(arg) for arg in node.args]
                kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords}
            except ValueError as error:
                raise AssertionError(
                    f"{where}: pass _statute literal arguments so this test can "
                    "check where it links"
                ) from error
            names = ["usc_title", "section", "title", "url"][: len(args)]
            calls.append(
                (where, node.lineno, {**dict(zip(names, args, strict=True)), **kwargs})
            )
    return calls


def test_the_scan_finds_the_known_calls():
    found = {(call["usc_title"], call["section"]) for _, _, call in statute_calls()}
    assert {("26", "4974"), ("42", "1395w-113"), ("26", "24"), ("7", "2017")} <= found
    assert len(found) >= 25


def test_every_statute_links_to_an_exact_axiom_section_or_its_own_url():
    for where, _, call in statute_calls():
        citation = _statute(**call)
        if call.get("url"):
            assert citation.url == call["url"], where
            continue
        assert citation.url.startswith(AXIOM), where
        path = citation.url.removeprefix(AXIOM)
        assert path in AXIOM_EXACT, (
            f"{where}: Axiom didn't resolve {path} exactly when last checked; "
            "pass _statute a url that holds the section's text, or check the "
            "resolver and add the path to AXIOM_EXACT"
        )


def test_a_new_citation_to_a_section_axiom_doesnt_resolve_exactly_fails(tmp_path):
    """The check above, on a package with one more call: 26 USC 4973, which
    Axiom resolves only to title 26."""
    module = tmp_path / "eggnest" / "extra.py"
    module.parent.mkdir()
    module.write_text(
        'from eggnest.citations import _statute\n\nX = _statute("26", "4973", "Excess contributions")\n'
    )
    (where, _, call), *_ = statute_calls(module.parent)
    path = _statute(**call).url.removeprefix(AXIOM)
    assert path == "us/statute/26/4973"
    assert path not in AXIOM_EXACT
    # The same call with a URL of its own passes.
    module.write_text(
        "from eggnest.citations import _statute\n\n"
        'X = _statute("26", "4973", "Excess contributions", '
        'url="https://www.law.cornell.edu/uscode/text/26/4973")\n'
    )
    (_, _, call), *_ = statute_calls(module.parent)
    assert _statute(**call).url == call["url"]


def test_a_call_with_arguments_the_scan_cant_read_fails(tmp_path):
    module = tmp_path / "eggnest" / "extra.py"
    module.parent.mkdir()
    module.write_text("SECTION = '1'\nX = _statute('26', SECTION, 'Tax rates')\n")
    with pytest.raises(AssertionError, match="literal arguments"):
        statute_calls(module.parent)


def test_the_excise_tax_links_to_the_legal_information_institute():
    excise = next(c for c in REQUIRED_MINIMUM_CITATIONS if c.source == "26 USC 4974")
    assert excise.url == "https://www.law.cornell.edu/uscode/text/26/4974"
    assert excise.id == "us:statutes/26/4974"


def test_part_d_links_to_axiom_by_its_hyphen_and_keeps_its_id():
    part_d = next(c for c in MEDICARE_CITATIONS if "1395w" in c.id)
    assert part_d.url == "https://axiom.org/us/statute/42/1395w-113"
    assert part_d.id == "us:statutes/42/1395w-113"
    assert part_d.source == "42 USC 1395w-113"


@pytest.mark.parametrize("section", ["1395w-113", "25A", "1"])
def test_a_section_links_as_written(section):
    assert (
        _statute("42", section, "x").url == f"https://axiom.org/us/statute/42/{section}"
    )
