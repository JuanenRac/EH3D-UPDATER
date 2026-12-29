#!/usr/bin/env python3
# =============================================================================
# EH3D-UPDATER - tools/check_test_count.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Checks the number of tests that the README files state against what `pytest` ran.

    python -m pytest tests -q | tee pytest.log
    python tools/check_test_count.py pytest.log

The figure is the number of tests that passed in the last line of the log. The log must be the one of the whole suite with the
window installed and with no sibling checkout next to the repository, as the CI runs it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README_FILES = ("README.md", "README_spa.md", "README_fra.md", "README_ita.md", "README_deu.md", "README_zho.md", "README_jpn.md", "README_por.md")
PLACES = 4


def measured(log: str) -> int:
    """The tests that passed. A log without the last line of pytest or with a failure is not a measurement."""
    found = re.findall(r"(?m)^(?:=+ )?(\d+) passed", log)
    if not found or re.search(r"(?m)\b\d+ (?:failed|error)", log):
        raise ValueError("the log has no line of tests passed, or it has tests that failed")
    return int(found[-1])


def problems(total: int, readmes: dict[str, str]) -> list[str]:
    """What is wrong with the README files for a measured total."""
    out = []
    for name, text in readmes.items():
        times = len(re.findall(rf"(?<!\d){total}(?!\d)", text))
        if f"| {total} |" not in text or times < PLACES:
            out.append(f"{name}: does not state {total} tests in At a glance and in {PLACES} places")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: check_test_count.py LOG", file=sys.stderr)
        return 2
    try:
        total = measured(Path(argv[0]).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as error:
        print(f"TEST_COUNT=FAIL {error}")
        return 1
    found = problems(total, {name: (ROOT / name).read_text(encoding="utf-8") for name in README_FILES})
    for problem in found:
        print(problem)
    print(f"TEST_COUNT={'FAIL' if found else 'PASS'} measured={total}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
