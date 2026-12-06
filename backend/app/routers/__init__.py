"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import cross_module, resource, retrieval

# retrieval 的固定前缀路由必须先于 resource 的 /{module} 动态路由注册，
# 否则 /api/retrieval 会被当成未知模块 key 拦截。
ROUTERS = [
    retrieval.router,
    retrieval.archive_router,
    cross_module.router,
    resource.router,
]
