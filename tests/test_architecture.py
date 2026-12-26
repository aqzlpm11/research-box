"""Check direct imports without importing the application or opening a library."""
import ast
from pathlib import Path
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "src/research_box"


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 1:
                module = "src.research_box" + ("." + module if module else "")
            elif node.level == 2:
                module = "src." + module
            names = [module + "." + alias.name for alias in node.names]
        else:
            continue
        for name in names:
            name = name.removeprefix("src.research_box.").removeprefix("research_box.")
            yield node.lineno, name


class ImportBoundaries(unittest.TestCase):
    def test_direct_imports(self):
        for path in PACKAGE.glob("*.py"):
            module = path.stem
            forbidden = set() if module in {"rb", "service"} else {"rb", "service"}
            if module in {"catalogue", "admission", "validation", "relations", "retrieval"}:
                forbidden.update({"commands", "tools", "reader", "storage", "projections", "history",
                                  "environment", "autocheck", "http", "socket", "urllib.request", "requests"})
            if module in {"history", "projections"}:
                forbidden.update({"commands", "tools", "reader"})
            if module == "projections":
                forbidden.add("history")
            for line, name in imports(ast.parse(path.read_text(encoding="utf8"))):
                for target in forbidden:
                    if name == target or name.startswith(target + "."):
                        self.fail(f"{path.name}:{line} 禁止反向依赖 {module} → {target}")
