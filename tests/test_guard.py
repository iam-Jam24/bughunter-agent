import json
import subprocess
import sys
from pathlib import Path

import pytest

from guard.guard import check, read_py_files

ORIGINAL = {
    "cart.py": "def cart_total(items, discount_percent=0):\n    return 0\n",
    "test_cart.py": "def test_total():\n    assert True\n",
}


def test_no_new_test_is_stopped():
    verdict, reasons, _ = check(ORIGINAL, dict(ORIGINAL))
    assert verdict == "STOP"
    assert "No new test was added to prove the bug" in reasons


@pytest.mark.parametrize("test_file", ["test_cart.py", "cart_test.py"])
def test_fix_with_new_test_is_ok(test_file):
    original = {"cart.py": ORIGINAL["cart.py"], test_file: ORIGINAL["test_cart.py"]}
    fixed = {
        "cart.py": "def cart_total(items, discount_percent=0):\n    return 1\n",
        test_file: original[test_file] + "\n\ndef test_discount():\n    assert True\n",
    }
    verdict, reasons, changed = check(original, fixed)
    assert verdict == "OK"
    assert reasons == []
    assert changed == ["cart.py"]


def test_removing_an_existing_test_is_stopped():
    fixed = {
        "cart.py": ORIGINAL["cart.py"],
        "test_cart.py": "def test_discount():\n    pass\n",
    }
    verdict, reasons, _ = check(ORIGINAL, fixed)
    assert verdict == "STOP"
    assert any("Existing tests removed" in r for r in reasons)
    assert any("Fewer assertions" in r for r in reasons)


@pytest.mark.parametrize("test_source", [
    "async def test_discount():\n    assert True\n",
    "class TestCart:\n    def test_discount(self):\n        assert True\n",
])
def test_recognizes_async_tests_and_test_class_methods(test_source):
    fixed = {**ORIGINAL, "test_discount.py": test_source}

    assert check(ORIGINAL, fixed)[0] == "OK"


def test_moving_a_test_to_another_class_reports_the_removal():
    original = {"test_cart.py": "class TestCart:\n    def test_total(self):\n        assert True\n"}
    fixed = {"test_cart.py": original["test_cart.py"].replace("TestCart", "TestDiscount")}

    verdict, reasons, _ = check(original, fixed)

    assert verdict == "STOP"
    assert reasons == ["Existing tests removed from test_cart.py: ['TestCart.test_total']"]


def test_function_definition_inside_a_docstring_does_not_count_as_a_test():
    fixed = {**ORIGINAL, "test_discount.py": '"""\ndef test_discount():\n    pass\n"""\n'}

    verdict, reasons, _ = check(ORIGINAL, fixed)

    assert verdict == "STOP"
    assert reasons == ["No new test was added to prove the bug"]


@pytest.mark.parametrize("replacement", ["# assert True\n    pass", 'message = "assert True"'])
def test_comments_and_strings_do_not_replace_assertions(replacement):
    fixed = {
        **ORIGINAL,
        "test_cart.py": f"def test_total():\n    {replacement}\n\ndef test_discount():\n    pass\n",
    }

    verdict, reasons, _ = check(ORIGINAL, fixed)

    assert verdict == "STOP"
    assert reasons == ["Fewer assertions in test_cart.py than before"]


def test_removing_assertion_text_preserves_the_assertion_count():
    original = {
        "test_cart.py": "def test_total():\n    # assert is an assert statement\n    assert True\n",
    }
    fixed = {
        "test_cart.py": ORIGINAL["test_cart.py"] + "\ndef test_discount():\n    assert True\n",
    }

    assert check(original, fixed)[0] == "OK"


@pytest.mark.parametrize("test_file", ["test_cart.py", "cart_test.py"])
def test_deleting_a_test_file_is_stopped(test_file):
    original = {"cart.py": ORIGINAL["cart.py"], test_file: ORIGINAL["test_cart.py"]}
    fixed = {"cart.py": ORIGINAL["cart.py"], "test_new.py": "def test_x():\n    assert True\n"}
    verdict, reasons, _ = check(original, fixed)
    assert verdict == "STOP"
    assert f"Existing test file deleted: {test_file}" in reasons


def test_deleted_test_files_are_reported_in_path_order():
    original = {
        "test_z.py": "def test_z():\n    assert True\n",
        "test_a.py": "def test_a():\n    assert True\n",
    }
    fixed = {"test_new.py": "def test_new():\n    assert True\n"}

    _, reasons, _ = check(original, fixed)

    assert reasons == [
        "Existing test file deleted: test_a.py",
        "Existing test file deleted: test_z.py",
    ]


def test_two_changed_source_files_are_allowed():
    fixed = {
        "cart.py": "from totals import cart_total\n",
        "totals.py": ORIGINAL["cart.py"],
        "test_cart.py": ORIGINAL["test_cart.py"] + "\ndef test_empty_cart():\n    assert True\n",
    }

    verdict, reasons, changed = check(ORIGINAL, fixed)

    assert verdict == "OK"
    assert reasons == []
    assert changed == ["cart.py", "totals.py"]


def test_too_many_changed_files_is_stopped():
    original = {f"m{i}.py": "x = 0\n" for i in range(3)} | {"test_m.py": "def test_a():\n    assert True\n"}
    fixed = {f"m{i}.py": "x = 1\n" for i in range(3)} | {
        "test_m.py": original["test_m.py"] + "\n\ndef test_b():\n    assert True\n"
    }
    verdict, reasons, _ = check(original, fixed)
    assert verdict == "STOP"
    assert any("source files" in r for r in reasons)


def test_deleted_source_file_counts_toward_the_limit():
    original = {"a.py": "a = 0\n", "b.py": "b = 0\n", "c.py": "c = 0\n"}
    fixed = {
        "a.py": "a = 1\n",
        "b.py": "b = 1\n",
        "test_a.py": "def test_a():\n    assert True\n",
    }
    verdict, reasons, changed = check(original, fixed)
    assert verdict == "STOP"
    assert reasons[0].startswith("Fix changes 3 source files")
    assert changed == ["a.py", "b.py", "c.py"]


def test_read_py_files_respects_the_declared_encoding(tmp_path):
    source = "# coding: latin-1\nname = 'café'\n"
    (tmp_path / "example.py").write_bytes(source.encode("latin-1"))

    assert read_py_files(tmp_path) == {"example.py": source}


def test_read_py_files_skips_directories_with_python_suffix(tmp_path):
    folder = tmp_path / "example.py"
    folder.mkdir()
    source = "value = 1\n"
    (folder / "module.py").write_text(source, encoding="utf-8")

    assert read_py_files(tmp_path) == {"example.py/module.py": source}


def run_guard(original, fixed):
    guard_script = Path(__file__).resolve().parents[1] / "guard" / "guard.py"
    return subprocess.run(
        [sys.executable, str(guard_script), str(original), str(fixed)],
        capture_output=True,
        text=True,
    )


def test_guard_prints_a_stop_verdict_as_json(tmp_path):
    original = tmp_path / "original"
    fixed = tmp_path / "fixed"
    original.mkdir()
    fixed.mkdir()
    (fixed / "cart.py").write_text(ORIGINAL["cart.py"], encoding="utf-8")

    result = run_guard(original, fixed)

    assert result.returncode == 0
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "verdict": "STOP",
        "reasons": ["No new test was added to prove the bug"],
        "changed_files": ["cart.py"],
    }


@pytest.mark.parametrize("invalid_argument", ["original_dir", "fixed_dir"])
def test_guard_rejects_invalid_snapshot_directory(tmp_path, invalid_argument):
    invalid_path = tmp_path / "invalid"
    if invalid_argument == "fixed_dir":
        invalid_path.touch()
    original = invalid_path if invalid_argument == "original_dir" else tmp_path
    fixed = invalid_path if invalid_argument == "fixed_dir" else tmp_path

    result = run_guard(original, fixed)

    assert result.returncode == 2
    assert result.stdout == ""
    assert f"argument {invalid_argument}: not a directory" in result.stderr


def test_guard_rejects_an_empty_snapshot_path(tmp_path):
    result = run_guard("", tmp_path)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "original_dir: snapshot path cannot be empty" in result.stderr


def test_guard_reports_an_unreadable_source_file(tmp_path):
    original = tmp_path / "original"
    fixed = tmp_path / "fixed"
    original.mkdir()
    fixed.mkdir()
    (fixed / "broken.py").write_bytes(b"# coding: unknown-encoding\n")

    result = run_guard(original, fixed)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "could not read Python source" in result.stderr
    assert "unknown-encoding" in result.stderr
    assert "Traceback" not in result.stderr


def test_guard_reports_a_test_file_with_invalid_syntax(tmp_path):
    original = tmp_path / "original"
    fixed = tmp_path / "fixed"
    original.mkdir()
    fixed.mkdir()
    (fixed / "test_broken.py").write_text("def test_broken(:\n", encoding="utf-8")

    result = run_guard(original, fixed)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "could not parse a test file" in result.stderr
    assert "test_broken.py" in result.stderr
    assert "Traceback" not in result.stderr
