""".github/split_tests.py: the test files are divided into groups for GitHub, and none may get lost."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "split_tests.py"
spec = importlib.util.spec_from_file_location("split_tests", SCRIPT)
split = importlib.util.module_from_spec(spec)
spec.loader.exec_module(split)

A, B, WEB = "tests/test_a.py", "tests/test_a_b.py", "tests/browser/test_web.py"


def results(folder, *groups):
    for k, cases in enumerate(groups):
        (folder / f"results-{k}").mkdir()
        (folder / f"results-{k}" / "junit.xml").write_text("<testsuites><testsuite>" + "".join(
            f'<testcase classname="{c}" name="{n}" time="1.5">{more}</testcase>' for c, n, more in cases) + "</testsuite></testsuites>")
    return split.problems([A, B, WEB], split.ran(folder, [A, B, WEB]))


@pytest.mark.parametrize("n", [1, 2, 4, 7])
def test_every_file_is_in_one_group_also_one_without_a_time(n):
    files = split.test_files()
    assert "tests/test_split_tests.py" in files and "tests/browser/test_phone.py" in files
    got = split.groups(files + ["tests/test_new.py"], {f: 3.0 for f in files[::2]}, n)
    assert len(got) == n and sorted(f for g in got for f in g) == sorted(files + ["tests/test_new.py"])


def test_groups_take_about_as_long():
    seconds = {f"tests/test_{k}.py": float(s) for k, s in enumerate([90, 60, 50, 40, 30, 20, 10])}
    assert sorted(sum(seconds[f] for f in g) for g in split.groups(sorted(seconds), seconds, 3)) == [90, 100, 110]


def test_the_check_wants_every_file_once_and_every_browser_test(tmp_path):
    good = [("tests.test_a", "test_1", ""), ("tests.test_a_b.TestC", "test_1", "")], [("tests.browser.test_web", "test_1", '<skipped type="pytest.xfail"/>')]
    (tmp_path / "good").mkdir(), (tmp_path / "bad").mkdir()
    assert results(tmp_path / "good", *good) == []
    assert results(tmp_path / "bad", good[0][:1] * 2, [("tests.browser.test_web", "test_1", '<skipped type="pytest.skip"/>')]) == [
        f"did not run: {B}", "ran 2 times: tests.test_a::test_1", "browser test skipped: tests.browser.test_web::test_1"]
