"""查阅申请待补档路由：公众服务的待补档办理入口。

路由分两组：
- ``/api/retrieval/...``：查阅申请、材料、窗口领取、交付尝试、发送号回查、待补档列表；
- ``/api/hydrology_archive/{id}/supplement-return``：资料整编完成正式补档后
  回传与原申请关联的补档凭据（业务逻辑在 RetrievalSupplementService）。

路由层只做参数转换与异常映射，不做业务判断（状态流转全部在 services 层）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.retrieval_supplement import (
    DomainError,
    NotFoundError,
    retrieval_service,
)

router = APIRouter(prefix="/api/retrieval", tags=["公众服务-查阅申请待补档"])
archive_router = APIRouter(prefix="/api/hydrology_archive", tags=["资料整编-补档凭据回传"])


def _call(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DomainError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---- 请求模型 ----

class MaterialInput(BaseModel):
    code: str | None = None
    name: str
    kind: str | None = None
    status: str | None = None
    note: str | None = None


class CaseCreateBody(BaseModel):
    case_no: str | None = None
    title: str
    applicant: str
    request_kind: str | None = "历史流量查阅"
    subject: str | None = None
    contact: str | None = None
    remark: str | None = None
    materials: list[MaterialInput] = Field(default_factory=list)


class PreacceptBody(BaseModel):
    window_id: str = "W01"
    operator: str | None = None
    note: str | None = None


class ClaimBody(BaseModel):
    window_id: str
    kind: str = "再次领取"
    operator: str | None = None
    applicant: str | None = None
    claim_no: str | None = None


class ResendCheckBody(BaseModel):
    window_id: str | None = None


class DeliverBody(BaseModel):
    window_id: str
    credential_code: str | None = None
    claim_no: str | None = None
    send_no: str | None = None
    channel: str | None = None
    operator: str | None = None
    idempotency_key: str | None = None


class ReceiptVerifyBody(BaseModel):
    receipt_no: str | None = None
    send_no: str | None = None
    operator: str | None = None


class CheckBody(BaseModel):
    result: str | None = None
    note: str | None = None
    evidence: str | None = None
    operator: str | None = None


class CompleteBody(BaseModel):
    note: str | None = None
    operator: str | None = None


class ArchiveSupplementBody(BaseModel):
    case_id: int | str | None = None
    case_no: str | None = None
    material_code: str | None = "B"
    signer: str | None = None
    signed_at: str | None = None


class ActionDispatchBody(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


# ---- 根目录：能力清单（便于发现办理入口与动作词表） ----

@router.get("")
def retrieval_root() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "public_service.retrieval_supplement",
        "title": "公众服务·查阅申请待补档办理入口",
        "message": "历史流量查阅 A/B/C 待补档工作流：预受理、再次领取、补档凭据回传、两处交付与回执对账、C 待核。",
        "actions": retrieval_service.ACTION_CATALOG,
        "endpoints": [
            "GET  /api/retrieval/pending",
            "GET  /api/retrieval/cases",
            "POST /api/retrieval/cases",
            "POST /api/retrieval/reset-scenario",
            "GET  /api/retrieval/cases/{case_ref}",
            "POST /api/retrieval/cases/{case_ref}/actions",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/preaccept",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/claims",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/resend-check",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/deliver",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/verify-receipt",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/check",
            "POST /api/retrieval/cases/{case_ref}/materials/{code}/complete",
            "GET  /api/retrieval/windows",
            "GET  /api/retrieval/send-numbers/{send_no}/verify",
            "GET  /api/retrieval/credentials/{code}",
            "POST /api/hydrology_archive/{archive_id}/supplement-return",
        ],
    }


@router.get("/pending")
def pending_board(case_id: str | None = None) -> dict[str, Any]:
    """刷新待补档列表：返回每个申请的材料/窗口/凭据/交付与三项叙事检查。"""
    return _call(retrieval_service.board, case_id)


@router.get("/windows")
def windows() -> dict[str, Any]:
    return {"ok": True, "items": retrieval_service.list_windows()}


@router.get("/cases")
def list_cases(status: str | None = None, keyword: str | None = None) -> dict[str, Any]:
    items = retrieval_service.list_cases(status=status, keyword=keyword)
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/cases")
def create_case(body: CaseCreateBody) -> dict[str, Any]:
    payload = body.model_dump()
    payload["materials"] = [m for m in payload.get("materials", []) if m]
    return _call(retrieval_service.create_case, payload)


@router.post("/reset-scenario")
def reset_scenario() -> dict[str, Any]:
    case = _call(retrieval_service.reset_scenario)
    return {"ok": True, "message": "A/B/C 标准场景已恢复到叙事起点。", "case": case}


@router.get("/cases/{case_ref}")
def get_case(case_ref: str) -> dict[str, Any]:
    return _call(lambda: {"ok": True, "case": retrieval_service.require_case(case_ref)})


@router.post("/cases/{case_ref}/actions")
def dispatch_action(case_ref: str, body: ActionDispatchBody) -> dict[str, Any]:
    """统一中文动作分派，供脚本/自动化按业务动词驱动整条场景。"""
    return _call(retrieval_service.dispatch, case_ref, body.action, body.params)


@router.post("/cases/{case_ref}/materials/{code}/preaccept")
def preaccept(case_ref: str, code: str, body: PreacceptBody) -> dict[str, Any]:
    return _call(
        retrieval_service.preaccept, case_ref, code,
        window_id=body.window_id, operator=body.operator, note=body.note,
    )


@router.post("/cases/{case_ref}/materials/{code}/claims")
def add_claim(case_ref: str, code: str, body: ClaimBody) -> dict[str, Any]:
    return _call(
        retrieval_service.add_claim, case_ref, code,
        window_id=body.window_id, kind=body.kind, operator=body.operator,
        applicant=body.applicant, claim_no=body.claim_no,
    )


@router.post("/cases/{case_ref}/materials/{code}/resend-check")
def resend_check(case_ref: str, code: str, body: ResendCheckBody) -> dict[str, Any]:
    return _call(retrieval_service.resend_check, case_ref, code, window_id=body.window_id)


@router.post("/cases/{case_ref}/materials/{code}/deliver")
def deliver(case_ref: str, code: str, body: DeliverBody) -> dict[str, Any]:
    return _call(
        retrieval_service.deliver, case_ref, code,
        window_id=body.window_id, credential_code=body.credential_code,
        claim_no=body.claim_no, send_no=body.send_no, channel=body.channel,
        operator=body.operator, idempotency_key=body.idempotency_key,
    )


@router.post("/cases/{case_ref}/materials/{code}/verify-receipt")
def verify_receipt(case_ref: str, code: str, body: ReceiptVerifyBody) -> dict[str, Any]:
    return _call(
        retrieval_service.verify_receipt, case_ref, code,
        receipt_no=body.receipt_no, send_no=body.send_no, operator=body.operator,
    )


@router.post("/cases/{case_ref}/materials/{code}/check")
def record_check(case_ref: str, code: str, body: CheckBody) -> dict[str, Any]:
    return _call(
        retrieval_service.record_check, case_ref, code,
        result=body.result, note=body.note, evidence=body.evidence, operator=body.operator,
    )


@router.post("/cases/{case_ref}/materials/{code}/complete")
def complete_material(case_ref: str, code: str, body: CompleteBody) -> dict[str, Any]:
    return _call(
        retrieval_service.complete_material, case_ref, code,
        note=body.note, operator=body.operator,
    )


@router.get("/send-numbers/{send_no}/verify")
def verify_send_number(send_no: str) -> dict[str, Any]:
    return _call(retrieval_service.verify_send_number, send_no)


@router.get("/credentials/{code}")
def get_credential(code: str) -> dict[str, Any]:
    return _call(retrieval_service.get_credential, code)


# ---- 资料整编侧：完成补档 → 回传关联凭据 ----

@archive_router.post("/{archive_id}/supplement-return")
def supplement_return(archive_id: int, body: ArchiveSupplementBody) -> dict[str, Any]:
    case_ref: int | str | None = body.case_id if body.case_id is not None else body.case_no
    return _call(
        retrieval_service.submit_archive_supplement, archive_id,
        case_ref=case_ref, material_code=body.material_code,
        signer=body.signer, signed_at=body.signed_at,
    )
