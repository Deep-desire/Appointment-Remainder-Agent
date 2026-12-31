"""Azure Cosmos DB storage.

Every document carries `tenantId`, the partition key. Bookings and slot locks share the
`appointments` container so that one transactional batch can save both. Customers and
opted-out numbers are in `customers`. `config`, `knowledge`, `calls` and `audit` hold plain items.
"""

from collections.abc import Collection
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from azure.cosmos.aio import CosmosClient
from azure.cosmos.exceptions import (
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from app.core.config import Settings
from app.domain.appointments import Appointment, Customer
from app.domain.slots import MAX_MINUTES
from app.domain.storage import Conflict, SlotTaken


def _document(record: Appointment | Customer, kind: str, tenant_id: str) -> dict[str, Any]:
    return {**record.model_dump(mode="json"), "tenantId": tenant_id, "type": kind}


def _appointment(document: dict[str, Any]) -> Appointment:
    # Leaves out what Cosmos and this module added.
    fields = Appointment.model_fields
    return Appointment(**{k: v for k, v in document.items() if k in fields})


def _stamp(value: datetime) -> str:
    """The form times are stored in, so that they can be compared as text."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _optout_id(phone: str) -> str:
    return "optout_" + phone.removeprefix("+")


class CosmosStore:
    """Implements BookingStore and OptOutRegistry."""

    def __init__(
        self,
        appointments: Any,
        customers: Any,
        tenant_id: str,
        *,
        config: Any,
        others: dict[str, Any] | None = None,
        client: CosmosClient | None = None,
    ) -> None:
        self.appointments = appointments
        self.customers = customers
        others = others or {}
        self.containers = {
            kind: others.get(kind, config) for kind in ("config", "knowledge", "calls", "audit")
        }
        self.tenant_id = tenant_id
        self._client = client

    async def check(self) -> None:
        """Fail early if the account, key, database or a container is wrong."""
        await self.appointments.read()
        await self.customers.read()
        for container in self.containers.values():
            await container.read()

    async def close(self) -> None:
        if self._client:
            await self._client.close()

    async def _read(self, container: Any, ident: str) -> dict[str, Any] | None:
        try:
            found: dict[str, Any] = await container.read_item(ident, partition_key=self.tenant_id)
        except CosmosResourceNotFoundError:
            return None
        return found

    async def _query(self, where: str, **values: Any) -> list[dict[str, Any]]:
        items = self.appointments.query_items(
            f"SELECT * FROM c WHERE {where}",  # noqa: S608 (values are parameters)
            parameters=[{"name": f"@{name}", "value": value} for name, value in values.items()],
            partition_key=self.tenant_id,
        )
        return [item async for item in items]

    async def get_appointment(self, appointment_id: str) -> Appointment | None:
        found = await self._read(self.appointments, appointment_id)
        return _appointment(found) if found else None

    async def list_appointments(self, sector: str) -> list[Appointment]:
        found = await self._query(
            "c.type = @type AND c.sector = @sector", type="appointment", sector=sector
        )
        return sorted(map(_appointment, found), key=lambda a: a.start_utc)

    async def appointments_for_staff(
        self, staff_id: str, start: datetime, end: datetime
    ) -> list[Appointment]:
        # The query is a little wide; the exact overlap is decided here.
        found = await self._query(
            "c.type = @type AND c.staff_id = @staff"
            " AND c.start_utc < @end AND c.start_utc > @after",
            type="appointment",
            staff=staff_id,
            end=_stamp(end + timedelta(minutes=1)),
            after=_stamp(start - timedelta(minutes=MAX_MINUTES + 1)),
        )
        return [
            a
            for a in map(_appointment, found)
            if a.start_utc < end and a.start_utc + timedelta(minutes=a.minutes) > start
        ]

    async def get_customer(self, customer_id: str) -> Customer | None:
        found = await self._read(self.customers, customer_id)
        if not found:
            return None
        return Customer(**{k: v for k, v in found.items() if k in Customer.model_fields})

    async def save_customer(self, customer: Customer) -> None:
        await self.customers.upsert_item(_document(customer, "customer", self.tenant_id))

    async def commit(
        self, appointment: Appointment, *, take: Collection[str], release: Collection[str]
    ) -> Appointment:
        stored = await self._read(self.appointments, appointment.id)
        if appointment.version != (stored["version"] if stored else 0):
            raise Conflict(appointment.id)

        take, release = set(take), set(release) - set(take)
        holders: dict[str, str] = {}
        if take or release:
            locks = await self._query(
                "c.type = @type AND ARRAY_CONTAINS(@ids, c.id)",
                type="lock",
                ids=sorted(take | release),
            )
            holders = {lock["id"]: lock["appointment_id"] for lock in locks}
        if any(holders.get(lock, appointment.id) != appointment.id for lock in take):
            raise SlotTaken(appointment.id)

        saved = appointment.model_copy(update={"version": appointment.version + 1})
        body = _document(saved, "appointment", self.tenant_id)
        # The booking is first. Its ETag stops two changes made from the same version.
        operations: list[tuple[Any, ...]] = [
            ("replace", (saved.id, body), {"if_match_etag": stored["_etag"]})
            if stored
            else ("create", (body,))
        ]
        for lock in sorted(take - holders.keys()):
            # "create" fails if someone else took the slot since it was looked up.
            document = {
                "id": lock,
                "tenantId": self.tenant_id,
                "type": "lock",
                "appointment_id": saved.id,
            }
            operations.append(("create", (document,)))
        operations += [
            ("delete", (lock,)) for lock in sorted(release) if holders.get(lock) == saved.id
        ]

        try:
            await self.appointments.execute_item_batch(operations, partition_key=self.tenant_id)
        except CosmosBatchOperationError as error:
            index = error.error_index
            status = error.operation_responses[index]["statusCode"]
            if index and status == 409:
                raise SlotTaken(appointment.id) from error
            if status in (404, 409, 412):
                raise Conflict(appointment.id) from error
            raise
        return saved

    async def add(self, phone: str, at: datetime) -> None:
        document = {
            "id": _optout_id(phone),
            "tenantId": self.tenant_id,
            "type": "optout",
            "phone": phone,
            "at": _stamp(at),
        }
        with suppress(CosmosResourceExistsError):  # the first record stays
            await self.customers.create_item(document)

    async def is_opted_out(self, phone: str) -> bool:
        return await self._read(self.customers, _optout_id(phone)) is not None

    async def get_item(self, kind: str, ident: str) -> dict[str, Any] | None:
        found = await self._read(self.containers[kind], ident)
        old = found and kind == "config" and found["type"] == "setting"
        return found["value"] if found and (old or found["type"] == kind) else None

    async def put_item(self, kind: str, ident: str, value: dict[str, Any]) -> None:
        document = {"id": ident, "tenantId": self.tenant_id, "type": kind, "value": value}
        await self.containers[kind].upsert_item(document)

    async def delete_item(self, kind: str, ident: str) -> None:
        with suppress(CosmosResourceNotFoundError):
            await self.containers[kind].delete_item(ident, partition_key=self.tenant_id)

    async def list_items(self, kind: str) -> list[dict[str, Any]]:
        items = self.containers[kind].query_items(
            "SELECT * FROM c WHERE c.type = @type",
            parameters=[{"name": "@type", "value": kind}],
            partition_key=self.tenant_id,
        )
        return [item["value"] async for item in items]

    async def get_document(self, name: str) -> dict[str, Any] | None:
        return await self.get_item("config", name)

    async def save_document(self, name: str, value: dict[str, Any]) -> None:
        await self.put_item("config", name, value)

    async def delete_document(self, name: str) -> None:
        await self.delete_item("config", name)

    async def list_customers(self) -> list[Customer]:
        items = self.customers.query_items(
            "SELECT * FROM c WHERE c.type = @type",
            parameters=[{"name": "@type", "value": "customer"}],
            partition_key=self.tenant_id,
        )
        fields = Customer.model_fields
        return [Customer(**{k: v for k, v in i.items() if k in fields}) async for i in items]

    async def delete_customer(self, customer_id: str) -> None:
        with suppress(CosmosResourceNotFoundError):
            await self.customers.delete_item(customer_id, partition_key=self.tenant_id)


def open_cosmos(settings: Settings) -> CosmosStore:
    """Connect using the COSMOS_* settings, which startup has already checked are there."""
    if not (settings.cosmos_endpoint and settings.cosmos_key and settings.cosmos_database):
        raise ValueError("The COSMOS_* settings are missing.")
    client = CosmosClient(
        settings.cosmos_endpoint, credential=settings.cosmos_key.get_secret_value()
    )
    database = client.get_database_client(settings.cosmos_database)
    return CosmosStore(
        database.get_container_client("appointments"),
        database.get_container_client("customers"),
        settings.tenant_id,
        config=database.get_container_client("config"),
        others={
            name: database.get_container_client(name) for name in ("knowledge", "calls", "audit")
        },
        client=client,
    )
