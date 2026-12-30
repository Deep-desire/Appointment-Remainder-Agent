"""An offline stand-in for the few Cosmos DB container calls the store makes.

The same storage tests also run against a real account, which is what checks this stand-in.
"""

import asyncio
import re
from collections.abc import AsyncIterator
from itertools import count
from typing import Any

from azure.cosmos.exceptions import (
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

_etags = count(1)
_COMPARE = {"=": lambda a, b: a == b, "<": lambda a, b: a < b, ">": lambda a, b: a > b}


class FakeContainer:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}  # (partition, id) -> document

    def _put(self, body: dict[str, Any]) -> dict[str, Any]:
        stored = {**body, "_etag": str(next(_etags)), "_ts": 0}
        self.items[body["tenantId"], body["id"]] = stored
        return dict(stored)

    async def read_item(self, item: str, partition_key: str) -> dict[str, Any]:
        await asyncio.sleep(0)
        if (partition_key, item) not in self.items:
            raise CosmosResourceNotFoundError(message="not found")  # type: ignore[no-untyped-call]
        return dict(self.items[partition_key, item])

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0)
        if (body["tenantId"], body["id"]) in self.items:
            raise CosmosResourceExistsError(message="exists")  # type: ignore[no-untyped-call]
        return self._put(body)

    async def upsert_item(self, body: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0)
        return self._put(body)

    async def query_items(
        self, query: str, *, parameters: list[dict[str, Any]], partition_key: str
    ) -> AsyncIterator[dict[str, Any]]:
        await asyncio.sleep(0)
        values = {p["name"]: p["value"] for p in parameters}
        conditions = query.split(" WHERE ")[1].split(" AND ")

        def matches(doc: dict[str, Any], condition: str) -> bool:
            if found := re.fullmatch(r"ARRAY_CONTAINS\((@\w+), c\.(\w+)\)", condition):
                return doc.get(found[2]) in values[found[1]]
            field, sign, name = re.fullmatch(r"c\.(\w+) (=|<|>) (@\w+)", condition).groups()  # type: ignore[union-attr]
            return doc.get(field) is not None and _COMPARE[sign](doc[field], values[name])

        for (partition, _), doc in list(self.items.items()):
            if partition == partition_key and all(matches(doc, c) for c in conditions):
                yield dict(doc)

    async def execute_item_batch(
        self, batch_operations: list[tuple[Any, ...]], partition_key: str
    ) -> None:
        await asyncio.sleep(0)
        assert len(batch_operations) <= 100
        for index, (kind, args, *options) in enumerate(batch_operations):
            ident = args[0]["id"] if kind == "create" else args[0]
            current = self.items.get((partition_key, ident))
            etag = options[0].get("if_match_etag") if options else None
            status = None
            if kind == "create" and current:
                status = 409
            elif kind != "create" and not current:
                status = 404
            elif etag and current and current["_etag"] != etag:
                status = 412
            if status:
                raise CosmosBatchOperationError(  # type: ignore[no-untyped-call]
                    error_index=index,
                    headers={},
                    status_code=status,
                    message="batch refused",
                    operation_responses=[
                        {"statusCode": status if i == index else 424}
                        for i in range(len(batch_operations))
                    ],
                )
        for kind, args, *_ in batch_operations:
            if kind == "delete":
                del self.items[partition_key, args[0]]
            else:
                self._put(args[0] if kind == "create" else args[1])

    async def delete_item(self, item: str, partition_key: str) -> None:
        await asyncio.sleep(0)
        if (partition_key, item) not in self.items:
            raise CosmosResourceNotFoundError(message="not found")  # type: ignore[no-untyped-call]
        del self.items[partition_key, item]
