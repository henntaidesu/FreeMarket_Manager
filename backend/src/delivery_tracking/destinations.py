# -*- coding: utf-8 -*-
"""已完成订单的派送目的地回填（系统概览「购入热点地图」）。

对每个**已完成**（``orders.status = 'done'``）且有运单号的订单，查一次承运公司公开履历，
把**完整履历**整份存进 ``delivery_destinations.trace_json``（日本郵便 约 100 天后就查不到，库里这份是唯一留存，
之后的失败绝不覆盖它），再取送达那条（没有送达词就取最后一条）的派送局，经派送局字典
（``delivery_offices``，见 ``office_registry``）得到住所、都道府县与市区町村（政令市到区）。

- 日本郵便：局 id 取自查询页「お問い合わせ窓口局」的「配達」行；字典没有県名时退回履历行的「県名等」。
- ヤマト：履历里营业所名链接带营业所代码（JC=）。

**执行走任务队列**（``system.delivery_geo``，任务页可见进度、可取消）：后台循环
（``delivery_geo_loop``）只负责「有待查的就排一条」，每条任务查 ``DELIVERY_GEO_MAX_PER_RUN``（默认 50）件、
件间等 ``DELIVERY_GEO_ITEM_DELAY_SEC``。它在任务队列自己的「派送查询」通道里跑，不挡浏览器通道的
出品 / 同步；每批仍做小（约 1~2 分钟），进度与取消粒度才细；积压时（历史数据）每 ``_BACKLOG_RECHECK_SEC`` 续排一批，平时每
``DELIVERY_GEO_INTERVAL_SEC`` 检查一次。
号码过期 / 查不到 / 判不出承运公司属于永久失败，直接记满失败次数退出候选集；
网络异常只 +1，过 ``_RETRY_AFTER_SEC`` 再试。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..db_manage.database import DatabaseManager
from ..db_manage.models.purchases.purchase_delivery import is_delivered_text
from . import CARRIER_JAPAN_POST, CARRIER_YAMATO, detect_carrier, query
from . import office_registry
from .prefectures import prefecture_of

log = logging.getLogger(__name__)

MAX_FAILURES = 3
_RETRY_AFTER_SEC = 6 * 3600


def _env_num(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def find_candidates(limit: int) -> List[Tuple[str, str]]:
    """待查的 ``(tracking_no, 配送方式名)``，最近完成的优先（越新越可能还查得到）。"""
    now = int(time.time())
    rows = DatabaseManager().execute_query(
        """
        SELECT o.[tracking_no],
               MAX(COALESCE(o.[carrier_display_name], '')),
               MAX(COALESCE(o.[request_class_display_name], ''))
        FROM [orders] o
        LEFT JOIN [delivery_destinations] d ON d.[tracking_no] = o.[tracking_no]
        WHERE o.[status] = 'done'
          AND COALESCE(o.[tracking_no], '') <> ''
          AND (d.[id] IS NULL
               OR ((d.[municipality_code] IS NULL OR d.[trace_json] IS NULL)
                   AND COALESCE(d.[failures], 0) < ?
                   AND COALESCE(d.[fetched_at], 0) < ?))
        GROUP BY o.[tracking_no]
        ORDER BY MAX(COALESCE(o.[completed_at], o.[order_updated_at], 0)) DESC
        LIMIT ?
        """,
        (MAX_FAILURES, now - _RETRY_AFTER_SEC, int(limit)),
    )
    return [(str(r[0]), f"{r[1] or ''} {r[2] or ''}".strip()) for r in rows or []]


def _save(tracking_no: str, values: Dict[str, Any], *, failure: Optional[str] = None,
          permanent: bool = False) -> None:
    """写一行；``failure`` 非空时只记失败（永久失败直接记满次数）。"""
    db = DatabaseManager()
    now = int(time.time())
    row = db.execute_query(
        "SELECT [id], COALESCE([failures], 0) FROM [delivery_destinations] WHERE [tracking_no] = ?",
        (tracking_no,),
    )
    prev_failures = int(row[0][1]) if row else 0
    if failure is not None:
        fields = {
            "failures": MAX_FAILURES if permanent else prev_failures + 1,
            "error": failure[:500],
            "fetched_at": now,
            **values,
        }
    else:
        fields = {**values, "failures": 0, "error": None, "fetched_at": now}
    if row:
        sets = ", ".join(f"[{k}] = ?" for k in fields)
        db.execute_update(
            f"UPDATE [delivery_destinations] SET {sets} WHERE [id] = ?",
            (*fields.values(), row[0][0]),
        )
    else:
        cols = ["tracking_no", *fields.keys()]
        db.execute_insert(
            f"INSERT INTO [delivery_destinations] ({', '.join(f'[{c}]' for c in cols)}) "
            f"VALUES ({', '.join('?' for _ in cols)})",
            (tracking_no, *fields.values()),
        )


def _pick_event(events: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """送达那一条（第一条命中送达词的）；没有就取最后一条带局名的。"""
    for ev in events:
        if is_delivered_text(ev.get("status")) and ev.get("location"):
            return ev
    for ev in reversed(events):
        if ev.get("location"):
            return ev
    return None


def _trace_payload(trace: Dict[str, Any]) -> str:
    keep = ("carrier", "carrier_name", "tracking_no", "status", "summary", "message", "item_kind",
            "delivered_at", "delivery_office_id", "url", "fetched_at", "events")
    return json.dumps({k: trace.get(k) for k in keep}, ensure_ascii=False)


def _accepted_at(events: List[Dict[str, Any]]) -> Optional[int]:
    """履历里第一条带时刻的事件（引受 / 荷物受付）。"""
    for ev in events:
        if ev.get("at"):
            return int(ev["at"])
    return None


def backfill_trace_fields(limit: int = 1000) -> int:
    """``accepted_at`` / ``item_kind`` 上线前已入库的行：从存着的 trace_json 补上（纯本地解析，不发请求）。"""
    db = DatabaseManager()
    rows = db.execute_query(
        "SELECT [id], [trace_json] FROM [delivery_destinations] "
        "WHERE [accepted_at] IS NULL AND [trace_json] IS NOT NULL "
        "ORDER BY [id] LIMIT ?",
        (int(limit),),
    )
    for rid, text in rows or []:
        try:
            trace = json.loads(text) or {}
        except (TypeError, ValueError):
            trace = {}
        # 解析不出时刻也写 0，免得每轮都捞到同一行；时效统计只认 > 0
        db.execute_update(
            "UPDATE [delivery_destinations] SET [accepted_at] = ?, [item_kind] = ? WHERE [id] = ?",
            (_accepted_at(trace.get("events") or []) or 0,
             str(trace.get("item_kind") or "")[:50] or None, rid),
        )
    return len(rows or [])


def resolve_one(tracking_no: str, method_name: str) -> Optional[str]:
    """查一个号码并落库，返回都道府县（失败返回 None，不抛）。"""
    carrier = detect_carrier(shipping_method_name=method_name)
    if carrier not in (CARRIER_JAPAN_POST, CARRIER_YAMATO):
        _save(tracking_no, {"carrier": carrier}, failure=f"无法判定承运公司: {method_name or '-'}",
              permanent=True)
        return None
    try:
        trace = query(carrier, tracking_no)
    except Exception as exc:  # noqa: BLE001 网络/解析异常：记一次失败，下轮再试
        log.warning("[delivery_geo] %s %s 查询失败: %s", carrier, tracking_no, exc)
        _save(tracking_no, {"carrier": carrier}, failure=str(exc))
        return None
    events = trace.get("events") or []
    ev = _pick_event(events)
    if ev is None:
        # 号码过期 / 查不到：只记失败，已存的履历与结果原样保留
        _save(tracking_no, {"carrier": carrier},
              failure=trace.get("message") or "无配送履历", permanent=True)
        return None

    raw_code = ev.get("office_code") if carrier == CARRIER_YAMATO else trace.get("delivery_office_id")
    key = office_registry.office_key(carrier, raw_code)
    office = office_registry.ensure(carrier, key, ev.get("location")) or {}
    pref = office.get("prefecture") or prefecture_of(ev.get("area"))
    values = {
        "carrier": carrier,
        "office": str(ev.get("location") or "")[:200] or None,
        "office_code": key or None,
        "prefecture": pref,
        "municipality_code": office.get("municipality_code"),
        "municipality": office.get("municipality"),
        "delivered_at": trace.get("delivered_at"),
        "accepted_at": _accepted_at(events),
        "item_kind": str(trace.get("item_kind") or "")[:50] or None,
        "trace_json": _trace_payload(trace),
        "trace_status": str(trace.get("status") or "")[:100] or None,
    }
    if not pref:
        _save(tracking_no, values, failure=office.get("error") or f"解析不出都道府县: {ev.get('area') or '-'}")
    elif not values["municipality_code"]:
        # 県名已有、市区町村没认出：照样落库（履历与县级数据可用），失败次数 +1 留待重试
        _save(tracking_no, values, failure=office.get("error") or "解析不出市区町村")
    else:
        _save(tracking_no, values)
    return pref


_BACKLOG_RECHECK_SEC = 60


def batch_size() -> int:
    return max(1, int(_env_num("DELIVERY_GEO_MAX_PER_RUN", 50)))


async def run_batch(report: Callable[[str, str], None]) -> Dict[str, int]:
    """任务处理器调用：查一批。件间 ``asyncio.sleep`` 即取消点；单件失败已各自落库，不抛。"""
    delay = _env_num("DELIVERY_GEO_ITEM_DELAY_SEC", 1.5)
    items = await asyncio.to_thread(find_candidates, batch_size())
    stats = {"total": len(items), "checked": 0, "resolved": 0, "unresolved": 0}
    for i, (no, method) in enumerate(items):
        if i:
            await asyncio.sleep(delay)
        report("query", f"查询配送履历 {i + 1}/{len(items)}：{no}")
        pref = await asyncio.to_thread(resolve_one, no, method)
        stats["checked"] += 1
        stats["resolved" if pref else "unresolved"] += 1
    # 历史派送局补经纬度（新局在 office_registry.ensure 里取住所时就顺带做了）
    codes = await asyncio.to_thread(office_registry.pending_geocode, batch_size())
    stats["geocoded"] = 0
    for i, code in enumerate(codes):
        if i or items:
            await asyncio.sleep(0.5)
        report("geocode", f"派送局定位 {i + 1}/{len(codes)}：{code}")
        if await asyncio.to_thread(office_registry.geocode_one, code):
            stats["geocoded"] += 1
    if stats["checked"] or codes:
        log.info("[delivery_geo] 本批查询 %s 件，解析出都道府县 %s 件，派送局定位 %s/%s",
                 stats["checked"], stats["resolved"], stats["geocoded"], len(codes))
    return stats


def maybe_enqueue() -> int:
    """有待查的就排一条 ``system.delivery_geo``（已有一条在队列里则不重复）。返回待查件数（至多一批）。"""
    pending = len(find_candidates(batch_size())) + len(office_registry.pending_geocode(batch_size()))
    if not pending:
        return 0
    from ..task_queue import TaskDuplicateError, submit_task
    from ..task_queue.registry import SYSTEM_DELIVERY_GEO

    try:
        submit_task(task_type=SYSTEM_DELIVERY_GEO, payload={})
    except TaskDuplicateError:
        pass
    return pending


async def delivery_geo_loop() -> None:
    """启动后延迟一会儿开始；积压（满一批）时每分钟检查续排，否则每 ``DELIVERY_GEO_INTERVAL_SEC`` 一次。"""
    await asyncio.sleep(_env_num("DELIVERY_GEO_INITIAL_DELAY_SEC", 120))
    interval = max(60.0, _env_num("DELIVERY_GEO_INTERVAL_SEC", 600))
    while True:
        wait = interval
        try:
            await asyncio.to_thread(backfill_trace_fields)
            if await asyncio.to_thread(maybe_enqueue) >= batch_size():
                wait = _BACKLOG_RECHECK_SEC
        except Exception:  # noqa: BLE001 循环不能死
            log.exception("[delivery_geo] 排队失败")
        await asyncio.sleep(wait)
