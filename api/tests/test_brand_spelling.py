"""The product name is Eggnest, with a lowercase n.

This test scans tracked UTF-8 text for the old camel-case spelling.
The identifiers ``EggNestSync`` and ``TestEggNestSync`` keep their spelling.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
OLD_SPELLING = "Egg" + "Nest"  # split so this file doesn't flag itself
KEPT_IDENTIFIERS = re.compile(rf"\b(?:Test)?{OLD_SPELLING}Sync\b")


def _tracked_files() -> list[Path]:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("not running inside a git checkout")
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, stdout=subprocess.PIPE, check=True
    )
    names = result.stdout.decode("utf-8", "surrogateescape").split("\0")
    return [REPO_ROOT / name for name in names if name]


def _uses_old_spelling(line: str) -> bool:
    return OLD_SPELLING in KEPT_IDENTIFIERS.sub(" ", line)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("References: EggNestSync and TestEggNestSync.", False),
        (f"Introducing {OLD_SPELLING}Syncing.", True),
        (f"Use EggNestSync with {OLD_SPELLING}.", True),
    ],
)
def test_old_spelling_detection(line, expected):
    assert _uses_old_spelling(line) is expected


def test_product_name_is_spelled_eggnest():
    offenders = []
    for path in _tracked_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # binary, deleted or unreadable: no brand text to check
        for number, line in enumerate(text.splitlines(), start=1):
            if _uses_old_spelling(line):
                where = path.relative_to(REPO_ROOT)
                offenders.append(f"{where}:{number}: {line.strip()}")
    message = f"Write Eggnest, not {OLD_SPELLING}, in text people read:"
    assert not offenders, "\n".join([message, *offenders])
