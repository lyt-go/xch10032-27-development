"""查阅申请待补档领域服务（公众服务办理入口）。

业务主线（对应历史流量查阅 A/B/C 场景）：

- 一份查阅申请含多份材料，材料状态独立流转：待补档 / 待核 / 已补齐 / 已交付 / 已办结。
- 窗口（旧窗 W01、接班窗 W02）可对同一材料登记“补答预受理·可领取申请”或“再次领取”。
- 资料整编对缺件档案完成正式补档后，回传与原申请、材料编码、整编档案绑定的
  ``补档凭据``（credential）；凭据回传会中断旧窗尚在响应中的交付尝试。
- 窗口凭“实际签返”的补档凭据办理补答交付：一个凭据只能核销一次、只产生一条
  已受理答复和一条真实送达记录。
- 重新发送前做发送核查：旧窗若已交付则核实原回执（重复尝试只对账不重复送达）；
  旧窗若仍未交付，则接班窗口的再次领取申请保持可继续办理。
- 已交付材料（如 A）保留可核对的发送号，支持回查；未知材料（如 C）只能保持
  “待核”，缺少证据不得登记为“已证实不存在”。

所有写操作都在 store 的事务内完成；跨 ``retrieval_cases`` 与
``hydrology_archive`` 的凭据回传使用 multi_edit 原子提交。
"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from app.seed import RETRIEVAL_CASE_SEED, SEED_ROWS
from app.store import store

COLLECTION = "retrieval_cases"

# 材料状态词表
MAT_PENDING_SUPPLEMENT = "待补档"
MAT_VERIFYING = "待核"
MAT_SUPPLEMENTED = "已补齐"
MAT_DELIVERED = "已交付"
MAT_CLOSED = "已办结"
MAT_CONFIRMED_MISSING = "已核实不存在"
TERMINAL_MATERIAL_STATUS = {MAT_DELIVERED, MAT_CLOSED, MAT_CONFIRMED_MISSING}
PENDING_MATERIAL_STATUS = {MAT_PENDING_SUPPLEMENT, MAT_VERIFYING, MAT_SUPPLEMENTED}

# 申请状态
CASE_PENDING = "待补档"
CASE_IN_PROGRESS = "办理中"
CASE_DONE = "已办结"


class DomainError(Exception):
    """业务规则不满足（路由层映射为 400，消息直接可读）。"""


class NotFoundError(Exception):
    """聚合或资源不存在（路由层映射为 404）。"""


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find_by_ref(rows: list[dict[str, Any]], ref: Any) -> dict[str, Any] | None:
    """路径参数既可以是数字 id，也可以是申请编号（CR-...）。"""
    if ref is None:
        return None
    text = str(ref).strip()
    if text.isdigit():
        target_id = int(text)
        for row in rows:
            if int(row.get("id", -1)) == target_id:
                return row
    for row in rows:
        if str(row.get("case_no", "")) == text:
            return row
    # 容错：编号包含匹配
    for row in rows:
        if text and text in str(row.get("case_no", "")):
            return row
    return None


def _find_material(case: dict[str, Any], code: str) -> dict[str, Any]:
    wanted = str(code or "").strip().upper()
    for mat in case.get("materials", []):
        if str(mat.get("code", "")).upper() == wanted:
            return mat
    raise NotFoundError(f"申请 {case.get('case_no')} 中没有材料 {code}")


def _find_window(case: dict[str, Any], window_id: str) -> dict[str, Any]:
    for win in case.get("windows", []):
        if str(win.get("id")) == str(window_id):
            return win
    raise DomainError(f"窗口 {window_id} 不在申请 {case.get('case_no')} 的办理窗口中")


class RetrievalSupplementService:
    """查阅申请待补档工作流服务（进程内单例即可，状态全部持久化在 store）。"""

    def __init__(self) -> None:
        self.ensure_seed()

    # ------------------------------------------------------------------ seed
    def ensure_seed(self) -> None:
        """首次访问时把 A/B/C 标准场景装入 retrieval_cases 集合。"""
        if store.rows(COLLECTION):
            return
        with store.edit(COLLECTION):
            records = store.rows(COLLECTION)
            records.extend(copy.deepcopy(RETRIEVAL_CASE_SEED))

    def reset_scenario(self) -> dict[str, Any]:
        """恢复叙事起点：重置查阅场景，并把联动的整编档案 9 恢复为“待补档”。"""
        with store.edit(COLLECTION):
            records = store.rows(COLLECTION)
            records.clear()
            records.extend(copy.deepcopy(RETRIEVAL_CASE_SEED))
        with store.edit("hydrology_archive"):
            archives = store.rows("hydrology_archive")
            seed_archive = next(
                (row for row in SEED_ROWS["hydrology_archive"] if row.get("id") == 9),
                None,
            )
            target = next((row for row in archives if row.get("id") == 9), None)
            if seed_archive is not None and target is not None:
                target.clear()
                target.update(copy.deepcopy(seed_archive))
        case = self.get_case(1)
        assert case is not None
        return case

    # ------------------------------------------------------------------ reads
    def list_cases(self, status: str | None = None, keyword: str | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(COLLECTION))
        if status:
            rows = [row for row in rows if row.get("status") == status]
        if keyword:
            kw = keyword.casefold()
            rows = [
                row for row in rows
                if kw in str(row.get("case_no", "")).casefold()
                or kw in str(row.get("title", "")).casefold()
                or kw in str(row.get("applicant", "")).casefold()
            ]
        return rows

    def get_case(self, case_ref: Any) -> dict[str, Any] | None:
        return _find_by_ref(store.rows(COLLECTION), case_ref)

    def require_case(self, case_ref: Any) -> dict[str, Any]:
        case = self.get_case(case_ref)
        if case is None:
            raise NotFoundError(f"查阅申请 {case_ref} 不存在")
        return case

    def list_windows(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for case in store.rows(COLLECTION):
            for win in case.get("windows", []):
                if win["id"] in seen:
                    continue
                seen.add(win["id"])
                claims = [c for c in case.get("claims", []) if c.get("window_id") == win["id"]]
                deliveries = [d for d in case.get("deliveries", []) if d.get("window_id") == win["id"]]
                result.append({
                    **win,
                    "case_no": case.get("case_no"),
                    "claim_count": len(claims),
                    "delivery_count": len(deliveries),
                    "active_claim_nos": [
                        c.get("claim_no") for c in claims if c.get("state") == "已签可领取"
                    ],
                })
        return result

    def verify_send_number(self, send_no: str) -> dict[str, Any]:
        wanted = str(send_no or "").strip()
        if not wanted:
            raise DomainError("缺少发送号")
        for case in store.rows(COLLECTION):
            for log in case.get("send_log", []):
                if str(log.get("send_no")) == wanted:
                    return {
                        "ok": True,
                        "verified": True,
                        "send_no": wanted,
                        "record": log,
                        "matched": {
                            "case_id": case.get("id"),
                            "case_no": case.get("case_no"),
                            "material_code": log.get("material_code"),
                        },
                        "message": f"发送号 {wanted} 在发送台账中核对一致（状态：{log.get('status')}）。",
                    }
            for delivery in case.get("deliveries", []):
                if str(delivery.get("send_no")) == wanted:
                    return {
                        "ok": True,
                        "verified": True,
                        "send_no": wanted,
                        "record": {k: delivery.get(k) for k in (
                            "send_no", "receipt_no", "window_id", "channel",
                            "sent_at", "delivered_at", "receipt_verified")},
                        "matched": {
                            "case_id": case.get("id"),
                            "case_no": case.get("case_no"),
                            "material_code": delivery.get("material_code"),
                        },
                        "message": f"发送号 {wanted} 与送达记录一致，回执 {delivery.get('receipt_no')}。",
                    }
        raise NotFoundError(f"发送号 {wanted} 无法在发送台账中核对")

    def get_credential(self, code: str) -> dict[str, Any]:
        for case in store.rows(COLLECTION):
            for cred in case.get("credentials", []):
                if str(cred.get("code")) == str(code):
                    return {"ok": True, "credential": cred, "case_no": case.get("case_no")}
        raise NotFoundError(f"补档凭据 {code} 不存在")

    # ------------------------------------------------------------- board/list
    def board(self, case_ref: Any | None = None) -> dict[str, Any]:
        cases = self.list_cases()
        if case_ref is not None:
            target = _find_by_ref(cases, case_ref)
            if target is None:
                raise NotFoundError(f"查阅申请 {case_ref} 不存在")
            cases = [target]
        board_cases = [self._board_case(case) for case in cases]
        pending_cases = [c for c in board_cases if c["status"] == CASE_PENDING]
        return {
            "ok": True,
            "title": "查阅申请待补档列表",
            "generated_at": now_str(),
            "total_cases": len(board_cases),
            "pending_cases": len(pending_cases),
            "pending_materials": sum(len(c["pending_codes"]) for c in board_cases),
            "real_b_deliveries": sum(
                1 for c in board_cases for d in c["deliveries"]
                if d.get("material_code") == "B" and d.get("send_no")
            ),
            "c_still_verifying": [
                c["case_no"] for c in board_cases
                if any(m["code"] == "C" and m["status"] == MAT_VERIFYING for m in c["materials"])
            ],
            "cases": board_cases,
        }

    def _board_case(self, case: dict[str, Any]) -> dict[str, Any]:
        materials = []
        for mat in case.get("materials", []):
            materials.append({
                "code": mat.get("code"),
                "name": mat.get("name"),
                "status": mat.get("status"),
                "conclusion": mat.get("conclusion"),
                "missing_confirmed": bool(mat.get("missing_confirmed")),
                "window_id": mat.get("window_id"),
                "send_no": mat.get("send_no"),
                "receipt_no": mat.get("receipt_no"),
                "receipt_verified": bool(mat.get("receipt_verified")),
                "delivered_at": mat.get("delivered_at"),
                "credential_code": mat.get("credential_code"),
                "supplement_archive_id": mat.get("supplement_archive_id"),
                "note": mat.get("note"),
            })
        pending_codes = [m["code"] for m in materials if m["status"] in PENDING_MATERIAL_STATUS]
        deliveries = [
            {
                "id": d.get("id"),
                "delivery_no": d.get("delivery_no"),
                "material_code": d.get("material_code"),
                "window_id": d.get("window_id"),
                "send_no": d.get("send_no"),
                "receipt_no": d.get("receipt_no"),
                "delivered_at": d.get("delivered_at"),
                "receipt_verified": bool(d.get("receipt_verified")),
                "credential_code": d.get("credential_code"),
                "operator": d.get("operator"),
            }
            for d in case.get("deliveries", [])
        ]
        attempts = [
            {
                "id": a.get("id"),
                "attempt_no": a.get("attempt_no"),
                "material_code": a.get("material_code"),
                "window_id": a.get("window_id"),
                "status": a.get("status"),
                "phase": a.get("phase"),
                "created_at": a.get("created_at"),
                "credential_code": a.get("credential_code"),
                "delivery_id": a.get("delivery_id"),
                "note": a.get("note"),
            }
            for a in case.get("attempts", [])
        ]
        credentials = [
            {
                "code": c.get("code"),
                "material_code": c.get("material_code"),
                "source_archive_id": c.get("source_archive_id"),
                "signer": c.get("signer"),
                "signed_at": c.get("signed_at"),
                "status": c.get("status"),
                "used": bool(c.get("used")),
                "used_by_answer_id": c.get("used_by_answer_id"),
            }
            for c in case.get("credentials", [])
        ]
        answers = [
            {
                "answer_no": a.get("answer_no"),
                "material_code": a.get("material_code"),
                "window_id": a.get("window_id"),
                "credential_code": a.get("credential_code"),
                "delivery_id": a.get("delivery_id"),
                "created_at": a.get("created_at"),
                "status": a.get("status"),
            }
            for a in case.get("answers", [])
        ]
        continuable = self._continuable_window(case)
        last_event = case.get("events", [])[-1] if case.get("events") else None
        return {
            "id": case.get("id"),
            "case_no": case.get("case_no"),
            "title": case.get("title"),
            "applicant": case.get("applicant"),
            "status": case.get("status"),
            "created_at": case.get("created_at"),
            "remark": case.get("remark"),
            "windows": case.get("windows", []),
            "materials": materials,
            "pending_codes": pending_codes,
            "deliveries": deliveries,
            "attempts": attempts,
            "credentials": credentials,
            "answers": answers,
            "claims": case.get("claims", []),
            "checks": case.get("checks", []),
            "events": case.get("events", []),
            "continuable_window": continuable,
            "last_event": last_event,
            "narrative_check": self._narrative_check(case, continuable),
        }

    def _continuable_window(self, case: dict[str, Any]) -> dict[str, Any] | None:
        """刷新列表后指出当前仍可继续办理的窗口。

        优先：持有“已签可领取”申请且对应材料尚未送达的窗口；
        其次：申请仍有待核/待补材料时，最近一次与客户交互（领取/主张）的窗口。
        """
        windows = {w["id"]: w for w in case.get("windows", [])}
        materials = {m["code"]: m for m in case.get("materials", [])}
        actionable = [
            c for c in case.get("claims", [])
            if c.get("state") == "已签可领取"
            and materials.get(c.get("material_code"), {}).get("status") not in TERMINAL_MATERIAL_STATUS
        ]
        if actionable:
            claim = sorted(actionable, key=lambda c: str(c.get("signed_at", "")), reverse=True)[0]
            win = windows.get(claim.get("window_id"), {})
            return {
                "window_id": claim.get("window_id"),
                "window_name": win.get("name"),
                "operator": win.get("operator"),
                "claim_no": claim.get("claim_no"),
                "material_code": claim.get("material_code"),
                "reason": f"持有 {claim.get('kind')} 申请 {claim.get('claim_no')}，材料尚未送达，可继续办理。",
            }
        pending = [m for m in case.get("materials", []) if m.get("status") in PENDING_MATERIAL_STATUS]
        if pending:
            claims = sorted(case.get("claims", []), key=lambda c: str(c.get("signed_at", "")), reverse=True)
            if claims:
                claim = claims[0]
                win = windows.get(claim.get("window_id"), {})
                codes = "、".join(m.get("code", "") for m in pending)
                return {
                    "window_id": claim.get("window_id"),
                    "window_name": win.get("name"),
                    "operator": win.get("operator"),
                    "claim_no": claim.get("claim_no"),
                    "material_code": codes,
                    "reason": f"材料 {codes} 仍在待补档/待核，最近受理窗口 {claim.get('window_id')} 可继续核对与办理。",
                }
        return None

    def _narrative_check(self, case: dict[str, Any], continuable: dict[str, Any] | None) -> dict[str, Any]:
        """把 A/B/C 叙事的三项终态检查整理成可断言结构。"""
        mats = {m["code"]: m for m in case.get("materials", [])}
        b_deliveries = [d for d in case.get("deliveries", []) if d.get("material_code") == "B"]
        c_mat = mats.get("C", {})
        a_mat = mats.get("A", {})
        return {
            "a_delivered_send_no": a_mat.get("send_no"),
            "a_receipt_verified": bool(a_mat.get("receipt_verified")),
            "b_real_delivery": {
                "delivered": len(b_deliveries) == 1 and bool(b_deliveries[0].get("send_no")),
                "delivery_count": len(b_deliveries),
                "delivery": b_deliveries[-1] if b_deliveries else None,
                "answer_count": sum(1 for a in case.get("answers", []) if a.get("material_code") == "B"),
                "credential_use_count": sum(
                    1 for c in case.get("credentials", [])
                    if c.get("material_code") == "B" and c.get("used")
                ),
            },
            "c_still_verifying": {
                "code": "C",
                "status": c_mat.get("status"),
                "conclusion": c_mat.get("conclusion"),
                "missing_confirmed": bool(c_mat.get("missing_confirmed")),
                "must_not_be_confirmed_missing": c_mat.get("status") != MAT_CONFIRMED_MISSING
                and not c_mat.get("missing_confirmed"),
            },
            "continuable_window": continuable,
        }

    # ------------------------------------------------------------- mutations
    def _add_event(self, case: dict[str, Any], at: str, by: str, kind: str, text: str) -> None:
        case.setdefault("events", []).append({"at": at, "by": by, "type": kind, "text": text})

    def create_case(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title") or "").strip()
        applicant = str(payload.get("applicant") or "").strip()
        if not title or not applicant:
            raise DomainError("登记查阅申请必须填写标题和申请人")
        with store.edit(COLLECTION):
            cases = store.rows(COLLECTION)
            case_id = _next_id(cases)
            ts = datetime.now().strftime("%Y%m%d%H%M%S")
            case_no = str(payload.get("case_no") or f"CR-NEW-{ts}-{case_id:02d}").strip()
            if _find_by_ref(cases, case_no) is not None:
                raise DomainError(f"申请编号 {case_no} 已存在")
            now = now_str()
            materials = []
            for idx, item in enumerate(payload.get("materials") or [], start=1):
                code = str(item.get("code") or chr(ord("A") + idx - 1)).strip().upper()
                materials.append({
                    "code": code,
                    "name": str(item.get("name") or f"材料{code}"),
                    "kind": str(item.get("kind") or ""),
                    "status": str(item.get("status") or MAT_PENDING_SUPPLEMENT),
                    "conclusion": None,
                    "conclusion_evidence": None,
                    "missing_confirmed": False,
                    "requested_at": now[:10],
                    "window_id": None,
                    "delivery_id": None,
                    "send_no": None,
                    "receipt_no": None,
                    "delivered_at": None,
                    "receipt_verified": False,
                    "credential_code": None,
                    "note": str(item.get("note") or ""),
                })
            case = {
                "id": case_id,
                "case_no": case_no,
                "title": title,
                "request_kind": str(payload.get("request_kind") or "查阅申请"),
                "applicant": applicant,
                "contact": str(payload.get("contact") or ""),
                "subject": str(payload.get("subject") or title),
                "created_at": now,
                "status": CASE_PENDING if any(m["status"] in PENDING_MATERIAL_STATUS for m in materials) else CASE_IN_PROGRESS,
                "remark": str(payload.get("remark") or ""),
                "windows": [
                    {"id": "W01", "name": "一号查阅受理窗口（旧窗）", "role": "原受理窗口",
                     "operator": "窗口受理员", "state": "启用"},
                    {"id": "W02", "name": "二号窗口（接班窗口）", "role": "接班窗口",
                     "operator": "接班受理员", "state": "启用"},
                ],
                "materials": materials,
                "claims": [],
                "attempts": [],
                "deliveries": [],
                "credentials": [],
                "answers": [],
                "checks": [],
                "send_log": [],
                "events": [{"at": now, "by": applicant, "type": "申请登记",
                            "text": f"登记查阅申请 {case_no}，材料：{('、'.join(m['code'] for m in materials) or '未列明')}。"}],
            }
            cases.append(case)
            return {"ok": True, "message": f"查阅申请 {case_no} 已登记，待补档办理入口已就绪。", "case": case}

    def preaccept(
        self,
        case_ref: Any,
        code: str,
        *,
        window_id: str = "W01",
        operator: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        win = _find_window(case, window_id)
        now = now_str()
        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            existing_claim = next(
                (c for c in case["claims"]
                 if c.get("material_code") == mat["code"] and c.get("window_id") == window_id
                 and "预受理" in str(c.get("kind", ""))),
                None,
            )
            if existing_claim is not None:
                open_attempt = next(
                    (a for a in case["attempts"]
                     if a.get("material_code") == mat["code"] and a.get("window_id") == window_id
                     and a.get("status") == "open"),
                    None,
                )
                return {
                    "ok": True,
                    "outcome": "preaccepted_existing",
                    "duplicated": True,
                    "message": f"{win['name']} 对材料 {mat['code']} 的补答预受理与可领取申请 {existing_claim['claim_no']} 已存在，幂等返回。",
                    "claim": existing_claim,
                    "attempt": open_attempt,
                }
            claim_id = _next_id(case["claims"])
            date_compact = now[:10].replace("-", "")
            claim = {
                "id": claim_id,
                "claim_no": f"LK-{window_id}-{mat['code']}-{date_compact}-{claim_id:02d}",
                "case_id": case["id"],
                "material_code": mat["code"],
                "window_id": window_id,
                "kind": "补答预受理",
                "title": f"{mat['code']} 补答预受理·可领取申请",
                "signed": True,
                "applicant_signed": True,
                "signed_at": now,
                "operator": operator or win.get("operator") or "窗口受理员",
                "state": "已签可领取",
                "note": note or "窗口下达补答预受理，签署可领取申请；尚无已交付证明。",
            }
            case["claims"].append(claim)
            attempt_id = _next_id(case["attempts"])
            attempt = {
                "id": attempt_id,
                "attempt_no": f"ATT-{window_id}-{mat['code']}-{attempt_id:04d}",
                "case_id": case["id"],
                "material_code": mat["code"],
                "window_id": window_id,
                "claim_id": claim_id,
                "phase": "响应中",
                "status": "open",
                "created_at": now,
                "updated_at": now,
                "credential_code": None,
                "delivery_id": None,
                "note": "预受理后旧窗启动补答响应，等待档案员签回正式补档。",
            }
            case["attempts"].append(attempt)
            mat["window_id"] = window_id
            mat["claim_id"] = claim_id
            if mat["status"] == MAT_VERIFYING:
                mat["status"] = MAT_PENDING_SUPPLEMENT
            self._add_event(
                case, now, claim["operator"], "补答预受理",
                f"{win['name']} 下达材料 {mat['code']} 的补答预受理，签署可领取申请 {claim['claim_no']}。",
            )
            return {
                "ok": True,
                "outcome": "preaccepted",
                "message": f"旧窗 {window_id} 已预受理 {mat['code']} 的补答并签发可领取申请 {claim['claim_no']}，暂未取得交付证明。",
                "claim": claim,
                "attempt": attempt,
            }

    def add_claim(
        self,
        case_ref: Any,
        code: str,
        *,
        window_id: str,
        kind: str = "再次领取",
        operator: str | None = None,
        applicant: str | None = None,
        claim_no: str | None = None,
    ) -> dict[str, Any]:
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        win = _find_window(case, window_id)
        now = now_str()
        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            existing = next(
                (c for c in case["claims"]
                 if c.get("material_code") == mat["code"] and c.get("window_id") == window_id
                 and c.get("kind") == kind and c.get("state") != "已作废"),
                None,
            )
            if existing is not None:
                return {
                    "ok": True,
                    "outcome": "claim_existing",
                    "duplicated": True,
                    "message": f"{win['name']} 的{kind}记录 {existing['claim_no']} 已存在，幂等返回。",
                    "claim": existing,
                }
            claim_id = _next_id(case["claims"])
            date_compact = now[:10].replace("-", "")
            claim = {
                "id": claim_id,
                "claim_no": claim_no or f"LK-{window_id}-{mat['code']}-{date_compact}-{claim_id:02d}",
                "case_id": case["id"],
                "material_code": mat["code"],
                "window_id": window_id,
                "kind": kind,
                "title": f"{mat['code']} {kind}",
                "signed": True,
                "applicant_signed": True,
                "signed_at": now,
                "operator": operator or win.get("operator") or "窗口受理员",
                "applicant": applicant or case.get("applicant"),
                "state": "已签可领取",
                "note": f"申请人在{win['name']}办理{kind}。",
            }
            case["claims"].append(claim)
            self._add_event(
                case, now, claim["operator"], "再次领取",
                f"申请人在{win['name']}（接班窗口）对材料 {mat['code']} {kind}，领取申请 {claim['claim_no']} 有效，可继续办理。",
            )
            return {
                "ok": True,
                "outcome": "claim_registered",
                "message": f"接班窗口 {window_id} 已收到申请人对 {mat['code']} 的{kind}（{claim['claim_no']}），该窗口可继续办理。",
                "claim": claim,
            }

    def submit_archive_supplement(
        self,
        archive_id: int,
        *,
        case_ref: Any = None,
        material_code: str | None = None,
        signer: str | None = None,
        signed_at: str | None = None,
    ) -> dict[str, Any]:
        """资料整编完成正式补档 → 回传与原申请关联的补档凭据，并中断旧窗响应。"""
        now = now_str()
        with store.multi_edit(COLLECTION, "hydrology_archive") as snapshots:
            cases = snapshots[COLLECTION]
            archives = snapshots["hydrology_archive"]
            archive = next((row for row in archives if int(row.get("id", -1)) == int(archive_id)), None)
            if archive is None:
                raise NotFoundError(f"整编档案 {archive_id} 不存在")
            resolved_ref = case_ref if case_ref is not None else archive.get("关联申请编号")
            case = _find_by_ref(cases, resolved_ref) if resolved_ref is not None else None
            if case is None:
                raise DomainError(f"整编档案 {archive_id} 未关联到有效的查阅申请（关联申请编号：{archive.get('关联申请编号')}）")
            code = str(material_code or archive.get("补档材料") or "").strip().upper()
            if not code:
                raise DomainError("无法确定补档凭据对应的材料编码（如 B）")
            mat = _find_material(case, code)
            link_no = archive.get("关联申请编号")
            if link_no and str(link_no) != str(case.get("case_no")):
                raise DomainError(
                    f"档案关联申请 {link_no} 与本次办理申请 {case.get('case_no')} 不一致，禁止跨申请回传凭据"
                )

            # 幂等：同一档案 + 同一材料只回传一次凭据
            existing_cred = next(
                (c for c in case["credentials"]
                 if c.get("source_archive_id") == archive["id"] and c.get("material_code") == code),
                None,
            )
            if existing_cred is not None:
                archive["status"] = "已补档"
                archive["pending"] = False
                archive["补档凭据号"] = existing_cred["code"]
                return {
                    "ok": True,
                    "outcome": "credential_existing",
                    "duplicated": True,
                    "message": f"档案 {archive_id} 对材料 {code} 的补档凭据 {existing_cred['code']} 已回传，幂等返回。",
                    "credential": existing_cred,
                    "archive": archive,
                    "interrupted_attempts": [],
                    "case_id": case["id"],
                    "case_no": case["case_no"],
                }

            cred_seq = len(case.get("credentials", [])) + 1
            date_compact = now[:10].replace("-", "")
            cred_code = f"BD-{case['id']:03d}-{code}-{date_compact}-{cred_seq:02d}"
            signer_name = signer or archive.get("整编人") or "档案员"
            signed_time = signed_at or now
            credential = {
                "id": _next_id(case.get("credentials", [])),
                "code": cred_code,
                "case_id": case["id"],
                "case_no": case["case_no"],
                "material_code": code,
                "source": "资料整编",
                "source_module": "hydrology_archive",
                "source_archive_id": archive["id"],
                "archive_project": archive.get("整编项目"),
                "archive_no": archive.get("整编项目"),
                "signer": signer_name,
                "signed_at": signed_time,
                "issued_at": now,
                "status": "有效",
                "used": False,
                "used_by_answer_id": None,
                "used_by_delivery_id": None,
                "note": "资料整编完成正式补档后回传，与原查阅申请及材料编码绑定；一个凭据只承担一次已受理答复。",
            }
            case.setdefault("credentials", []).append(credential)

            # 档案侧状态流转：缺件待补档 → 已补档（凭据号回填）
            archive["status"] = "已补档"
            archive["pending"] = False
            archive["abnormal"] = False
            archive["补档凭据号"] = cred_code

            # 材料侧：正式补档已签回，变为“已补齐·待凭凭据办理补答”
            mat["status"] = MAT_SUPPLEMENTED
            mat["credential_code"] = cred_code
            mat["supplement_archive_id"] = archive["id"]
            mat["supplement_signed_at"] = signed_time

            # 中断旧窗尚在响应中的交付尝试（档案签回迟到、响应被正式补档取代）
            interrupted: list[dict[str, Any]] = []
            for attempt in case.get("attempts", []):
                if attempt.get("material_code") == code and attempt.get("status") == "open":
                    attempt["status"] = "interrupted"
                    attempt["phase"] = "响应中断"
                    attempt["updated_at"] = now
                    attempt["interrupt_reason"] = (
                        f"档案员 {signer_name} 签回 {code} 的正式补档并回传凭据 {cred_code}，"
                        "旧窗响应中断，改由凭据核验后办理交付。"
                    )
                    interrupted.append(attempt)

            self._add_event(
                case, now, signer_name, "补档凭据回传",
                f"资料整编档案 {archive['id']}（{archive.get('整编项目')}）完成 {code} 正式补档，"
                f"回传凭据 {cred_code}，关联原申请 {case['case_no']}。",
            )
            for attempt in interrupted:
                self._add_event(
                    case, now, "系统", "旧窗响应中断",
                    f"{attempt['attempt_no']}（{attempt.get('window_id')}）因正式补档凭据回传而中断。",
                )
            return {
                "ok": True,
                "outcome": "credential_issued",
                "message": (
                    f"档案员 {signer_name} 递交材料 {code} 的正式补档，资料整编完成并回传凭据 {cred_code}；"
                    f"已中断 {len(interrupted)} 个旧窗在途响应。"
                ),
                "credential": credential,
                "archive": archive,
                "interrupted_attempts": interrupted,
                "case_id": case["id"],
                "case_no": case["case_no"],
            }

    def resend_check(
        self,
        case_ref: Any,
        code: str,
        *,
        window_id: str | None = None,
    ) -> dict[str, Any]:
        """重新发送前核查：旧窗是否已交付；已交付则指向原回执，未交付则给出可继续窗口。"""
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        if window_id is None:
            preaccept = next(
                (c for c in case.get("claims", [])
                 if c.get("material_code") == code and "预受理" in str(c.get("kind", ""))),
                None,
            )
            window_id = preaccept["window_id"] if preaccept else (case.get("windows", [{}])[0].get("id") if case.get("windows") else "W01")
        win = _find_window(case, window_id)
        own_deliveries = [
            d for d in case.get("deliveries", [])
            if d.get("material_code") == code and d.get("window_id") == window_id
        ]
        own_latest = own_deliveries[-1] if own_deliveries else None
        authoritative = [d for d in case.get("deliveries", []) if d.get("material_code") == code]
        authoritative_latest = authoritative[-1] if authoritative else None
        open_attempts = [
            a for a in case.get("attempts", [])
            if a.get("material_code") == code and a.get("window_id") == window_id
            and a.get("status") in ("open", "interrupted")
        ]
        cred = next((c for c in case.get("credentials", []) if c.get("material_code") == code), None)

        # 下一次领取可继续的窗口：其他窗口持有“再次领取”有效申请且材料尚未送达
        next_claim = None
        for claim in sorted(
            (c for c in case.get("claims", []) if c.get("material_code") == code),
            key=lambda c: str(c.get("signed_at", "")),
            reverse=True,
        ):
            if claim.get("window_id") != window_id and claim.get("state") == "已签可领取":
                if mat.get("status") not in TERMINAL_MATERIAL_STATUS:
                    next_claim = claim
                    break
        next_window = None
        if next_claim is not None:
            nw = next((w for w in case["windows"] if w["id"] == next_claim["window_id"]), {})
            next_window = {
                "window_id": next_claim["window_id"],
                "window_name": nw.get("name"),
                "operator": nw.get("operator"),
                "claim_no": next_claim["claim_no"],
                "kind": next_claim.get("kind"),
                "continuable": True,
                "reason": "旧窗尚未交付，接班窗口的再次领取申请有效，下一次领取可凭补档凭据继续办理。",
            }

        old_delivered = own_latest is not None
        if old_delivered:
            recommendation = (
                f"旧窗 {window_id} 已交付材料 {code}（发送号 {own_latest.get('send_no')}）；"
                "重新发送前必须核实原回执，不得重复送达。"
            )
        elif authoritative_latest is not None:
            recommendation = (
                f"旧窗 {window_id} 自身未交付；材料 {code} 已由窗口 {authoritative_latest.get('window_id')} 真实送达，"
                f"应核实原回执 {authoritative_latest.get('receipt_no')}，本次发送按重复对账处理。"
            )
        else:
            recommendation = (
                f"旧窗 {window_id} 尚未交付（在途响应状态："
                f"{('、'.join(a.get('status', '') for a in open_attempts)) or '无'}）；"
                + (f"下一次领取可在 {next_window['window_id']} 继续办理。" if next_window else "可凭补档凭据在已受理窗口继续交付。")
            )
        return {
            "ok": True,
            "case_no": case.get("case_no"),
            "material_code": code,
            "checked_window_id": window_id,
            "checked_window_name": win.get("name"),
            "old_window": {
                "window_id": window_id,
                "delivered": old_delivered,
                "delivery": own_latest,
                "interrupted_attempts": [
                    {"attempt_no": a.get("attempt_no"), "status": a.get("status"), "phase": a.get("phase")}
                    for a in open_attempts
                ],
                "original_receipt": (
                    {
                        "send_no": own_latest.get("send_no"),
                        "receipt_no": own_latest.get("receipt_no"),
                        "receipt_verified": bool(own_latest.get("receipt_verified")),
                        "delivered_at": own_latest.get("delivered_at"),
                    } if own_latest else None
                ),
            },
            "authoritative_delivery": authoritative_latest,
            "credential": cred,
            "next_pickup": next_window,
            "recommendation": recommendation,
        }

    def verify_receipt(
        self,
        case_ref: Any,
        code: str,
        *,
        receipt_no: str | None = None,
        send_no: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        now = now_str()
        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            deliveries = [d for d in case.get("deliveries", []) if d.get("material_code") == code]
            target = None
            if receipt_no:
                target = next((d for d in deliveries if d.get("receipt_no") == receipt_no), None)
            elif send_no:
                target = next((d for d in deliveries if d.get("send_no") == send_no), None)
            else:
                target = deliveries[-1] if deliveries else None
            if target is None:
                raise DomainError(f"材料 {code} 没有可核实的原回执/发送记录")
            target["receipt_verified"] = True
            target["verified_at"] = now
            self._add_event(
                case, now, operator or "窗口复核", "回执核实",
                f"核实材料 {code} 原回执 {target.get('receipt_no')}（发送号 {target.get('send_no')}，"
                f"交付窗口 {target.get('window_id')}），回执与送达记录一致。",
            )
            return {
                "ok": True,
                "outcome": "receipt_verified",
                "message": f"原回执 {target.get('receipt_no')} 已核实，发送号 {target.get('send_no')} 与真实送达记录一致。",
                "delivery": target,
                "material": {k: mat.get(k) for k in ("code", "status", "send_no", "receipt_no", "receipt_verified")},
            }

    def record_check(
        self,
        case_ref: Any,
        code: str,
        *,
        result: str | None = None,
        note: str | None = None,
        evidence: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        """根据原申请继续核对未知或已补齐的材料。

        关键约束：C 这类“尚未查清”的材料，没有证据不得登记为“已证实不存在”。
        """
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        now = now_str()
        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            check = next((c for c in case.get("checks", []) if c.get("material_code") == code), None)
            if check is None:
                check_id = _next_id(case.get("checks", []))
                check = {
                    "id": check_id,
                    "check_no": f"CHK-{code}-{now[:10].replace('-', '')}-{check_id:02d}",
                    "case_id": case["id"],
                    "material_code": code,
                    "state": "核对中",
                    "owner": operator or "档案核对员",
                    "opened_at": now,
                    "last_note": "",
                    "updates": [],
                }
                case.setdefault("checks", []).append(check)
            text = (note or result or "").strip()
            update = {"at": now, "by": operator or check.get("owner") or "档案核对员", "note": text, "result": result}
            check.setdefault("updates", []).append(update)
            check["last_note"] = text or check.get("last_note", "")

            normalized = str(result or "").strip()
            missing_terms = ("不存在", "证实缺失", "查无此件")
            if any(term in normalized for term in missing_terms) or (note and any(term in note for term in ("已证实不存在", "确认不存在"))):
                if not str(evidence or "").strip():
                    raise DomainError(
                        f"材料 {code} 尚未查清：登记“已证实不存在”必须附核查证据；"
                        "当前只能保持“待核”继续核对，不能写成已证实不存在。"
                    )
                mat["status"] = MAT_CONFIRMED_MISSING
                mat["missing_confirmed"] = True
                mat["conclusion"] = "已证实不存在"
                mat["conclusion_evidence"] = evidence
                check["state"] = "已核实不存在"
                self._add_event(case, now, update["by"], "核查结论",
                                f"材料 {code} 凭证据登记为已证实不存在：{evidence}。")
            elif any(term in normalized for term in ("已找到", "已补齐", "已查清", "找到", "补齐")):
                mat["status"] = MAT_SUPPLEMENTED
                mat["conclusion"] = normalized or "已找到/已补齐"
                mat["conclusion_evidence"] = evidence or text
                check["state"] = "已找到待交付"
                self._add_event(case, now, update["by"], "核对进展",
                                f"材料 {code} 核对有结果（{normalized}），状态更新为已补齐：{text}")
            else:
                # 继续核对 / 待核 / 未知：保持待核，绝不推导为不存在
                if mat["status"] not in TERMINAL_MATERIAL_STATUS:
                    mat["status"] = MAT_VERIFYING
                check["state"] = "核对中"
                self._add_event(case, now, update["by"], "继续核对",
                                f"按原申请继续核对材料 {code}：{text or '暂无新进展，保持待核'}")
            self._recompute_case_status(case)
            return {
                "ok": True,
                "outcome": "check_recorded",
                "message": f"材料 {code} 的核对进展已登记，当前状态：{mat['status']}。",
                "material": {k: mat.get(k) for k in (
                    "code", "status", "conclusion", "missing_confirmed", "conclusion_evidence")},
                "check": check,
            }

    def complete_material(
        self,
        case_ref: Any,
        code: str,
        *,
        note: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        """允许先办结已经交付/已有材料的件，不必等待其余缺件。"""
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        now = now_str()
        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            has_delivery = any(d.get("material_code") == code for d in case.get("deliveries", []))
            if mat.get("status") not in (MAT_DELIVERED, MAT_CLOSED) and not has_delivery:
                raise DomainError(f"材料 {code} 尚未交付，不能办结；可先交付已有材料。")
            mat["status"] = MAT_CLOSED
            self._add_event(case, now, operator or "窗口办理员", "材料办结",
                            f"材料 {code} 已有材料先行办结。{note or ''}".strip())
            self._recompute_case_status(case)
            return {"ok": True, "outcome": "material_closed",
                    "message": f"材料 {code} 已办结；申请其余材料仍可继续核对/补档。",
                    "material": mat, "case_status": case["status"]}

    def deliver(
        self,
        case_ref: Any,
        code: str,
        *,
        window_id: str,
        credential_code: str | None = None,
        claim_no: str | None = None,
        send_no: str | None = None,
        channel: str | None = None,
        operator: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """在某个窗口尝试交付材料；核心是凭据一次性与重复尝试对账。"""
        case = self.require_case(case_ref)
        mat = _find_material(case, code)
        win = _find_window(case, window_id)
        claim = self._resolve_claim(case, code, window_id, claim_no)

        with store.edit(COLLECTION):
            case = self.require_case(case_ref)
            mat = _find_material(case, code)
            win = _find_window(case, window_id)
            claim = self._resolve_claim(case, code, window_id, claim_no)
            now = now_str()

            if idempotency_key:
                prior = next((a for a in case.get("attempts", [])
                              if a.get("idempotency_key") == idempotency_key), None)
                if prior is not None:
                    return self._attempt_snapshot(case, prior, duplicated=True)

            attempt_id = _next_id(case.get("attempts", []))
            attempt = {
                "id": attempt_id,
                "attempt_no": f"ATT-{window_id}-{code}-{attempt_id:04d}",
                "case_id": case["id"],
                "material_code": code,
                "window_id": window_id,
                "claim_id": claim.get("id"),
                "phase": "交付尝试",
                "status": "open",
                "created_at": now,
                "updated_at": now,
                "credential_code": credential_code,
                "delivery_id": None,
                "idempotency_key": idempotency_key,
                "note": f"{win['name']} 尝试交付材料 {code}。",
            }
            case.setdefault("attempts", []).append(attempt)

            # 1) 该材料已有真实送达 → 任何后续尝试只对账、核实原回执，绝不二次送达
            existing = [d for d in case.get("deliveries", []) if d.get("material_code") == code]
            if existing:
                return self._reconcile_duplicate(case, mat, attempt, existing[-1], now)

            # 2) 补答材料必须凭资料整编回传的实际签返凭据
            cred = self._resolve_credential(case, code, credential_code)
            supplement_required = (
                mat.get("status") in (MAT_PENDING_SUPPLEMENT, MAT_SUPPLEMENTED)
                or bool(mat.get("supplement_archive_id"))
            )
            if supplement_required and cred is None:
                attempt["status"] = "blocked"
                attempt["phase"] = "缺少补档凭据"
                attempt["updated_at"] = now
                attempt["note"] = "B 的补答必须使用档案员签回、资料整编回传的补档凭据。"
                raise DomainError(
                    f"材料 {code} 属于补答件，必须先由资料整编完成正式补档并取得关联补档凭据，"
                    "才能在窗口办理补答交付。"
                )
            if cred is not None and cred.get("used"):
                used_delivery = next(
                    (d for d in case.get("deliveries", []) if d.get("id") == cred.get("used_by_delivery_id")),
                    None,
                )
                if used_delivery is not None:
                    return self._reconcile_duplicate(
                        case, mat, attempt, used_delivery, now,
                        reason="credential_already_consumed",
                        credential=cred,
                    )
                attempt["status"] = "blocked"
                attempt["updated_at"] = now
                raise DomainError(f"补档凭据 {cred.get('code')} 已承担过一次已受理答复，不能再次使用。")

            # 3) 首次真实交付：生成发送号/回执，核销凭据，登记唯一已受理答复
            date_compact = now[:10].replace("-", "")
            seq = _next_id(case.get("deliveries", []))
            final_send_no = send_no or f"SF-LS-{date_compact}-{code}-{window_id}-{seq:02d}"
            if any(d.get("send_no") == final_send_no for d in case.get("deliveries", [])) or \
               any(log.get("send_no") == final_send_no for log in case.get("send_log", [])):
                raise DomainError(f"发送号 {final_send_no} 已存在，不能重复使用")
            receipt_no = f"HZ-LS-{date_compact}-{code}-{window_id}-{seq:02d}"
            operator_name = operator or claim.get("operator") or win.get("operator") or "窗口受理员"

            delivery = {
                "id": seq,
                "delivery_no": f"DLV-{date_compact}-{code}-{seq:03d}",
                "case_id": case["id"],
                "material_code": code,
                "window_id": window_id,
                "claim_id": claim.get("id"),
                "credential_code": cred.get("code") if cred else None,
                "send_no": final_send_no,
                "receipt_no": receipt_no,
                "channel": channel or "窗口领取",
                "operator": operator_name,
                "sent_at": now,
                "delivered_at": now,
                "receipt_verified": False,
                "verified_at": None,
                "note": f"凭补档凭据 {cred.get('code') if cred else '（无凭据普通件）'} 在 {win['name']} 真实交付。",
            }
            case.setdefault("deliveries", []).append(delivery)
            case.setdefault("send_log", []).append({
                "send_no": final_send_no,
                "receipt_no": receipt_no,
                "case_id": case["id"],
                "case_no": case["case_no"],
                "material_code": code,
                "window_id": window_id,
                "carrier": delivery["channel"],
                "sent_at": now,
                "signed_at": now,
                "status": "已签收",
                "note": "交付时生成的可核对发送号。",
            })

            answer_id = _next_id(case.get("answers", []))
            answer = {
                "id": answer_id,
                "answer_no": f"ANS-{case['id']:03d}-{code}-{answer_id:02d}",
                "case_id": case["id"],
                "case_no": case["case_no"],
                "material_code": code,
                "window_id": window_id,
                "claim_id": claim.get("id"),
                "credential_code": cred.get("code") if cred else None,
                "delivery_id": delivery["id"],
                "operator": operator_name,
                "created_at": now,
                "status": "已受理答复",
                "note": "使用实际签返补档凭据办理的一次已受理答复；同一凭据只承担一次。",
            }
            case.setdefault("answers", []).append(answer)

            if cred is not None:
                cred["used"] = True
                cred["status"] = "已使用"
                cred["used_by_answer_id"] = answer_id
                cred["used_by_delivery_id"] = delivery["id"]
                cred["used_at"] = now

            mat["status"] = MAT_DELIVERED
            mat["window_id"] = window_id
            mat["delivery_id"] = delivery["id"]
            mat["send_no"] = final_send_no
            mat["receipt_no"] = receipt_no
            mat["delivered_at"] = now
            mat["receipt_verified"] = False
            if cred is not None:
                mat["credential_code"] = cred["code"]

            claim["state"] = "已领取送达"
            claim["delivered_at"] = now
            claim["delivery_id"] = delivery["id"]

            attempt["status"] = "delivered"
            attempt["phase"] = "交付成功"
            attempt["delivery_id"] = delivery["id"]
            attempt["updated_at"] = now
            attempt["note"] = f"真实送达：发送号 {final_send_no}，回执 {receipt_no}。"

            self._add_event(
                case, now, operator_name, "补答交付",
                f"{win['name']} 凭实际签返凭据 {cred.get('code') if cred else '—'} 办理材料 {code} 的补答，"
                f"真实送达，发送号 {final_send_no}，回执 {receipt_no}。",
            )
            if cred is not None:
                self._add_event(case, now, "系统", "凭据核销",
                                f"补档凭据 {cred['code']} 已承担已受理答复 {answer['answer_no']}，不得再次使用。")
            self._recompute_case_status(case)

            return {
                "ok": True,
                "outcome": "delivered",
                "message": f"材料 {code} 已在 {win['name']} 真实送达，发送号 {final_send_no}；凭据一次性核销，已登记唯一已受理答复。",
                "attempt": attempt,
                "delivery": delivery,
                "answer": answer,
                "credential": cred,
                "receipt_verified": False,
                "reconciliation": None,
                "case_status": case["status"],
            }

    # ------------------------------------------------------------- helpers
    def _resolve_claim(self, case: dict[str, Any], code: str, window_id: str, claim_no: str | None) -> dict[str, Any]:
        claims = [c for c in case.get("claims", []) if c.get("material_code") == code and c.get("window_id") == window_id]
        if claim_no:
            claim = next((c for c in claims if c.get("claim_no") == claim_no), None)
            if claim is None:
                raise DomainError(f"窗口 {window_id} 下找不到材料 {code} 的领取申请 {claim_no}")
            return claim
        signed = [c for c in claims if c.get("signed") and c.get("state") != "已作废"]
        if not signed:
            raise DomainError(
                f"窗口 {window_id} 没有材料 {code} 的有效可领取申请；请先办理预受理或登记再次领取。"
            )
        return sorted(signed, key=lambda c: str(c.get("signed_at", "")), reverse=True)[0]

    def _resolve_credential(self, case: dict[str, Any], code: str, credential_code: str | None) -> dict[str, Any] | None:
        creds = [c for c in case.get("credentials", []) if c.get("material_code") == code]
        if credential_code:
            cred = next((c for c in creds if c.get("code") == credential_code), None)
            if cred is None:
                raise DomainError(f"补档凭据 {credential_code} 不存在或不属于材料 {code}")
            if cred.get("case_id") != case.get("id"):
                raise DomainError("补档凭据与查阅申请不匹配")
            return cred
        unused = [c for c in creds if not c.get("used")]
        return unused[-1] if unused else (creds[-1] if creds else None)

    def _reconcile_duplicate(
        self,
        case: dict[str, Any],
        mat: dict[str, Any],
        attempt: dict[str, Any],
        original: dict[str, Any],
        now: str,
        *,
        reason: str = "material_already_delivered",
        credential: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """重复交付尝试：不产生第二条送达，核实并回传原回执。"""
        original["receipt_verified"] = True
        original["verified_at"] = now
        attempt["status"] = "reconciled"
        attempt["phase"] = "重复尝试·核实原回执"
        attempt["delivery_id"] = original.get("id")
        attempt["updated_at"] = now
        attempt["note"] = (
            f"材料 {mat['code']} 已由窗口 {original.get('window_id')} 真实送达"
            f"（发送号 {original.get('send_no')}）；本次尝试不重复交付，已核实原回执 {original.get('receipt_no')}。"
        )
        claim = next((c for c in case.get("claims", []) if c.get("id") == attempt.get("claim_id")), None)
        if claim is not None and claim.get("state") == "已签可领取":
            claim["state"] = "重复领取·回执已核实"
            claim["reconciled_at"] = now
        answer = next((a for a in case.get("answers", []) if a.get("delivery_id") == original.get("id")), None)
        self._add_event(
            case, now, "窗口复核", "重复交付对账",
            f"窗口 {attempt.get('window_id')} 对材料 {mat['code']} 的交付尝试 {attempt['attempt_no']} 命中已送达记录，"
            f"核实原回执 {original.get('receipt_no')}（发送号 {original.get('send_no')}），未重复送达。",
        )
        return {
            "ok": True,
            "outcome": "duplicate_reconciled",
            "message": (
                f"材料 {mat['code']} 只有一次真实送达（窗口 {original.get('window_id')}，"
                f"发送号 {original.get('send_no')}）；本次重复尝试已核实原回执 {original.get('receipt_no')}，"
                "同一补档凭据未承担第二次答复。"
            ),
            "attempt": attempt,
            "delivery": original,
            "answer": answer,
            "credential": credential or next(
                (c for c in case.get("credentials", []) if c.get("code") == original.get("credential_code")),
                None,
            ),
            "receipt_verified": True,
            "reconciliation": {
                "reason": reason,
                "original_window_id": original.get("window_id"),
                "send_no": original.get("send_no"),
                "receipt_no": original.get("receipt_no"),
                "receipt_verified": True,
                "duplicate_attempt_no": attempt.get("attempt_no"),
            },
            "case_status": case.get("status"),
        }

    def _attempt_snapshot(self, case: dict[str, Any], prior: dict[str, Any], *, duplicated: bool) -> dict[str, Any]:
        original = next((d for d in case.get("deliveries", []) if d.get("id") == prior.get("delivery_id")), None)
        if prior.get("status") == "delivered" and original is not None:
            return {
                "ok": True, "outcome": "delivered_idempotent", "duplicated": True,
                "message": f"相同幂等键的交付已完成：发送号 {original.get('send_no')}。",
                "attempt": prior, "delivery": original,
                "answer": next((a for a in case.get("answers", []) if a.get("delivery_id") == original.get("id")), None),
                "credential": None, "receipt_verified": bool(original.get("receipt_verified")),
                "reconciliation": None,
            }
        return {
            "ok": True, "outcome": f"attempt_{prior.get('status')}", "duplicated": duplicated,
            "message": f"幂等键命中既有尝试 {prior.get('attempt_no')}（{prior.get('status')}）。",
            "attempt": prior, "delivery": original, "answer": None,
            "credential": None, "receipt_verified": bool(original and original.get("receipt_verified")),
            "reconciliation": None,
        }

    def _recompute_case_status(self, case: dict[str, Any]) -> None:
        statuses = [m.get("status") for m in case.get("materials", [])]
        if statuses and all(s in TERMINAL_MATERIAL_STATUS for s in statuses):
            case["status"] = CASE_DONE
        elif any(s in PENDING_MATERIAL_STATUS for s in statuses):
            case["status"] = CASE_PENDING
        else:
            case["status"] = CASE_IN_PROGRESS

    # ------------------------------------------------- Chinese action dispatch
    WORKFLOW_ACTION_NAMES = frozenset({
        "刷新待补档列表", "刷新列表", "待补档列表",
        "旧窗预受理", "预受理", "补答预受理",
        "新窗再次领取", "再次领取", "登记再次领取",
        "递交正式补档", "档案员递交补档", "回传补档凭据", "完成整编回传凭据", "补档回传",
        "发送前核查", "重新发送前核查", "重发核查", "resend-check",
        "核实原回执", "核实回执", "回执核实",
        "回查发送号", "查询发送号", "发送号核对",
        "继续核对", "核对材料", "登记核对进展",
        "办结已有材料", "办结材料", "先行办结",
        "尝试交付", "交付", "交付B", "尝试交付B",
        "重置场景", "重置",
    })

    ACTION_CATALOG: list[dict[str, str]] = [
        {"action": "刷新待补档列表", "endpoint": "GET /api/retrieval/pending", "desc": "刷新待补档列表与三项终态检查"},
        {"action": "旧窗预受理", "endpoint": "POST /api/retrieval/cases/{id}/materials/B/preaccept", "desc": "旧窗下达 B 补答预受理并签可领取申请"},
        {"action": "新窗再次领取", "endpoint": "POST /api/retrieval/cases/{id}/materials/B/claims", "desc": "接班窗口登记客户再次领取"},
        {"action": "递交正式补档", "endpoint": "POST /api/hydrology_archive/{archive_id}/supplement-return", "desc": "档案员递交 B 正式补档，整编完成回传关联凭据并中断旧窗响应"},
        {"action": "发送前核查", "endpoint": "POST .../materials/B/resend-check", "desc": "重发前核查旧窗是否已交付，决定核实回执或继续下一次领取"},
        {"action": "尝试交付", "endpoint": "POST .../materials/B/deliver", "desc": "指定窗口凭补档凭据尝试交付 B（凭据一次性，重复则对账）"},
        {"action": "核实原回执", "endpoint": "POST .../materials/B/verify-receipt", "desc": "核实已交付材料的原回执"},
        {"action": "回查发送号", "endpoint": "GET /api/retrieval/send-numbers/{send_no}/verify", "desc": "已交 A 时回查原发送号"},
        {"action": "继续核对", "endpoint": "POST .../materials/C/check", "desc": "按原申请登记 C 的核对进展（不得登记为不存在）"},
        {"action": "办结已有材料", "endpoint": "POST .../materials/A/complete", "desc": "允许先行办结已交付的 A"},
        {"action": "重置场景", "endpoint": "POST /api/retrieval/reset-scenario", "desc": "恢复 A/B/C 标准叙事起点"},
    ]

    def dispatch(self, case_ref: Any, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = params or {}
        a = action.strip()
        p = params

        if a in ("刷新待补档列表", "刷新列表", "待补档列表"):
            return self.board(case_ref)
        if a in ("旧窗预受理", "预受理", "补答预受理"):
            return self.preaccept(case_ref, p.get("material_code", "B"),
                                  window_id=p.get("window_id", "W01"), operator=p.get("operator"), note=p.get("note"))
        if a in ("新窗再次领取", "再次领取", "登记再次领取"):
            return self.add_claim(case_ref, p.get("material_code", "B"),
                                 window_id=p.get("window_id", "W02"), kind=p.get("kind", "再次领取"),
                                 operator=p.get("operator"), applicant=p.get("applicant"), claim_no=p.get("claim_no"))
        if a in ("递交正式补档", "档案员递交补档", "回传补档凭据", "完成整编回传凭据", "补档回传"):
            return self.submit_archive_supplement(
                int(p.get("archive_id", 9)), case_ref=p.get("case_ref") or case_ref,
                material_code=p.get("material_code", "B"), signer=p.get("signer"), signed_at=p.get("signed_at"))
        if a in ("发送前核查", "重新发送前核查", "重发核查", "resend-check"):
            return self.resend_check(case_ref, p.get("material_code", "B"), window_id=p.get("window_id"))
        if a in ("核实原回执", "核实回执", "回执核实"):
            return self.verify_receipt(case_ref, p.get("material_code", "B"),
                                       receipt_no=p.get("receipt_no"), send_no=p.get("send_no"), operator=p.get("operator"))
        if a in ("回查发送号", "查询发送号", "发送号核对"):
            return self.verify_send_number(str(p.get("send_no", "SF-LS-20261118-A01")))
        if a in ("继续核对", "核对材料", "登记核对进展"):
            return self.record_check(case_ref, p.get("material_code", "C"), result=p.get("result"),
                                     note=p.get("note"), evidence=p.get("evidence"), operator=p.get("operator"))
        if a in ("办结已有材料", "办结材料", "先行办结"):
            return self.complete_material(case_ref, p.get("material_code", "A"), note=p.get("note"), operator=p.get("operator"))
        if a in ("尝试交付", "交付", "交付B", "尝试交付B"):
            return self.deliver(
                case_ref, p.get("material_code", "B"), window_id=p.get("window_id", "W01"),
                credential_code=p.get("credential_code"), claim_no=p.get("claim_no"),
                send_no=p.get("send_no"), channel=p.get("channel"), operator=p.get("operator"),
                idempotency_key=p.get("idempotency_key"))
        if a in ("重置场景", "重置"):
            return {"ok": True, "message": "场景已重置。", "case": self.reset_scenario()}
        raise DomainError(f"未知的待补档办理动作：{action}")


retrieval_service = RetrievalSupplementService()
