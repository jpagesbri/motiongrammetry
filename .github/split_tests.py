"""Divides the test files into groups that GitHub runs at the same time (workflows/tests.yml), and checks
afterwards that together they ran everything. Standard library only.

    split_tests.py files K N        the test files of group K (1 to N), one per line
    split_tests.py check DIR        the groups' junit.xml files under DIR: every test file ran, no test
                                    ran twice, no browser test was skipped
    split_tests.py measure DIR      write test-seconds.json from those files, to even the groups out again

A file is never divided: its tests share what they prepare. Files are placed by the seconds in
test-seconds.json, the longest first, each into the group with the least so far. A file that is not in there
yet counts as an average one, so a new file always runs; it only makes the groups a little less even.
"""

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECONDS = Path(__file__).with_name("test-seconds.json")


def test_files(root: Path = ROOT) -> list[str]:
    """Every file pytest would collect (testpaths and names as in pyproject.toml)."""
    return sorted(p.relative_to(root).as_posix() for p in (root / "tests").rglob("test_*.py"))


def groups(files: list[str], seconds: dict[str, float], n: int) -> list[list[str]]:
    known = [seconds[f] for f in files if f in seconds]
    average = sum(known) / len(known) if known else 1.0
    out, load = [[] for _ in range(n)], [0.0] * n
    for f in sorted(files, key=lambda f: (-seconds.get(f, average), f)):
        k = load.index(min(load))
        out[k].append(f)
        load[k] += seconds.get(f, average)
    return [sorted(g) for g in out]


def ran(folder: Path, files: list[str]) -> list[tuple[str, str, float, bool]]:
    """(file, test, seconds, skipped) for each test in the groups' results. An expected failure is not a skip."""
    module = {f[:-3].replace("/", "."): f for f in files}
    out = []
    for xml in sorted(folder.rglob("junit.xml")):
        for c in ET.parse(xml).iter("testcase"):
            where = c.get("classname") or c.get("name") or ""
            name = next((m for m in module if where == m or where.startswith(m + ".")), None)  # m.Class for a method
            out.append((module.get(name, where), f"{where}::{c.get('name')}", float(c.get("time") or 0),
                        any(s.get("type") != "pytest.xfail" for s in c.iter("skipped"))))
    return out


def problems(files: list[str], tests: list[tuple[str, str, float, bool]]) -> list[str]:
    seen = {f for f, *_ in tests}
    return ([f"did not run: {f}" for f in files if f not in seen]
            + [f"ran {k} times: {t}" for t, k in Counter(t for _, t, *_ in tests).items() if k > 1]
            + [f"browser test skipped: {t}" for f, t, _, skipped in tests if skipped and f.startswith("tests/browser/")])


def main(args: list[str]) -> int:
    files = test_files()
    if len(args) == 3 and args[0] == "files" and 1 <= int(args[1]) <= int(args[2]):
        print(*groups(files, json.loads(SECONDS.read_text()), int(args[2]))[int(args[1]) - 1], sep="\n")
        return 0
    if len(args) == 2 and args[0] in ("check", "measure"):
        tests = ran(Path(args[1]), files)
        bad = problems(files, tests)
        print(f"{len(tests)} tests in {len(files)} files, {sum(f.startswith('tests/browser/') for f, *_ in tests)} of them in the browser")
        print(*bad, sep="\n")
        if args[0] == "measure" and not bad:
            total = Counter()
            for f, _, s, _ in tests:
                total[f] += s
            SECONDS.write_text(json.dumps({f: round(total[f], 1) for f in files}, indent=1) + "\n")
        return 1 if bad else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
