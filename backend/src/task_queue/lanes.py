# -*- coding: utf-8 -*-
"""执行通道的判定：入队时定通道（落 ``task_queue.lane``），worker 按通道领任务。

通道划分与理由见 ``registry.py`` 的「执行通道」一节。浏览器类任务按**它操作的平台**分到
煤炉 / 雅虎通道，平台依次从这些地方推：

  1. 类型本身只属一个平台（``TaskSpec.platform``，如一键好评）
  2. 关联账号（``account_id``，``submit`` 已从 ``account_key`` 解析好）→ ``shop_accounts.platform``
  3. ``todo_id`` → ``todo_items.platform``
  4. ``order_no`` → ``orders.platform``
  5. 购入详情的 ``item_id`` → ``purchase_items.platform``
  6. payload 显式的 ``platform``（一键修改发货时效的范围）

都推不出 = 「全部账号」任务，落煤炉通道（理由同 registry）。平台列为空的历史数据按煤炉处理，
与各页面筛选同一口径。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from ..db_manage.database import DatabaseManager
from . import registry

log = logging.getLogger(__name__)


def _norm_platform(value: Any) -> Optional[str]:
    v = str(value or "").strip().lower()
    if not v:
        return None
    return "yahoo" if v == "yahoo" else "mercari"


def _platform_by(table: str, column: str, value: Any) -> Optional[str]:
    """``SELECT platform FROM table WHERE column = value``；行不存在返回 None，平台为空按煤炉。"""
    if value in (None, ""):
        return None
    try:
        rows = DatabaseManager().execute_query(
            f"SELECT [platform] FROM [{table}] WHERE [{column}] = ? LIMIT 1", (value,)
        )
    except Exception:
        log.debug("[task_queue] 查 %s.%s=%s 的平台失败", table, column, value, exc_info=True)
        return None
    if not rows:
        return None
    return _norm_platform(rows[0][0]) or "mercari"


def _payload_platform(task_type: str, payload: Dict[str, Any], account_id: Optional[int]) -> Optional[str]:
    spec = registry.get_spec(task_type)
    if spec is not None and spec.platform:
        return spec.platform
    if account_id is not None:
        p = _platform_by("shop_accounts", "id", int(account_id))
        if p:
            return p
    if payload.get("todo_id") not in (None, ""):
        try:
            p = _platform_by("todo_items", "id", int(payload["todo_id"]))
        except (TypeError, ValueError):
            p = None
        if p:
            return p
    p = _platform_by("orders", "order_no", str(payload.get("order_no") or "").strip())
    if p:
        return p
    if task_type == registry.PURCHASES_REFRESH_ONE:
        p = _platform_by("purchase_items", "item_id", str(payload.get("item_id") or "").strip())
        if p:
            return p
    return _norm_platform(payload.get("platform"))


def resolve_lane(task_type: str, payload: Dict[str, Any], account_id: Optional[int]) -> str:
    """入队时调用：该任务落哪条通道。"""
    spec = registry.get_spec(task_type)
    if spec is not None and spec.lane:
        return spec.lane
    platform = _payload_platform(task_type, payload or {}, account_id) or "mercari"
    return registry.PLATFORM_LANES[platform]


def legacy_lane(task_type: str) -> str:
    """``lane`` 列为空的旧任务行（通道上线前入队的）：固定通道照旧，其余按煤炉。"""
    spec = registry.get_spec(task_type)
    return spec.lane if spec is not None and spec.lane else registry.LANE_MERCARI


def _fixed_lane_types() -> Dict[str, list]:
    out: Dict[str, list] = {}
    for tt in registry.known_types():
        spec = registry.get_spec(tt)
        if spec is not None and spec.lane:
            out.setdefault(spec.lane, []).append(tt)
    return out


def lane_clause(lane: str) -> Tuple[str, tuple]:
    """「属于该通道」的 SQL 条件，含 ``lane`` 为空的旧行（口径同 ``legacy_lane``）。"""
    fixed = _fixed_lane_types()
    if lane == registry.LANE_MERCARI:
        others = [t for ts in fixed.values() for t in ts]
        legacy = f"[task_type] NOT IN ({','.join('?' * len(others))})" if others else "1 = 1"
        legacy_params: tuple = tuple(others)
    elif fixed.get(lane):
        legacy = f"[task_type] IN ({','.join('?' * len(fixed[lane]))})"
        legacy_params = tuple(fixed[lane])
    else:
        legacy, legacy_params = "1 = 0", ()
    return f"([lane] = ? OR ([lane] IS NULL AND {legacy}))", (lane, *legacy_params)
