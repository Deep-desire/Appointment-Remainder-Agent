from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import Data, get_data
from app.core.auth import Role, require
from app.domain.sectors import SectorConfig

router = APIRouter(tags=["sectors"], dependencies=[Depends(require(Role.VIEWER))])


@router.get("/sectors", operation_id="listSectors")
def list_sectors(data: Annotated[Data, Depends(get_data)]) -> list[SectorConfig]:
    return list(data.sectors.values())
