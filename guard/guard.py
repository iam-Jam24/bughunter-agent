"""Check a proposed bug fix against the stop rules before a PR is opened.

Usage: python guard/guard.py <original_dir> <fixed_dir>
Prints JSON: {"verdict": "OK" | "STOP", "reasons": [...], "changed_files": [...]}
"""
import argparse
import json
import re
from pathlib import Path
from tokenize import open as open_python_source

MAX_CHANGED_SOURCE_FILES = 2


def existing_directory(value):
    path = Path(value)
    if not path.is_dir():
        raise argparse.ArgumentTypeError(f"not a directory: {value}")
    return path


def read_py_files(root):
    root = Path(root)
    files = {}
    for path in root.rglob("*.py"):
        if path.is_dir():
            continue
        with open_python_source(path) as source:
            files[path.relative_to(root).as_posix()] = source.read()
    return files


def test_names(source):
    return set(re.findall(r"^def (test_\w+)", source, re.MULTILINE))


def is_test_file(path):
    filename = Path(path).name
    return filename.startswith("test_") or filename.endswith("_test.py")


def check(original, fixed):
    reasons = []

    changed_source = [
        f for f in sorted(original.keys() | fixed.keys())
        if not is_test_file(f) and original.get(f) != fixed.get(f)
    ]
    if len(changed_source) > MAX_CHANGED_SOURCE_FILES:
        reasons.append(
            f"Fix changes {len(changed_source)} source files (limit {MAX_CHANGED_SOURCE_FILES}): {changed_source}"
        )

    for f, source in sorted(original.items()):
        if not is_test_file(f):
            continue
        if f not in fixed:
            reasons.append(f"Existing test file deleted: {f}")
            continue
        removed = test_names(source) - test_names(fixed[f])
        if removed:
            reasons.append(f"Existing tests removed from {f}: {sorted(removed)}")
        if fixed[f].count("assert") < source.count("assert"):
            reasons.append(f"Fewer assertions in {f} than before")

    new_tests = sum(
        len(test_names(src) - test_names(original.get(f, "")))
        for f, src in fixed.items()
        if is_test_file(f)
    )
    if new_tests == 0:
        reasons.append("No new test was added to prove the bug")

    return ("STOP" if reasons else "OK"), reasons, changed_source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check a proposed fix against the guard rules.")
    parser.add_argument("original_dir", type=existing_directory, help="Directory before the fix")
    parser.add_argument("fixed_dir", type=existing_directory, help="Directory after the fix")
    args = parser.parse_args()

    try:
        original = read_py_files(args.original_dir)
        fixed = read_py_files(args.fixed_dir)
    except (OSError, SyntaxError, UnicodeError) as error:
        parser.error(f"could not read Python source from the snapshots: {error}")

    verdict, reasons, changed = check(original, fixed)
    print(json.dumps({"verdict": verdict, "reasons": reasons, "changed_files": changed}, indent=2))
