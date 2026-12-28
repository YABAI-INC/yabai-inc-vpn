"""Run by Claude Code, see settings.json. "edit" is after each changed file, "stop" before Claude ends.

What is wrong goes back to Claude, which then puts it right. Without Ruff, this does nothing.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWN = [ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"]
PYTHON = str(next((path for path in OWN if path.exists()), sys.executable))


def run(*words: str) -> tuple[int, str]:
    done = subprocess.run([PYTHON, *words], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return done.returncode, (done.stdout + done.stderr).strip()


def edited(path: str) -> list[str]:
    file = Path(path).resolve()
    if file.suffix != ".py" or not file.is_file() or not file.is_relative_to(ROOT):
        return []
    # Unused imports stay for now: what uses them may be the next edit.
    code, said = run(
        "-m", "ruff", "check", "--fix", "--unfixable=F401", "--quiet", "--force-exclude", str(file)
    )
    run("-m", "ruff", "format", "--quiet", "--force-exclude", str(file))
    return [said] if code else []


def ending() -> list[str]:
    checks = [("-m", "ruff", "check", "--quiet", "."), ("-m", "ruff", "format", "--check", "--quiet", "."),
              ("tools/quality.py",)]  # fmt: skip
    return [said or f"Failed: {' '.join(words)}" for words in checks for code, said in [run(*words)] if code]


def main() -> int:
    given = json.load(sys.stdin)
    if run("-m", "ruff", "--version")[0]:
        return 0
    if sys.argv[1] == "edit":
        problems = edited(given.get("tool_input", {}).get("file_path", ""))
    elif given.get("stop_hook_active"):  # Said once already; do not go on forever.
        problems = []
    else:
        problems = ending()
    if problems:
        print("\n\n".join(problems), file=sys.stderr)
        return 2  # This is what makes Claude read it.
    return 0


if __name__ == "__main__":
    sys.exit(main())
