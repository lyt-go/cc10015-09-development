"""沉积物岩芯分层样品接口。

围绕「对指定岩芯批量登记实际分出的各段」提供 REST 接口：
- 批量登记/幂等重送分层列表
- 单段入库、移交、签收、标签更正、切点调整
- 可办理区间、岩芯库存与单段溯源查询

路由全部挂在 /api/sediment-sections 前缀下，与通用资源路由 /api/{module}
不发生路径冲突。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.sediment_section import (
    ACTION_CHECK_IN,
    ACTION_HANDOVER,
    ACTION_SIGN,
    SectionError,
    SedimentSectionService,
)

router = APIRouter(prefix="/api/sediment-sections", tags=["沉积物分层样品"])
service = SedimentSectionService()


class SectionInput(BaseModel):
    标签: str = ""
    起始深度: float
    结束深度: float


class BatchSectionPayload(BaseModel):
    岩芯ID: int
    分段: list[SectionInput] = Field(default_factory=list)
    操作人: str | None = None


class SectionActionPayload(BaseModel):
    action: str
    操作人: str | None = None
    remark: str | None = None


class RelabelPayload(BaseModel):
    新标签: str
    操作人: str | None = None


class IntervalPayload(BaseModel):
    起始深度: float
    结束深度: float
    操作人: str | None = None


def _fail(message: str) -> ActionResult:
    return ActionResult(ok=False, message=message, entry=None)


@router.post("/cores/{core_id}/sections", response_model=ActionResult)
def register_sections(core_id: int, payload: BatchSectionPayload) -> ActionResult:
    """对指定岩芯批量登记分层样品；重送同一份分层列表只生效一次。"""
    if payload.岩芯ID != core_id:
        return _fail("路径中的岩芯ID与请求体岩芯ID不一致")
    try:
        sections, message = service.register_sections(
            core_id,
            [item.model_dump() for item in payload.分段],
        )
    except SectionError as exc:
        return _fail(str(exc))
    return ActionResult(ok=True, message=message, entry={"分段": sections, "数量": len(sections)})


@router.get("/cores/{core_id}/sections")
def list_core_sections(core_id: int) -> dict[str, Any]:
    """查询指定岩芯的全部分层样品（含已移交/已签收段）。"""
    try:
        sections = service.list_sections(core_id)
    except SectionError as exc:
        return {"ok": False, "message": str(exc), "items": []}
    return {"ok": True, "items": sections, "total": len(sections)}


@router.get("/cores/{core_id}/available-intervals")
def available_intervals(core_id: int) -> dict[str, Any]:
    """查询岩芯仍可登记/可调整的区间（改切点期间用于确认还能办理哪些长度）。"""
    try:
        return {"ok": True, **service.available_intervals(core_id)}
    except SectionError as exc:
        return {"ok": False, "message": str(exc)}


@router.get("/cores/{core_id}/inventory")
def core_inventory(core_id: int) -> dict[str, Any]:
    """查询岩芯的已交接与剩余库存，校验加总不超过原始岩芯长度。"""
    try:
        return {"ok": True, **service.core_inventory(core_id)}
    except SectionError as exc:
        return {"ok": False, "message": str(exc)}


@router.get("/sections/{section_id}")
def trace_section(section_id: int) -> dict[str, Any]:
    """单段溯源：取自哪支岩芯、原深度、标签历史与交接记录。"""
    try:
        return {"ok": True, **service.trace(section_id)}
    except SectionError as exc:
        return {"ok": False, "message": str(exc)}


@router.post("/sections/{section_id}/actions", response_model=ActionResult)
def section_action(section_id: int, payload: SectionActionPayload) -> ActionResult:
    """单段动作：执行入库 / 移交样品 / 签收取样，按段幂等。"""
    try:
        entry, message = service.run_action(
            section_id,
            payload.action.strip(),
            operator=payload.操作人,
            remark=payload.remark,
        )
    except SectionError as exc:
        return _fail(str(exc))
    return ActionResult(ok=True, message=message, entry=entry)


@router.post("/sections/{section_id}/relabel", response_model=ActionResult)
def relabel_section(section_id: int, payload: RelabelPayload) -> ActionResult:
    """更正未移交分段的标签；移交中/已签收段标签冻结，历史保留。"""
    try:
        entry, message = service.relabel(
            section_id, payload.新标签, operator=payload.操作人
        )
    except SectionError as exc:
        return _fail(str(exc))
    return ActionResult(ok=True, message=message, entry=entry)


@router.post("/sections/{section_id}/interval", response_model=ActionResult)
def adjust_section_interval(section_id: int, payload: IntervalPayload) -> ActionResult:
    """调整未移交分段的切点；移交中/已签收段切点冻结。"""
    try:
        entry, message = service.adjust_interval(
            section_id,
            payload.起始深度,
            payload.结束深度,
            operator=payload.操作人,
        )
    except SectionError as exc:
        return _fail(str(exc))
    return ActionResult(ok=True, message=message, entry=entry)
