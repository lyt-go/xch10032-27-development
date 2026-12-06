"""资料整编领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

缺件时新增“待补档”状态：整编档案发现缺件可先登记为待补档；
档案员递交正式补档并完成整编后，由查阅申请待补档服务回传与原申请
关联的补档凭据（见 app.services.retrieval_supplement）。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class HydrologyArchiveService(BaseModuleService):
    MODULE = "hydrology_archive"
    ENTITY = "整编档案"
    OPERATION_TERM = "开始整编"
    ACTION_HOLD = None
    LIST_FIELDS = ["整编年度", "整编项目", "原始数据", "整编成果", "整编规范", "整编人", "完成日期", "备注说明"]
    REQUIRED_FIELDS = ["整编年度", "整编项目", "原始数据"]
    # 待补档：整编档案缺件时的挂起状态；已补档：正式补档完成并回传凭据。
    STATUS_ORDER = ["待整编", "整编中", "待补档", "已补档", "已审查", "已刊印", "已归档"]
    ACTION_RULES = {
        "开始整编": "整编中",
        "完成整编": "已审查",
        "审查确认": "已刊印",
        "刊印发文": "已归档",
        "缺件待补档": "待补档",
    }
    NEGATIVE_ACTIONS = []
