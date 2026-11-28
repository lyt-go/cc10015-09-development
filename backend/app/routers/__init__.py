"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, sediment_sections

# 分层样品专用路由先注册；其 /api/sediment-sections 前缀与通用 /api/{module} 不冲突。
ROUTERS = [sediment_sections, resource]
