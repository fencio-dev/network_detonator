"""The house rules, checked on every file of both sides.

 - lines are at most 80 characters;
 - every function and class has a docstring;
 - every function that takes arguments documents them under Args, and
   every function that returns something documents it under Returns (or
   Yields).
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted(
    p for side in ("deto_server", "deto_client")
    for p in (ROOT / side).rglob("*") if p.is_file()
    and (p.suffix in {".py", ".sh", ".js", ".rb", ".json", ".md", ".txt"}
         or p.name in {"Dockerfile", "systemctl", "service", "scp", "sudo"})
    and not any(part.startswith(".") or part == "__pycache__"
                for part in p.relative_to(ROOT).parts))
PY = [p for p in FILES if p.suffix == ".py" and "image" not in p.parts
      and "pytest" not in p.parts]


def name(path: Path) -> str:
    return str(path.relative_to(ROOT))


@pytest.mark.parametrize("path", FILES, ids=name)
def test_lines_are_at_most_80_characters(path):
    long = [n for n, line in enumerate(path.read_text().splitlines(), 1)
            if len(line) > 80]
    assert not long, f"{name(path)} lines {long}"


def functions(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def own(fn):
    """Every node of a function, leaving out functions defined inside it."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.extend(ast.iter_child_nodes(node))


@pytest.mark.parametrize("path", PY, ids=name)
def test_every_function_and_class_is_documented(path):
    tree = ast.parse(path.read_text())
    missing = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)) and not ast.get_docstring(node):
            missing.append(f"{node.name}:{node.lineno}")
    assert not missing, f"{name(path)}: {missing}"


@pytest.mark.parametrize("path", PY, ids=name)
def test_functions_document_their_arguments_and_results(path):
    tree = ast.parse(path.read_text())
    problems = []
    for fn in functions(tree):
        doc = ast.get_docstring(fn) or ""
        args = [a.arg for a in fn.args.args + fn.args.kwonlyargs
                if a.arg not in ("self", "cls")]
        returns = any(isinstance(n, ast.Return) and n.value is not None
                      for n in own(fn))
        yields = any(isinstance(n, (ast.Yield, ast.YieldFrom))
                     for n in own(fn))
        if args and "Args:" not in doc:
            problems.append(f"{fn.name}:{fn.lineno} Args")
        if returns and "Returns:" not in doc:
            problems.append(f"{fn.name}:{fn.lineno} Returns")
        if yields and "Yields:" not in doc:
            problems.append(f"{fn.name}:{fn.lineno} Yields")
    assert not problems, f"{name(path)}: {problems}"
