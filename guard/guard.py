"""Check a proposed bug fix against the stop rules before a PR is opened.

Usage: python guard/guard.py <original_dir> <fixed_dir>
Prints JSON: {"verdict": "OK" | "STOP", "reasons": [...], "changed_files": [...]}
"""
import argparse
import ast
import json
from pathlib import Path
from tokenize import open as open_python_source

MAX_CHANGED_SOURCE_FILES = 2


def existing_directory(value):
    if not value:
        raise argparse.ArgumentTypeError("snapshot path cannot be empty")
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


def test_names(module):
    function_nodes = (ast.FunctionDef, ast.AsyncFunctionDef)
    names = {
        node.name for node in module.body
        if isinstance(node, function_nodes) and node.name.startswith("test_")
    }
    for node in module.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            names.update(
                f"{node.name}.{method.name}" for method in node.body
                if isinstance(method, function_nodes) and method.name.startswith("test_")
            )
    return names


def assertion_count(module):
    return sum(isinstance(node, ast.Assert) for node in ast.walk(module))


def is_test_file(path):
    filename = Path(path).name
    return filename.startswith("test_") or filename.endswith("_test.py")


def check(original, fixed):
    reasons = []
    original_tests = {
        path: ast.parse(source, filename=path)
        for path, source in original.items() if is_test_file(path)
    }
    fixed_tests = {
        path: ast.parse(source, filename=path)
        for path, source in fixed.items() if is_test_file(path)
    }

    changed_source = [
        f for f in sorted(original.keys() | fixed.keys())
        if not is_test_file(f) and original.get(f) != fixed.get(f)
    ]
    if len(changed_source) > MAX_CHANGED_SOURCE_FILES:
        reasons.append(
            f"Fix changes {len(changed_source)} source files (limit {MAX_CHANGED_SOURCE_FILES}): {changed_source}"
        )

    for f, module in sorted(original_tests.items()):
        if f not in fixed_tests:
            reasons.append(f"Existing test file deleted: {f}")
            continue
        removed = test_names(module) - test_names(fixed_tests[f])
        if removed:
            reasons.append(f"Existing tests removed from {f}: {sorted(removed)}")
        if assertion_count(fixed_tests[f]) < assertion_count(module):
            reasons.append(f"Fewer assertions in {f} than before")

    new_tests = sum(
        len(test_names(module) - (test_names(original_tests[f]) if f in original_tests else set()))
        for f, module in fixed_tests.items()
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

    try:
        verdict, reasons, changed = check(original, fixed)
    except SyntaxError as error:
        parser.error(f"could not parse a test file from the snapshots: {error}")
    print(json.dumps({"verdict": verdict, "reasons": reasons, "changed_files": changed}, indent=2))
