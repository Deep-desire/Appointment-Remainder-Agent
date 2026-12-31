"""The rules every store must keep.

To run them against a real Cosmos DB account as well, using backend/.env:
    COSMOS_LIVE_TEST=1 python -m pytest tests/integration/test_storage.py
They write under a throwaway tenant ID and delete those documents afterwards.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from azure.cosmos.exceptions import CosmosResourceNotFoundError

from app.core.config import load_settings
from app.domain.storage import Conflict, SlotTaken
from app.repositories.cosmos import CosmosStore, open_cosmos
from app.repositories.memory import MemoryStore
from tests.factories import appointment, customer, ist
from tests.fake_cosmos import FakeContainer

ENV_FILE = Path(__file__).parents[2] / ".env"


@dataclass
class Case:
    store: MemoryStore | CosmosStore
    tenant: str


async def _erase(store: CosmosStore) -> None:
    """Delete what this run wrote: only documents under its own throwaway tenant."""
    assert store.tenant_id.startswith("test-")
    for container in (store.appointments, store.customers, *store.containers.values()):
        found = [
            doc
            async for doc in container.query_items(
                "SELECT c.id FROM c WHERE c.tenantId = @tenant",
                parameters=[{"name": "@tenant", "value": store.tenant_id}],
                partition_key=store.tenant_id,
            )
        ]
        for doc in found:
            with suppress(CosmosResourceNotFoundError):  # containers can be shared
                await container.delete_item(doc["id"], partition_key=store.tenant_id)


@pytest.fixture(params=["memory", "cosmos-fake", "cosmos-live"])
async def case(request: pytest.FixtureRequest) -> AsyncIterator[Case]:
    tenant = f"test-{uuid4().hex[:12]}"
    if request.param == "memory":
        yield Case(MemoryStore(), tenant)
    elif request.param == "cosmos-fake":
        yield Case(
            CosmosStore(FakeContainer(), FakeContainer(), tenant, config=FakeContainer()), tenant
        )
    else:
        if os.environ.get("COSMOS_LIVE_TEST") != "1":
            pytest.skip("set COSMOS_LIVE_TEST=1 to use the real account")
        settings = load_settings(_env_file=ENV_FILE, tenant_id=tenant, storage="cosmos")
        store = open_cosmos(settings)
        try:
            yield Case(store, tenant)
        finally:
            await _erase(store)
            await store.close()


async def test_saves_and_reads_back(case: Case) -> None:
    person = customer(tenant_id=case.tenant, language="hi-IN")
    await case.store.save_customer(person)
    booking = appointment(tenant_id=case.tenant)
    saved = await case.store.commit(booking, take={"lock_a"}, release=())
    assert saved.version == 1
    assert await case.store.get_appointment("apt_1") == saved
    assert await case.store.get_customer("cus_1") == person


async def test_unknown_ids_are_none(case: Case) -> None:
    assert await case.store.get_appointment("apt_none") is None
    assert await case.store.get_customer("cus_none") is None


async def test_saving_a_customer_again_replaces_it(case: Case) -> None:
    await case.store.save_customer(customer(tenant_id=case.tenant))
    await case.store.save_customer(customer(tenant_id=case.tenant, phone_is_wrong=True))
    found = await case.store.get_customer("cus_1")
    assert found is not None and found.phone_is_wrong


@pytest.mark.parametrize("stale_version", [0, 2])
async def test_refuses_a_stale_version(case: Case, stale_version: int) -> None:
    await case.store.commit(appointment(tenant_id=case.tenant), take=(), release=())
    stale = appointment(tenant_id=case.tenant, service="Other", version=stale_version)
    with pytest.raises(Conflict):
        await case.store.commit(stale, take=(), release=())


async def test_a_taken_slot_saves_nothing(case: Case) -> None:
    await case.store.commit(appointment(tenant_id=case.tenant), take={"lock_b"}, release=())
    other = appointment(tenant_id=case.tenant, id="apt_2")
    with pytest.raises(SlotTaken):
        await case.store.commit(other, take={"lock_a", "lock_b"}, release=())
    assert await case.store.get_appointment("apt_2") is None
    third = appointment(tenant_id=case.tenant, id="apt_3")
    await case.store.commit(third, take={"lock_a"}, release=())


async def test_moving_releases_the_old_slot(case: Case) -> None:
    saved = await case.store.commit(appointment(tenant_id=case.tenant), take={"lock_a"}, release=())
    await case.store.commit(saved, take={"lock_b"}, release={"lock_a"})
    other = appointment(tenant_id=case.tenant, id="apt_2")
    await case.store.commit(other, take={"lock_a"}, release=())


async def test_cannot_release_another_bookings_slot(case: Case) -> None:
    await case.store.commit(appointment(tenant_id=case.tenant), take={"lock_a"}, release=())
    other = appointment(tenant_id=case.tenant, id="apt_2")
    await case.store.commit(other, take=(), release={"lock_a", "lock_never_held"})
    with pytest.raises(SlotTaken):
        third = appointment(tenant_id=case.tenant, id="apt_3")
        await case.store.commit(third, take={"lock_a"}, release=())


async def test_taking_your_own_slot_again_is_fine(case: Case) -> None:
    saved = await case.store.commit(appointment(tenant_id=case.tenant), take={"lock_a"}, release=())
    again = await case.store.commit(saved, take={"lock_a"}, release=())
    assert again.version == 2


async def test_only_one_of_two_simultaneous_bookings_gets_a_slot(case: Case) -> None:
    results = await asyncio.gather(
        *(
            case.store.commit(
                appointment(tenant_id=case.tenant, id=ident), take={"lock_a"}, release=()
            )
            for ident in ("apt_1", "apt_2")
        ),
        return_exceptions=True,
    )
    assert sorted(type(r).__name__ for r in results) == ["Appointment", "SlotTaken"]


async def test_finds_a_staff_members_bookings_that_overlap(case: Case) -> None:
    for ident, start, staff in (
        ("before", ist(5, 13, 30), "stf_1"),  # ends 14:00, as the period starts
        ("running", ist(5, 13, 45), "stf_1"),
        ("inside", ist(5, 14, 30), "stf_1"),
        ("after", ist(5, 15), "stf_1"),  # starts as the period ends
        ("colleague", ist(5, 14, 30), "stf_2"),
    ):
        booking = appointment(tenant_id=case.tenant, id=ident, start_utc=start, staff_id=staff)
        await case.store.commit(booking, take=(), release=())
    found = await case.store.appointments_for_staff("stf_1", ist(5, 14), ist(5, 15))
    assert sorted(a.id for a in found) == ["inside", "running"]


async def test_lists_one_sector_in_time_order(case: Case) -> None:
    for ident, offset, sector in (("late", 2, "dental"), ("early", 1, "dental"), ("x", 0, "lab")):
        start = ist(5, 10) + timedelta(hours=offset)
        booking = appointment(tenant_id=case.tenant, id=ident, start_utc=start, sector=sector)
        await case.store.commit(booking, take={f"lock_{ident}"}, release=())
    assert [a.id for a in await case.store.list_appointments("dental")] == ["early", "late"]


async def test_remembers_opt_outs(case: Case) -> None:
    assert not await case.store.is_opted_out("+919000000001")
    await case.store.add("+919000000001", ist(4, 10))
    await case.store.add("+919000000001", ist(4, 11))
    assert await case.store.is_opted_out("+919000000001")
    assert not await case.store.is_opted_out("+919000000002")


async def test_cosmos_keeps_tenants_apart() -> None:
    bookings, people = FakeContainer(), FakeContainer()
    mine = CosmosStore(bookings, people, "client1", config=FakeContainer())
    theirs = CosmosStore(bookings, people, "client2", config=FakeContainer())
    await mine.commit(appointment(), take={"lock_a"}, release=())
    await mine.add("+919000000001", ist(4, 10))
    assert await theirs.get_appointment("apt_1") is None
    assert await theirs.list_appointments("dental") == []
    assert not await theirs.is_opted_out("+919000000001")


async def test_keeps_named_documents(case: Case) -> None:
    assert await case.store.get_document("google_calendar") is None
    await case.store.save_document("google_calendar", {"sector": "dental", "token": "x"})
    await case.store.save_document("google_calendar", {"sector": "lab"})
    assert await case.store.get_document("google_calendar") == {"sector": "lab"}
    await case.store.delete_document("google_calendar")
    await case.store.delete_document("google_calendar")
    assert await case.store.get_document("google_calendar") is None


async def test_keeps_items_of_each_kind_apart(case: Case) -> None:
    await case.store.put_item("calls", "c1", {"at": "1"})
    await case.store.put_item("audit", "a1", {"at": "2"})
    await case.store.put_item("calls", "c2", {"at": "3"})
    assert sorted(v["at"] for v in await case.store.list_items("calls")) == ["1", "3"]
    assert await case.store.get_item("audit", "a1") == {"at": "2"}
    await case.store.delete_item("calls", "c1")
    assert await case.store.get_item("calls", "c1") is None


async def test_lists_and_removes_customers(case: Case) -> None:
    await case.store.save_customer(customer(tenant_id=case.tenant))
    await case.store.add("+919000000001", ist(4, 10))  # not a customer
    assert [c.id for c in await case.store.list_customers()] == ["cus_1"]
    await case.store.delete_customer("cus_1")
    assert await case.store.list_customers() == []
