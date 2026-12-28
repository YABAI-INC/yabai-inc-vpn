"""Checks that the code does not get worse: python tools/quality.py

What was already too complex or too long when this began is written down in quality.json. It may
stay as it is, but not grow, and nothing new may join it. After making something better,
``--update`` writes the smaller numbers down. It never writes larger ones: allowing those is a
decision for a person, who changes quality.json by hand.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
KNOWN = Path(__file__).with_name("quality.json")
COMPLEX = 10  # Ways through one function.
LONG = 800  # Lines of one file of the program.
_SILENCERS = {"noqa": r"#\s*noqa", "skipped tests": r"pytest\.(?:mark\.)?(?:skip|xfail|importorskip)"}
_ADVICE = {
    "complex": "split the function, or make its cases data",
    "long": "move a part that stands on its own into another file",
    "silenced": "solve the cause instead",
}


def ruff(*words: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "ruff", *words], cwd=ROOT, capture_output=True, text=True)


def measure() -> dict[str, dict[str, int]]:
    """Everything above the limits, by where it is."""
    done = ruff(
        "check", "--select=C901", "--ignore-noqa", "--output-format=json", "--exit-zero",
        f"--config=lint.mccabe.max-complexity={COMPLEX}", ".",
    )  # fmt: skip
    if done.returncode:
        sys.exit(f"Ruff did not run. Is it installed (pip install -e .[dev])?\n{done.stderr}")
    functions: dict[str, int] = {}
    for found in json.loads(done.stdout):
        name, ways = re.match(r"`(.+)` is too complex \((\d+)", found["message"]).groups()
        place = f"{Path(found['filename']).relative_to(ROOT).as_posix()} {name}"
        functions[place] = max(int(ways), functions.get(place, 0))
    files = {
        path.relative_to(ROOT).as_posix(): path.read_text("utf-8")
        for folder in ("immersionvpn", "tests", "tools", "packaging")
        for path in (ROOT / folder).rglob("*.py")
        if path != Path(__file__)
    }
    lengths = {name: text.count("\n") for name, text in files.items() if name.startswith("immersionvpn/")}
    return {
        "complex": functions,
        "long": {name: lines for name, lines in lengths.items() if lines > LONG},
        "silenced": {
            kind: sum(len(re.findall(pattern, text)) for text in files.values())
            for kind, pattern in _SILENCERS.items()
        },
    }


def compare(now: dict[str, dict[str, int]], known: dict[str, dict[str, int]]) -> list[str]:
    """What is worse than it was."""
    limits = {"complex": COMPLEX, "long": LONG, "silenced": 0}
    return [
        f"{kind}: {place} is {number}, at most {known[kind].get(place, limits[kind])} allowed. "
        f"Please {_ADVICE[kind]}."
        for kind, places in now.items()
        for place, number in places.items()
        if number > known[kind].get(place, limits[kind])
    ]


def smaller(now: dict[str, dict[str, int]], known: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    """``known`` without what has been solved. Never larger than it was."""
    return {
        kind: {place: min(number, now[kind][place]) for place, number in places.items() if place in now[kind]}
        for kind, places in known.items()
    }


def main() -> int:
    now, known = measure(), json.loads(KNOWN.read_text("utf-8"))
    worse = compare(now, known)
    for line in worse:
        print(line)
    better = smaller(now, known)
    if better != known and "--update" in sys.argv:
        KNOWN.write_text(json.dumps(better, indent=2, sort_keys=True) + "\n", "utf-8", newline="\n")
        print("quality.json now has the smaller numbers.")
    elif better != known:
        print("Something got better. To keep it so: python tools/quality.py --update")
    if not worse:
        print("Not worse than before.")
    return bool(worse)


if __name__ == "__main__":
    sys.exit(main())
