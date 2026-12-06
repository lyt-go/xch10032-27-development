"""公众服务领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

除通用服务记录流转外，本模块还是“查阅申请待补档”的公众服务办理入口：
对关联了查阅申请（种子服务记录 #9，字段“关联申请编号”）的记录执行待补档
工作流动词时，分派给 RetrievalSupplementService 处理；其余动作仍走基类
状态机（待受理 → 已受理 → 已办结 …）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.retrieval_supplement import (
    DomainError,
    NotFoundError,
    retrieval_service,
)


class PublicServiceService(BaseModuleService):
    MODULE = "public_service"
    ENTITY = "服务记录"
    OPERATION_TERM = "受理请求"
    ACTION_HOLD = None
    LIST_FIELDS = ["服务内容", "服务对象", "服务方式", "服务效果", "反馈评价", "服务人", "服务日期", "备注说明"]
    REQUIRED_FIELDS = ["服务内容", "服务对象", "服务方式"]
    STATUS_ORDER = ["待受理", "已受理", "已办结", "需跟进", "已评价"]
    ACTION_RULES = {"受理请求": "已受理", "提供答复": "已办结", "办结处理": "需跟进", "收集反馈": "已评价"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        params = params or {}
        if action in retrieval_service.WORKFLOW_ACTION_NAMES:
            row = self.get_entry(entry_id)
            if row is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            case_ref = (
                params.get("case_id")
                or params.get("case_no")
                or row.get("关联申请编号")
                or 1
            )
            try:
                result = retrieval_service.dispatch(case_ref, action, params)
            except (DomainError, NotFoundError) as exc:
                return None, str(exc)
            message = result.get("message") if isinstance(result, dict) else None
            return result, message or f"查阅申请待补档动作「{action}」已办理"
        return super().run_action(entry_id, action, params)
