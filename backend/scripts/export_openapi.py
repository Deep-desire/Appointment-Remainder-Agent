"""Write the API's OpenAPI document, from which the frontend client is generated."""

import json
from pathlib import Path

from app.core.config import load_settings
from app.main import create_app

TARGET = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api" / "openapi.json"


def main() -> None:
    app = create_app(load_settings(app_env="dev", mock_mode=True, _env_file=None))
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
    TARGET.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
