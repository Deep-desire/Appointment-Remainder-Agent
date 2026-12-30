"""Read the six sector files."""

from pathlib import Path

import yaml

from app.domain.sectors import SectorConfig

SECTOR_DIR = Path(__file__).resolve().parents[2] / "config" / "sectors"


def load_sectors(directory: Path = SECTOR_DIR) -> dict[str, SectorConfig]:
    sectors = {}
    for path in sorted(directory.glob("*.yaml")):
        config = SectorConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        if config.sector != path.stem:
            raise ValueError(f"{path.name} declares the sector {config.sector!r}")
        sectors[config.sector] = config
    if not sectors:
        raise ValueError(f"No sector files in {directory}")
    return sectors
