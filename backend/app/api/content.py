"""Settings, scripts, knowledge base, business, customers and the audit log."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from app.api.deps import Data, get_data
from app.core.auth import Role, User, require
from app.domain.appointments import Customer
from app.domain.business import AuditEntry, BusinessSettings
from app.domain.knowledge import MAX_DOCUMENT_CHARS, Document, find_answer
from app.domain.phones import normalise_phone
from app.domain.sectors import SectorConfig
from app.integrations.file_text import MAX_FILE_BYTES, UnreadableFile, extract_text
from app.schemas.api import (
    AnswerTest,
    BusinessChange,
    CustomerChange,
    DocumentSwitch,
    DocumentView,
    Question,
    SectorChange,
)

router = APIRouter(tags=["content"])
Store = Annotated[Data, Depends(get_data)]
Viewer = Depends(require(Role.VIEWER))
Admin = Annotated[User, Depends(require(Role.ADMIN))]
Staff = Annotated[User, Depends(require(Role.STAFF))]


def _explain(error: ValidationError) -> str:
    first = error.errors(include_url=False)[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"{where}: {first['msg']}" if where else str(first["msg"])


@router.put("/sectors/{sector}", operation_id="updateSector")
async def update_sector(sector: str, body: SectorChange, user: Admin, data: Store) -> SectorConfig:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    try:
        saved = await data.change_sector(sector, changes)
    except ValidationError as error:
        raise HTTPException(422, _explain(error)) from None
    await data.record(user.email, "Settings changed: " + ", ".join(sorted(changes)), sector)
    return saved


@router.delete("/sectors/{sector}/scripts", operation_id="restoreScripts")
async def restore_scripts(sector: str, user: Admin, data: Store) -> SectorConfig:
    saved = await data.restore(sector, "scripts")
    await data.record(user.email, "Default scripts restored", sector)
    return saved


@router.post("/knowledge/test", operation_id="testAnswer", dependencies=[Viewer])
async def test_answer(body: Question, data: Store) -> AnswerTest:
    config = data.sector(body.sector)
    answer, source = find_answer(body.question, config.faqs, await data.documents(body.sector))
    return AnswerTest(answer=answer, source=source)


def _view(document: Document) -> DocumentView:
    return DocumentView(**document.model_dump(exclude={"text"}), characters=len(document.text))


@router.get("/knowledge/documents", operation_id="listDocuments", dependencies=[Viewer])
async def list_documents(sector: str, data: Store) -> list[DocumentView]:
    data.sector(sector)
    return [_view(d) for d in await data.documents(sector)]


@router.post("/knowledge/documents", operation_id="uploadDocument", status_code=201)
async def upload_document(
    sector: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    user: Admin,
    data: Store,
) -> DocumentView:
    data.sector(sector)
    name = (file.filename or "document.txt")[:120]
    try:
        text = extract_text(name, await file.read(MAX_FILE_BYTES + 1))
    except UnreadableFile as error:
        raise HTTPException(422, str(error)) from None
    document = Document(
        id="doc_" + uuid.uuid4().hex,
        sector=sector,
        name=name,
        text=text[:MAX_DOCUMENT_CHARS],
        uploaded_at=datetime.now(UTC),
    )
    await data.store.put_item("knowledge", document.id, document.model_dump(mode="json"))
    await data.record(user.email, f"Document uploaded: {name}", document.id)
    return _view(document)


async def _document(data: Data, ident: str) -> Document:
    found = await data.store.get_item("knowledge", ident)
    if not found:
        raise HTTPException(404, "There is no such document.")
    return Document(**found)


@router.patch("/knowledge/documents/{ident}", operation_id="switchDocument")
async def switch_document(
    ident: str, body: DocumentSwitch, user: Admin, data: Store
) -> DocumentView:
    document = (await _document(data, ident)).model_copy(update={"enabled": body.enabled})
    await data.store.put_item("knowledge", ident, document.model_dump(mode="json"))
    await data.record(user.email, f"Document switched {'on' if body.enabled else 'off'}", ident)
    return _view(document)


@router.delete("/knowledge/documents/{ident}", operation_id="deleteDocument", status_code=204)
async def delete_document(ident: str, user: Admin, data: Store) -> None:
    await _document(data, ident)
    await data.store.delete_item("knowledge", ident)
    await data.record(user.email, "Document deleted", ident)


@router.get("/business", operation_id="getBusiness", dependencies=[Viewer])
async def get_business(data: Store) -> BusinessSettings:
    return await data.business()


@router.put("/business", operation_id="updateBusiness")
async def update_business(body: BusinessChange, user: Admin, data: Store) -> BusinessSettings:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    current = (await data.business()).model_dump()
    try:
        saved = BusinessSettings(**{**current, **changes})
    except ValidationError as error:
        raise HTTPException(422, _explain(error)) from None
    await data.store.save_document("business", saved.model_dump(mode="json"))
    await data.record(user.email, "Business settings changed: " + ", ".join(sorted(changes)))
    return saved


@router.get("/customers", operation_id="listCustomers", dependencies=[Viewer])
async def list_customers(data: Store) -> list[Customer]:
    return sorted(await data.store.list_customers(), key=lambda c: c.name.casefold())


@router.put("/customers/{ident}", operation_id="updateCustomer")
async def update_customer(ident: str, body: CustomerChange, user: Staff, data: Store) -> Customer:
    current = await data.store.get_customer(ident)
    if not current:
        raise HTTPException(404, "There is no such customer.")
    phone = normalise_phone(body.phone) if body.phone else None
    if body.phone and not phone:
        raise HTTPException(422, "Enter a phone number with 8 to 15 digits.")
    changes: dict[str, Any] = {
        "name": body.name,
        "email": body.email.lower() or None,
        "language": body.language,
        "phone": phone,
    }
    if phone != current.phone:
        changes["phone_is_wrong"] = False
    saved = current.model_copy(update=changes)
    await data.store.save_customer(saved)
    await data.replan_for(ident)
    await data.record(user.email, "Customer changed", ident)
    return saved


@router.get("/audit", operation_id="listAudit")
async def list_audit(user: Admin, data: Store) -> list[AuditEntry]:
    entries = [AuditEntry(**e) for e in await data.store.list_items("audit")]
    return sorted(entries, key=lambda e: e.at, reverse=True)[:200]
