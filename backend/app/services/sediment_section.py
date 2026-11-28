"""沉积物岩芯分层样品领域服务。

背景：岩芯分割后原来只能在「沉积物采样」模块看到整支岩芯的保存备注，缺少
可独立入库、独立移交的分层样品列表。本服务在不改动通用资源骨架的前提下，
为指定岩芯批量登记实际分出的各段，并承担分层样品全生命周期的领域规则：

1. 同一站位的多支岩芯各自保有母样身份，分段必须挂在指定岩芯上，
   绝不能把 A 岩芯的分段挂进 B 岩芯（所有读写都按 core_id 强校验）。
2. 分层样品可单段执行入库与移交；已移交/已签收的段仍保留取自哪支岩芯、
   原深度区间等溯源信息。
3. 一支岩芯的有效分段不得覆盖同一段长度（半开区间 [start, end) 两两不重叠，
   且全部落在 [0, 柱状长度] 内）。
4. 分段员更正标签与实验员办理移交可并发进行：已进入移交流程（含已签收）的
   段标签冻结，签收时按段编号和原深度确定领取物；未移交的段仍可调整标签与
   切点，可调整区间单独查询。
5. 重送同一份分层列表只生效一次（按内容幂等，已存在的段原样返回、不重置状态）。
6. 已签收段落保留完整标签历史。
7. 已交接和剩余库存的区间加总不得超过原始岩芯长度。

数据保存在内存仓库的独立表 ``sediment_section`` 中，表在首次访问时惰性创建，
``store.reset()`` 会随种子重置一并清空。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

SECTION_MODULE = "sediment_section"
CORE_MODULE = "sediment_sample"

# 分层样品状态流转
STATUS_REGISTERED = "待入库"
STATUS_CHECKED_IN = "已入库"
STATUS_HANDOVER = "移交中"
STATUS_SIGNED = "已签收"
STATUS_ORDER = [STATUS_REGISTERED, STATUS_CHECKED_IN, STATUS_HANDOVER, STATUS_SIGNED]

ACTION_CHECK_IN = "执行入库"
ACTION_HANDOVER = "移交样品"
ACTION_SIGN = "签收取样"


class SectionError(Exception):
    """分层样品领域规则被违反时抛出，由路由层转成失败响应。"""


def _table() -> list[dict[str, Any]]:
    """惰性取得分层样品表；store.reset() 后也能自动重建。"""
    return store.rows(SECTION_MODULE)


def _num(value: Any, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise SectionError(f"{field}必须是数字，实际为：{value!r}")
    if result != result or result in (float("inf"), float("-inf")):
        raise SectionError(f"{field}必须是有限数字，实际为：{value!r}")
    return result


def _clean_num(value: float) -> int | float:
    """整数值以 int 输出，避免 0.0 / 4.0 这类展示噪音。"""
    return int(value) if float(value).is_integer() else value


def _interval(section: dict[str, Any]) -> tuple[float, float]:
    return float(section["起始深度"]), float(section["结束深度"])


def _overlaps(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    """半开区间 [start, end) 重叠判定：端点相接不算覆盖同一段长度。"""
    return a_start < b_end and b_start < a_end


class SedimentSectionService:
    """岩芯分层样品的登记、入库、移交、标签/切点维护与库存查询。"""

    # ------------------------------------------------------------------
    # 母样（岩芯）
    # ------------------------------------------------------------------
    def get_core(self, core_id: int) -> dict[str, Any]:
        core = store.find(CORE_MODULE, core_id)
        if core is None:
            raise SectionError(f"岩芯（沉积物样品）{core_id} 不存在，不能登记分层样品")
        return core

    def core_length(self, core: dict[str, Any]) -> float:
        length = _num(core.get("柱状长度"), "柱状长度")
        if length <= 0:
            raise SectionError(f"岩芯 {core.get('id')} 的柱状长度必须为正数，实际为：{length}")
        return length

    def list_sections(self, core_id: int) -> list[dict[str, Any]]:
        self.get_core(core_id)
        rows = [s for s in _table() if int(s["岩芯ID"]) == int(core_id)]
        return sorted(rows, key=lambda s: (float(s["起始深度"]), int(s["id"])))

    # ------------------------------------------------------------------
    # 批量登记分层样品（分层样品列表）
    # ------------------------------------------------------------------
    def register_sections(
        self,
        core_id: int,
        sections: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], str]:
        """对指定岩芯批量登记分层样品。

        整批通过校验才写入（任一段非法则一段都不登记）。重送与已登记段完全
        相同的列表按幂等处理：返回既有段、不新增、不重置任何状态。
        """
        core = self.get_core(core_id)
        length = self.core_length(core)
        if not sections:
            raise SectionError("分层样品列表不能为空，至少需要登记一段")

        parsed: list[dict[str, float | str]] = []
        for index, raw in enumerate(sections):
            label = str(raw.get("标签") or raw.get("分层标签") or "").strip()
            if not label:
                raise SectionError(f"第 {index + 1} 段缺少分层标签")
            start = _num(raw.get("起始深度"), f"第 {index + 1} 段起始深度")
            end = _num(raw.get("结束深度"), f"第 {index + 1} 段结束深度")
            if start < 0:
                raise SectionError(f"分层「{label}」起始深度不能为负数：{_clean_num(start)}")
            if end <= start:
                raise SectionError(
                    f"分层「{label}」结束深度必须大于起始深度，"
                    f"实际区间 [{_clean_num(start)}, {_clean_num(end)})"
                )
            if end > length:
                raise SectionError(
                    f"分层「{label}」区间 [{_clean_num(start)}, {_clean_num(end)}) "
                    f"超出岩芯 {core_id} 的长度 {_clean_num(length)}"
                )
            parsed.append({"标签": label, "起始深度": start, "结束深度": end})

        # 同批内不得互相覆盖
        for i in range(len(parsed)):
            for j in range(i + 1, len(parsed)):
                if _overlaps(
                    float(parsed[i]["起始深度"]), float(parsed[i]["结束深度"]),
                    float(parsed[j]["起始深度"]), float(parsed[j]["结束深度"]),
                ):
                    raise SectionError(
                        f"同批分层「{parsed[i]['标签']}」与「{parsed[j]['标签']}」"
                        f"区间重叠，一支岩芯的有效分段不得覆盖同一段长度"
                    )

        existing = self.list_sections(core_id)

        # 幂等：重送同一份分层列表只生效一次
        if self._same_batch(existing, parsed):
            return [dict(s) for s in existing], "分层列表与已登记内容一致，重送不重复生效"

        # 与该岩芯既有的全部有效分段（含已移交段）不得重叠
        for item in parsed:
            for sec in existing:
                ex_start, ex_end = _interval(sec)
                if _overlaps(
                    float(item["起始深度"]), float(item["结束深度"]), ex_start, ex_end
                ):
                    raise SectionError(
                        f"分层「{item['标签']}」区间 "
                        f"[{_clean_num(float(item['起始深度']))}, "
                        f"{_clean_num(float(item['结束深度']))}) 与已登记分段「{sec['分层标签']}」"
                        f"[{_clean_num(ex_start)}, {_clean_num(ex_end)}) 覆盖了同一段长度"
                    )

        # 库存加总（含本次）不得超过原始岩芯长度
        used = sum(
            float(s["结束深度"]) - float(s["起始深度"]) for s in existing
        ) + sum(
            float(s["结束深度"]) - float(s["起始深度"]) for s in parsed
        )
        if used > length + 1e-9:
            raise SectionError(
                f"已交接和剩余库存的区间加总（{_clean_num(used)}）"
                f"不得超过原始岩芯长度（{_clean_num(length)}）"
            )

        created: list[dict[str, Any]] = []
        next_id = (
            max((int(s.get("id", 0)) for s in _table()), default=0) + 1
        )
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for item in parsed:
            start = float(item["起始深度"])
            end = float(item["结束深度"])
            section = {
                "id": next_id,
                "岩芯ID": int(core_id),
                "样品编号": core.get("样品编号", ""),
                "采样站位": core.get("采样站位", ""),
                "分层标签": item["标签"],
                "起始深度": _clean_num(start),
                "结束深度": _clean_num(end),
                "分段长度": _clean_num(end - start),
                "原深度区间": f"{_clean_num(start)} 至 {_clean_num(end)}",
                "状态": STATUS_REGISTERED,
                "pending": True,
                "abnormal": False,
                "登记时间": now,
                "入库时间": None,
                "移交时间": None,
                "签收时间": None,
                "领取人": None,
                "标签历史": [
                    {"标签": item["标签"], "时间": now, "操作": "登记分层", "操作人": None}
                ],
                "切点历史": [
                    {
                        "起始深度": _clean_num(start),
                        "结束深度": _clean_num(end),
                        "时间": now,
                        "操作": "登记分层",
                        "操作人": None,
                    }
                ],
            }
            next_id += 1
            store.atomic_append(SECTION_MODULE, section)
            created.append(section)
            self._mirror_registry(section, core)

        # 母样进入已分割状态（保留既有幂等保护：重复分割由原服务规则处理）
        if core.get("status") != "已分割":
            core["status"] = "已分割"

        return [dict(s) for s in created], f"已为岩芯 {core_id} 登记 {len(created)} 个分层样品"

    @staticmethod
    def _same_batch(
        existing: list[dict[str, Any]], parsed: list[dict[str, float | str]]
    ) -> bool:
        if len(existing) != len(parsed):
            return False
        exist_norm = sorted(
            (
                str(s["分层标签"]),
                float(s["起始深度"]),
                float(s["结束深度"]),
            )
            for s in existing
        )
        parsed_norm = sorted(
            (
                str(s["标签"]),
                float(s["起始深度"]),
                float(s["结束深度"]),
            )
            for s in parsed
        )
        return exist_norm == parsed_norm

    # ------------------------------------------------------------------
    # 单段动作：入库 / 移交 / 签收
    # ------------------------------------------------------------------
    def get_section(self, section_id: int) -> dict[str, Any]:
        section = store.find(SECTION_MODULE, section_id)
        if section is None:
            raise SectionError(f"分层样品 {section_id} 不存在或已归档")
        return section

    def run_action(
        self,
        section_id: int,
        action: str,
        *,
        operator: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        """对单个分层样品执行动作，动作按段幂等（重复提交不重复生效）。"""
        if action not in (ACTION_CHECK_IN, ACTION_HANDOVER, ACTION_SIGN):
            raise SectionError(f"动作「{action}」不属于分层样品可执行范围")

        idempotent_key = f"{SECTION_MODULE}:{section_id}:{action}"
        if store.is_idempotent(idempotent_key):
            raise SectionError(f"动作「{action}」已执行，重复提交只生效一次")

        section = self.get_section(section_id)
        status = section["状态"]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if action == ACTION_CHECK_IN:
            if status != STATUS_REGISTERED:
                raise SectionError(
                    f"分层「{section['分层标签']}」当前状态为{status}，"
                    f"只有{STATUS_REGISTERED}状态可以办理入库"
                )
            section["状态"] = STATUS_CHECKED_IN
            section["入库时间"] = now

        elif action == ACTION_HANDOVER:
            if status not in (STATUS_CHECKED_IN,):
                raise SectionError(
                    f"分层「{section['分层标签']}」当前状态为{status}，"
                    f"需先{ACTION_CHECK_IN}才能办理移交"
                )
            section["状态"] = STATUS_HANDOVER
            section["移交时间"] = now
            if operator:
                section["领取人"] = operator

        else:  # ACTION_SIGN
            if status != STATUS_HANDOVER:
                raise SectionError(
                    f"分层「{section['分层标签']}」当前状态为{status}，"
                    f"只有移交中的分段可以签收取样"
                )
            section["状态"] = STATUS_SIGNED
            section["签收时间"] = now
            section["pending"] = False
            if operator:
                section["领取人"] = operator

        if remark:
            section["备注说明"] = str(remark)
        store.mark_idempotent(idempotent_key)
        self._sync_registry(section)
        return dict(section), f"分层样品「{section['分层标签']}」已{action}"

    # ------------------------------------------------------------------
    # 标签更正与切点调整
    # ------------------------------------------------------------------
    def relabel(
        self,
        section_id: int,
        new_label: str,
        *,
        operator: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        """更正分层标签。

        已进入移交流程（移交中/已签收）的段标签冻结：实验员签收时必须能按
        原标签和原深度确定领取的是哪段；已签收段的标签历史永久保留。
        """
        label = str(new_label or "").strip()
        if not label:
            raise SectionError("新的分层标签不能为空")

        section = self.get_section(section_id)
        if section["状态"] in (STATUS_HANDOVER, STATUS_SIGNED):
            raise SectionError(
                f"分层「{section['分层标签']}」当前为{section['状态']}状态，标签随实物移交冻结，"
                f"不能更正；原标签历史已保留"
            )
        if label == section["分层标签"]:
            return dict(section), "新标签与当前标签一致，无需更正"

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        old_label = section["分层标签"]
        section["分层标签"] = label
        section.setdefault("标签历史", []).append(
            {"标签": label, "时间": now, "操作": f"标签更正（原标签：{old_label}）", "操作人": operator}
        )
        self._sync_registry(section)
        return dict(section), f"分层标签已由「{old_label}」更正为「{label}」"

    def adjust_interval(
        self,
        section_id: int,
        start: Any,
        end: Any,
        *,
        operator: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        """调整未移交分段的切点。移交中/已签收的段实物已出库，切点冻结。"""
        section = self.get_section(section_id)
        if section["状态"] in (STATUS_HANDOVER, STATUS_SIGNED):
            raise SectionError(
                f"分层「{section['分层标签']}」当前为{section['状态']}状态，"
                f"实物已进入交接流程，切点冻结不能调整"
            )

        new_start = _num(start, "起始深度")
        new_end = _num(end, "结束深度")
        if new_start < 0:
            raise SectionError("起始深度不能为负数")
        if new_end <= new_start:
            raise SectionError(
                f"结束深度必须大于起始深度，实际区间 "
                f"[{_clean_num(new_start)}, {_clean_num(new_end)})"
            )

        core = self.get_core(int(section["岩芯ID"]))
        length = self.core_length(core)
        if new_end > length:
            raise SectionError(
                f"调整后区间 [{_clean_num(new_start)}, {_clean_num(new_end)}) "
                f"超出岩芯长度 {_clean_num(length)}"
            )

        for other in self.list_sections(int(section["岩芯ID"])):
            if int(other["id"]) == int(section_id):
                continue
            o_start, o_end = _interval(other)
            if _overlaps(new_start, new_end, o_start, o_end):
                raise SectionError(
                    f"调整后区间 [{_clean_num(new_start)}, {_clean_num(new_end)}) "
                    f"与分段「{other['分层标签']}」[{_clean_num(o_start)}, {_clean_num(o_end)}) 重叠"
                )

        old_interval = section["原深度区间"]
        section["起始深度"] = _clean_num(new_start)
        section["结束深度"] = _clean_num(new_end)
        section["分段长度"] = _clean_num(new_end - new_start)
        section["原深度区间"] = f"{_clean_num(new_start)} 至 {_clean_num(new_end)}"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        section.setdefault("切点历史", []).append(
            {
                "起始深度": _clean_num(new_start),
                "结束深度": _clean_num(new_end),
                "时间": now,
                "操作": f"切点调整（原区间：{old_interval}）",
                "操作人": operator,
            }
        )
        self._sync_registry(section)
        return dict(section), f"分层「{section['分层标签']}」切点已调整为 {section['原深度区间']}"

    # ------------------------------------------------------------------
    # 查询：可办理区间 / 库存 / 溯源
    # ------------------------------------------------------------------
    def available_intervals(self, core_id: int) -> dict[str, Any]:
        """返回该岩芯仍可办理（登记/调整）的连续区间与未移交分段。"""
        core = self.get_core(core_id)
        length = self.core_length(core)
        sections = self.list_sections(core_id)

        occupied = sorted(
            (_interval(s) for s in sections), key=lambda item: item[0]
        )
        free: list[dict[str, Any]] = []
        cursor = 0.0
        for start, end in occupied:
            if start > cursor + 1e-9:
                free.append({
                    "起始深度": _clean_num(cursor),
                    "结束深度": _clean_num(start),
                    "分段长度": _clean_num(start - cursor),
                })
            cursor = max(cursor, end)
        if cursor < length - 1e-9:
            free.append({
                "起始深度": _clean_num(cursor),
                "结束深度": _clean_num(length),
                "分段长度": _clean_num(length - cursor),
            })

        adjustable = [
            dict(s) for s in sections if s["状态"] in (STATUS_REGISTERED, STATUS_CHECKED_IN)
        ]
        in_handover = [dict(s) for s in sections if s["状态"] == STATUS_HANDOVER]
        signed = [dict(s) for s in sections if s["状态"] == STATUS_SIGNED]
        return {
            "岩芯ID": int(core_id),
            "岩芯长度": _clean_num(length),
            "可登记空白区间": free,
            "可调整分段": adjustable,
            "移交中分段": in_handover,
            "已签收分段": signed,
        }

    def core_inventory(self, core_id: int) -> dict[str, Any]:
        """汇总一支岩芯的已交接与剩余库存，库存加总不得超过原始岩芯长度。"""
        core = self.get_core(core_id)
        length = self.core_length(core)
        sections = self.list_sections(core_id)

        handed = [
            dict(s) for s in sections
            if s["状态"] in (STATUS_HANDOVER, STATUS_SIGNED)
        ]
        remaining = [
            dict(s) for s in sections
            if s["状态"] in (STATUS_REGISTERED, STATUS_CHECKED_IN)
        ]
        handed_len = sum(float(s["分段长度"]) for s in handed)
        remaining_len = sum(float(s["分段长度"]) for s in remaining)
        occupied_len = handed_len + remaining_len

        # 剩余库存还包括尚未登记的空白长度
        free_len = max(length - occupied_len, 0.0)
        return {
            "岩芯ID": int(core_id),
            "样品编号": core.get("样品编号", ""),
            "采样站位": core.get("采样站位", ""),
            "岩芯长度": _clean_num(length),
            "已交接分段": handed,
            "已交接总长度": _clean_num(handed_len),
            "剩余库存分段": remaining,
            "剩余库存总长度": _clean_num(remaining_len),
            "未登记空白长度": _clean_num(free_len),
            "库存加总长度": _clean_num(occupied_len),
            "未超原始长度": occupied_len <= length + 1e-9,
        }

    def trace(self, section_id: int) -> dict[str, Any]:
        """单段溯源：即使已移交/签收，仍能查到取自哪支岩芯与原深度。"""
        section = self.get_section(section_id)
        core = self.get_core(int(section["岩芯ID"]))
        return {
            "分层样品ID": int(section["id"]),
            "分层标签": section["分层标签"],
            "当前状态": section["状态"],
            "母样岩芯ID": int(section["岩芯ID"]),
            "母样样品编号": section.get("样品编号", ""),
            "采样站位": section.get("采样站位", ""),
            "原深度区间": section["原深度区间"],
            "起始深度": section["起始深度"],
            "结束深度": section["结束深度"],
            "分段长度": section["分段长度"],
            "入库时间": section.get("入库时间"),
            "移交时间": section.get("移交时间"),
            "签收时间": section.get("签收时间"),
            "领取人": section.get("领取人"),
            "标签历史": section.get("标签历史", []),
            "切点历史": section.get("切点历史", []),
            "母样状态": core.get("status"),
        }

    # ------------------------------------------------------------------
    # 样品登记模块联动：让分层样品可通过通用样品登记列表入库/移交/溯源
    # ------------------------------------------------------------------
    def _mirror_registry(
        self, section: dict[str, Any], core: dict[str, Any] | None = None
    ) -> None:
        core = core or self.get_core(int(section["岩芯ID"]))
        section_no = self._registry_no(section)
        existing = store.find_one_by("sample_registry", "样品编号", section_no)
        payload = self._registry_payload(section, core, section_no)
        if existing is not None:
            existing.update(payload)
        else:
            payload["id"] = (
                max((int(r.get("id", 0)) for r in store.rows("sample_registry")), default=0) + 1
            )
            store.atomic_append("sample_registry", payload)

    def _sync_registry(self, section: dict[str, Any]) -> None:
        core = self.get_core(int(section["岩芯ID"]))
        self._mirror_registry(section, core)

    @staticmethod
    def _registry_no(section: dict[str, Any]) -> str:
        return f"{section.get('样品编号', '')}-S{int(section['id']):03d}"

    def _registry_payload(
        self, section: dict[str, Any], core: dict[str, Any], section_no: str
    ) -> dict[str, Any]:
        status_map = {
            STATUS_REGISTERED: "已登记",
            STATUS_CHECKED_IN: "已入库",
            STATUS_HANDOVER: "已移交",
            STATUS_SIGNED: "已移交",
        }
        return {
            "样品编号": section_no,
            "样品类型": "沉积物分层样品",
            "采集站位": section.get("采样站位", core.get("采样站位", "")),
            "保存方式": f"分层保存（岩芯#{section['岩芯ID']}，{section['原深度区间']}）",
            "存放位置": (
                f"沉积物库-{section.get('采样站位', '')}-{section['分层标签']}"
                if section["状态"] in (STATUS_REGISTERED, STATUS_CHECKED_IN)
                else f"已移交-{section.get('领取人') or '待签收'}"
            ),
            "登记人": "分段登记",
            "登记日期": (section.get("登记时间") or "")[:10],
            "备注说明": (
                f"母样岩芯ID={section['岩芯ID']}；母样编号={section.get('样品编号', '')}；"
                f"原深度={section['原深度区间']}；当前标签={section['分层标签']}"
            ),
            "status": status_map.get(section["状态"], "已登记"),
            "pending": section["状态"] != STATUS_SIGNED,
            "abnormal": False,
            "synced_from": "sediment_sample",
            "分层样品ID": int(section["id"]),
            "岩芯ID": int(section["岩芯ID"]),
            "原深度区间": section["原深度区间"],
            "分层标签": section["分层标签"],
        }
