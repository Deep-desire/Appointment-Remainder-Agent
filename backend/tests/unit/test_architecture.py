"""FILE_STRUCTURE.md: dependencies point inward, and domain has no web or vendor code."""

import ast
from pathlib import Path

DOMAIN = Path(__file__).parents[2] / "app" / "domain"
FORBIDDEN = (
    "app.api",
    "app.agent",
    "app.workers",
    "app.repositories",
    "app.integrations",
    "app.telephony",
    "app.speech",
    "fastapi",
    "starlette",
    "pipecat",
    "azure",
    "twilio",
    "google",
    "httpx",
    "app.core",
    "yaml",
)


def imported_modules(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: use absolute imports"
            found += [f"{node.module}.{alias.name}" for alias in node.names]
    return found


def test_domain_imports_nothing_outward() -> None:
    bad = [
        f"{path.name}: {module}"
        for path in DOMAIN.rglob("*.py")
        for module in imported_modules(path)
        if any(module == f or module.startswith(f + ".") for f in FORBIDDEN)
    ]
    assert not bad
