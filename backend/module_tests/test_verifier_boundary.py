"""The verifier stays independent of transformation and mapping."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app"
FORBIDDEN = {
    "app.transform",
    "app.transformation",
    "app.mapping",
    "app.configurations",
    "app.loader",
    "app.destination",
    "app.corrections",
}


def _imported(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_comparison_and_target_reader_do_not_import_mapping_or_transformation() -> None:
    for name in ("comparison.py", "target_reader.py"):
        imported = _imported(ROOT / name)
        assert imported.isdisjoint(FORBIDDEN), (name, imported & FORBIDDEN)
