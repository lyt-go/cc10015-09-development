# -*- coding: utf-8 -*-
"""沉积物岩芯分层样品登记与移交测试。

完整复现需求场景：同站位 A、B 两支 12 厘米岩芯；A 先登记 0-4、4-8、8-12 三段；
改切点期间移交中段并重送原分层列表；校验幂等、标签冻结、库存加总与跨岩芯隔离。
"""
from __future__ import annotations

import pytest

from app.store import store
from app.services.sediment_section import (
    STATUS_CHECKED_IN,
    STATUS_HANDOVER,
    STATUS_REGISTERED,
    STATUS_SIGNED,
    SectionError,
    SedimentSectionService,
)


@pytest.fixture(autouse=True)
def reset_store():
    store.reset()
    yield


def _make_core(sample_no: str, length: float = 12) -> int:
    """在同站位登记一支岩芯母样，返回岩芯ID。"""
    rows = store.rows("sediment_sample")
    core_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
    rows.append({
        "id": core_id,
        "status": "已登记",
        "pending": False,
        "abnormal": False,
        "采样站位": "STAT-CORE",
        "采样深度": "0-12cm",
        "柱状长度": length,
        "岩性描述": "粉砂质黏土",
        "样品编号": sample_no,
        "采样人": "分段测试员",
        "采样时间": "2026-11-28",
        "备注说明": "",
    })
    return core_id


def _sections(core_id: int, spec: list[tuple[str, float, float]]):
    return [
        {"标签": label, "起始深度": start, "结束深度": end}
        for label, start, end in spec
    ]


@pytest.fixture()
def service():
    return SedimentSectionService()


# ============================================================
# 场景主线：A、B 两支 12cm 岩芯，A 登记三段并在改切点期间移交中段
# ============================================================
def test_full_narrative_a_b_cores(service):
    core_a = _make_core("CORE-A")
    core_b = _make_core("CORE-B")

    # 1. 为 A 批量登记 0-4、4-8、8-12
    sections, msg = service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4), ("A-2", 4, 8), ("A-3", 8, 12)])
    )
    assert len(sections) == 3
    assert all(s["岩芯ID"] == core_a for s in sections)
    assert [s["原深度区间"] for s in sections] == ["0 至 4", "4 至 8", "8 至 12"]

    # 母样被标记为已分割
    assert store.find("sediment_sample", core_a)["status"] == "已分割"

    # 2. B 保有独立母样身份：A 的分段不会挂进 B，B 库存完整（12cm 全空）
    b_sections = service.list_sections(core_b)
    assert b_sections == []
    b_inv = service.core_inventory(core_b)
    assert b_inv["岩芯长度"] == 12
    assert b_inv["库存加总长度"] == 0
    assert b_inv["未登记空白长度"] == 12
    assert b_inv["未超原始长度"] is True

    mid = next(s for s in service.list_sections(core_a) if s["分层标签"] == "A-2")

    # 3. 中段单段入库 → 移交（实验员正在办理移交）
    _, msg = service.run_action(mid["id"], "执行入库")
    assert service.get_section(mid["id"])["状态"] == STATUS_CHECKED_IN
    _, msg = service.run_action(mid["id"], "移交样品", operator="实验员甲")
    mid_row = service.get_section(mid["id"])
    assert mid_row["状态"] == STATUS_HANDOVER
    assert mid_row["移交时间"] is not None

    # 4. 分段员此时想更正 4-8 的标签：移交中标签冻结，必须拒绝
    with pytest.raises(SectionError) as exc:
        service.relabel(mid["id"], "A-2-NEW", operator="分段员乙")
    assert "冻结" in str(exc.value)

    # 5. 未移交段仍可更正标签，且分段员能查到余下哪些长度还能调整
    top = next(s for s in service.list_sections(core_a) if s["分层标签"] == "A-1")
    _, relabel_msg = service.relabel(top["id"], "A-1-修订", operator="分段员乙")
    assert "A-1-修订" in relabel_msg
    updated_top = service.get_section(top["id"])
    assert len(updated_top["标签历史"]) == 2  # 原标签历史保留
    # 改回原标签，便于后续重送原列表命中幂等
    service.relabel(top["id"], "A-1", operator="分段员乙")

    available = service.available_intervals(core_a)
    adjustable_labels = {s["分层标签"] for s in available["可调整分段"]}
    assert "A-1" in adjustable_labels and "A-3" in adjustable_labels
    assert "A-2" not in adjustable_labels  # 移交中段不在可调整范围
    assert available["移交中分段"][0]["分层标签"] == "A-2"
    # 三段已铺满 12cm，没有可登记空白区间
    assert available["可登记空白区间"] == []

    # 6. 签收：领取时按段编号与原深度即可确定领取的是哪段
    _, sign_msg = service.run_action(mid["id"], "签收取样", operator="实验员甲")
    signed = service.get_section(mid["id"])
    assert signed["状态"] == STATUS_SIGNED
    assert "签收取样" in sign_msg

    # 7. 已签收段仍可溯源到取自哪支岩芯与原深度，标签历史保留
    trace = service.trace(mid["id"])
    assert trace["母样岩芯ID"] == core_a
    assert trace["母样样品编号"] == "CORE-A"
    assert trace["采样站位"] == "STAT-CORE"
    assert trace["原深度区间"] == "4 至 8"
    assert len(trace["标签历史"]) >= 1
    assert trace["标签历史"][0]["标签"] == "A-2"

    # 8. 重送原分层列表：只生效一次，不新增、不重置已签收状态
    before_ids = [s["id"] for s in service.list_sections(core_a)]
    sections_again, msg = service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4), ("A-2", 4, 8), ("A-3", 8, 12)])
    )
    assert "不重复生效" in msg
    assert [s["id"] for s in sections_again] == before_ids
    assert service.get_section(mid["id"])["状态"] == STATUS_SIGNED
    assert len(service.list_sections(core_a)) == 3

    # 9. 已签收段的动作不可重复办理
    with pytest.raises(SectionError) as exc:
        service.run_action(mid["id"], "移交样品")
    assert "只生效一次" in str(exc.value)

    # 10. 已交接 + 剩余库存加总不得超过原始岩芯长度
    inv = service.core_inventory(core_a)
    assert inv["已交接总长度"] == 4
    assert inv["剩余库存总长度"] == 8
    assert inv["库存加总长度"] == 12
    assert inv["未超原始长度"] is True
    assert {s["分层标签"] for s in inv["已交接分段"]} == {"A-2"}

    # B 完全不受 A 操作影响
    inv_b = service.core_inventory(core_b)
    assert inv_b["已交接总长度"] == 0
    assert inv_b["未登记空白长度"] == 12
    assert inv_b["未超原始长度"] is True


# ============================================================
# 规则：有效分段不得覆盖同一段长度
# ============================================================
def test_overlapping_sections_rejected(service):
    core_a = _make_core("CORE-A")
    service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4), ("A-2", 4, 8), ("A-3", 8, 12)])
    )

    # 长度 12 的母样不可登记两个都含 5 至 7 的子样
    with pytest.raises(SectionError) as exc:
        service.register_sections(
            core_a, _sections(core_a, [("DUP", 5, 7)])
        )
    assert "覆盖" in str(exc.value) or "重叠" in str(exc.value)

    # 同批内重叠同样拒绝，且整批不写入
    core_b = _make_core("CORE-B")
    with pytest.raises(SectionError):
        service.register_sections(
            core_b, _sections(core_b, [("X", 0, 6), ("Y", 5, 10)])
        )
    assert service.list_sections(core_b) == []


def test_section_out_of_core_range_rejected(service):
    core_a = _make_core("CORE-A")
    with pytest.raises(SectionError) as exc:
        service.register_sections(core_a, _sections(core_a, [("OUT", 10, 13)]))
    assert "超出岩芯" in str(exc.value)

    with pytest.raises(SectionError) as exc:
        service.register_sections(core_a, _sections(core_a, [("BAD", 8, 8)]))
    assert "结束深度必须大于起始深度" in str(exc.value)


def test_inventory_sum_cannot_exceed_core_length(service):
    core_b = _make_core("CORE-B")
    # 先占 0-10，再登记 9-12 会因重叠被拒；登记 10-12 后总加总恰好 12
    service.register_sections(core_b, _sections(core_b, [("B-1", 0, 10)]))
    service.register_sections(core_b, _sections(core_b, [("B-2", 10, 12)]))
    inv = service.core_inventory(core_b)
    assert inv["库存加总长度"] == 12
    assert inv["未超原始长度"] is True

    # 任何新增重叠都会被拦，加总永远无法超过 12
    with pytest.raises(SectionError):
        service.register_sections(core_b, _sections(core_b, [("B-3", 11, 12)]))


# ============================================================
# 规则：A 的分段不得挂进 B（母样身份隔离）
# ============================================================
def test_sections_never_cross_cores(service):
    core_a = _make_core("CORE-A")
    core_b = _make_core("CORE-B")
    service.register_sections(core_a, _sections(core_a, [("A-1", 0, 4)]))

    a_sections = service.list_sections(core_a)
    b_sections = service.list_sections(core_b)
    assert len(a_sections) == 1 and a_sections[0]["岩芯ID"] == core_a
    assert b_sections == []

    # 用 B 的岩芯ID查不到 A 的分段，B 的可办理区间仍是完整 0-12
    b_available = service.available_intervals(core_b)
    assert b_available["可调整分段"] == []
    assert b_available["可登记空白区间"] == [
        {"起始深度": 0, "结束深度": 12, "分段长度": 12}
    ]

    # 溯源始终指向母样 A，绝不会被挂进 B
    trace = service.trace(a_sections[0]["id"])
    assert trace["母样岩芯ID"] == core_a
    assert trace["母样岩芯ID"] != core_b

    # 不存在的岩芯不能登记
    with pytest.raises(SectionError) as exc:
        service.register_sections(9999, _sections(9999, [("X", 0, 1)]))
    assert "不存在" in str(exc.value)


# ============================================================
# 规则：分层样品列表对单段执行入库与移交，状态按顺序流转
# ============================================================
def test_single_section_lifecycle_and_action_order(service):
    core_a = _make_core("CORE-A")
    sections, _ = service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4)])
    )
    sid = sections[0]["id"]
    assert service.get_section(sid)["状态"] == STATUS_REGISTERED

    # 未入库不能移交
    with pytest.raises(SectionError) as exc:
        service.run_action(sid, "移交样品")
    assert "入库" in str(exc.value)

    service.run_action(sid, "执行入库")
    service.run_action(sid, "移交样品", operator="实验员甲")

    # 未签收完成不能再次入库
    with pytest.raises(SectionError) as exc:
        service.run_action(sid, "执行入库")
    assert "只生效一次" in str(exc.value)

    service.run_action(sid, "签收取样", operator="实验员甲")
    assert service.get_section(sid)["状态"] == STATUS_SIGNED
    assert service.get_section(sid)["pending"] is False

    # 签收后切点与标签全部冻结
    with pytest.raises(SectionError):
        service.relabel(sid, "NEW")
    with pytest.raises(SectionError):
        service.adjust_interval(sid, 1, 3)


# ============================================================
# 规则：切点调整只允许在未移交段进行，且仍受重叠约束
# ============================================================
def test_interval_adjustment_rules(service):
    core_a = _make_core("CORE-A")
    service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4), ("A-2", 4, 8), ("A-3", 8, 12)])
    )
    first = service.list_sections(core_a)[0]

    # 把 0-4 调成 0-3（端点相接允许），释放 3-4
    updated, msg = service.adjust_interval(first["id"], 0, 3, operator="分段员乙")
    assert updated["原深度区间"] == "0 至 3"
    assert len(updated["切点历史"]) == 2
    assert "已调整" in msg

    # 与邻段重叠则拒绝
    with pytest.raises(SectionError) as exc:
        service.adjust_interval(first["id"], 0, 5)
    assert "重叠" in str(exc.value)

    # 释放出来的 3-4 可以补登
    gap, _ = service.register_sections(core_a, _sections(core_a, [("A-GAP", 3, 4)]))
    assert gap[0]["原深度区间"] == "3 至 4"

    # 移交并签收中段后，中段切点冻结
    mid = next(s for s in service.list_sections(core_a) if s["分层标签"] == "A-2")
    service.run_action(mid["id"], "执行入库")
    service.run_action(mid["id"], "移交样品")
    service.run_action(mid["id"], "签收取样")
    with pytest.raises(SectionError) as exc:
        service.adjust_interval(mid["id"], 4, 7)
    assert "冻结" in str(exc.value)


# ============================================================
# 联动：分层样品同步进样品登记模块，可随单段状态更新
# ============================================================
def test_sections_mirror_into_sample_registry(service):
    core_a = _make_core("CORE-A")
    sections, _ = service.register_sections(
        core_a, _sections(core_a, [("A-1", 0, 4), ("A-2", 4, 8)])
    )
    mirrored = [
        r for r in store.rows("sample_registry")
        if r.get("样品类型") == "沉积物分层样品" and r.get("岩芯ID") == core_a
    ]
    assert len(mirrored) == 2
    mid = next(s for s in sections if s["分层标签"] == "A-2")

    service.run_action(mid["id"], "执行入库")
    service.run_action(mid["id"], "移交样品", operator="实验员甲")

    row = store.find_one_by("sample_registry", "分层样品ID", mid["id"])
    assert row is not None
    assert row["status"] == "已移交"
    assert "原深度=4 至 8" in row["备注说明"]
    assert f"母样岩芯ID={core_a}" in row["备注说明"]

    # 未移交段标签更正会同步到登记备注
    top = next(s for s in sections if s["分层标签"] == "A-1")
    service.relabel(top["id"], "A-1-修订")
    row_top = store.find_one_by("sample_registry", "分层样品ID", top["id"])
    assert "当前标签=A-1-修订" in row_top["备注说明"]
