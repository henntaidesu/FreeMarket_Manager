# -*- coding: utf-8 -*-
"""出品「可上架」预扣减台账。

语义：用户点「出品」入队的那一刻，就把 ``inventory.pending_listing_qty`` +1 —— 可上架立刻减少，
既让用户马上看到正确余量，也让「可上架不足即拒绝入队」成为防重复出品的真正闸门。

占用一直持有到**在售同步把新挂牌绑回该库存**（``on_sale_quantity`` +1）才核销，而不是出品任务
一跑完就释放。否则「出品完成 → 在售同步尚未跑 → 可上架又涨回来」，用户会重复出品。

释放的五个时机：
  1. 出品任务失败且**未点到「出品する」** → 立即 ``release``（确未挂牌）；
  2. 出品成功 / 结果不确定（submit_uncertain）→ **继续持有**，等在售同步；
  3. 在售同步绑定 → ``inventory_counters._adjust_on_sale(+n)`` 调 ``consume``；
  4. 结果不确定且任务结束后有一次完整在售同步没见到新挂牌 → ``release_after_list_sync``；
  5. TTL 兜底 → ``sweep_stale``：超时（默认 6h）强制释放并写系统日志告警，
     防暗号丢失导致该商品的可上架被永久锁死。

``use_mercari/auto_relist.py`` 的自动补挂**也走这本台账**：它不再自己跑 ``post_to_market``，
而是提交 ``inventory.listing`` 任务，占用因此同样落在 DB 上、重启不丢。（它原有的进程内
字典 ``_unsynced_relists`` 已删除——那份记账扛不住重启，补挂发出后重启一次就会重复上架。）
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from typing import Dict, Iterable, List, Optional

from ..db_manage.database import DatabaseManager
from ..db_manage.models.system.task_queue import now_ts
from .registry import INVENTORY_LISTING

log = logging.getLogger(__name__)

_DEFAULT_TTL_SEC = 6 * 3600


class InsufficientListableError(RuntimeError):
    """可上架数量不足，拒绝入队（HTTP 入口转 409）。"""

    def __init__(self, inventory_id: int) -> None:
        self.inventory_id = int(inventory_id)
        super().__init__(f"商品 #{inventory_id} 可上架数量不足，无法再提交出品")


def _ttl_sec() -> int:
    raw = (os.environ.get("TASK_LISTING_RESERVATION_TTL_SEC") or "").strip()
    if not raw:
        return _DEFAULT_TTL_SEC
    try:
        v = int(float(raw))
    except ValueError:
        return _DEFAULT_TTL_SEC
    return v if v > 0 else _DEFAULT_TTL_SEC


def _recompute(inv_ids: Iterable[int]) -> None:
    from ..use_mercari.inventory_counters import recompute_listable_quantity

    recompute_listable_quantity(list(inv_ids))


def _incr(inv_id: int, n: int = 1) -> bool:
    """CAS 占用 n 件：仅当该商品当前可上架 ≥ n 时 ``pending_listing_qty`` +n。"""
    changed = DatabaseManager().execute_update(
        """
        UPDATE [inventory]
        SET [pending_listing_qty] = COALESCE([pending_listing_qty], 0) + ?
        WHERE [id] = ? AND COALESCE([listable_quantity], 0) >= ? AND COALESCE([is_delete], 0) = 0
        """,
        (int(n), int(inv_id), int(n)),
    )
    return bool(changed)


def _decr(inv_id: int, n: int = 1) -> None:
    """释放 n 件（钳 0，绝不为负）。"""
    if n <= 0:
        return
    db = DatabaseManager()
    expr = db.dialect.greatest("0", "COALESCE([pending_listing_qty], 0) - ?")
    db.execute_update(
        f"UPDATE [inventory] SET [pending_listing_qty] = {expr} WHERE [id] = ?",
        (int(n), int(inv_id)),
    )


def reserve(inventory_ids: List[int]) -> None:
    """为一次出品占用库存：每个 id 出现几次占几件（一条挂牌含多件时 id 会重复）。
    任一商品不足即整体回滚并抛 ``InsufficientListableError``。

    由 ``store.enqueue(on_reserve=...)`` 在入队锁内调用，与写任务行构成原子段。
    """
    ids = [int(i) for i in (inventory_ids or []) if i is not None]
    if not ids:
        return
    # CAS 判据是落库的 listable_quantity，而库存列表是读取时重算展示的：先刷新这几行，
    # 免得任何一条漏调重算的写入路径导致「页面显示可上架 1，出品却被拒」。
    _recompute(ids)
    # 同一商品的多件合成一次 CAS：listable_quantity 在循环里不重算，逐件 +1 会只比对旧值而超占
    counts = Counter(ids)
    done: List[int] = []
    try:
        for inv_id, n in counts.items():
            if not _incr(inv_id, n):
                raise InsufficientListableError(inv_id)
            done.append(inv_id)
    except Exception:
        for inv_id in done:  # 部分成功 → 全部退回
            _decr(inv_id, counts[inv_id])
        if done:
            _recompute(done)
        raise
    _recompute(ids)
    log.info("[reservations] 出品预扣减 +1：%s", ids)


def release(inventory_ids: List[int]) -> None:
    """无条件释放这些库存各 1 件（出品确认失败时用）。"""
    ids = [int(i) for i in (inventory_ids or []) if i is not None]
    if not ids:
        return
    for inv_id in ids:
        _decr(inv_id, 1)
    _recompute(ids)
    log.info("[reservations] 出品预扣减释放：%s", ids)


def _held_tasks() -> List[Dict]:
    """当前仍持有占用的出品任务：``[{id, reserved_qty, inventory_ids, created_at}]``（旧的在前）。

    正常情况下这里只有个位数行（出品完成到在售同步之间的窗口）。
    """
    rows = DatabaseManager().execute_query(
        """
        SELECT [id], [reserved_qty], [payload], [created_at], [status], [reserved_ids], [finished_at]
        FROM [task_queue]
        WHERE [reserved_qty] > 0 AND [task_type] = ?
        ORDER BY [id] ASC
        """,
        (INVENTORY_LISTING,),
    ) or []
    out: List[Dict] = []
    for tid, qty, payload, created, status, reserved_ids, finished in rows:
        try:
            p = json.loads(payload) if payload else {}
        except (TypeError, ValueError):
            p = {}
        ids = [int(x) for x in (p.get("inventory_ids") or []) if x is not None]
        out.append({
            "id": int(tid),
            "reserved_qty": int(qty or 0),
            "inventory_ids": ids,
            "created_at": int(created or 0),
            "finished_at": int(finished) if finished is not None else None,
            "status": str(status or ""),
            "reserved_ids": _parse_reserved_ids(reserved_ids),
        })
    return out


def _parse_reserved_ids(raw) -> Optional[List[int]]:
    """解析 reserved_ids JSON 列（NULL/损坏返回 None → 调用方回退按数量切片）。"""
    if raw is None or str(raw).strip() == "":
        return None
    try:
        vals = json.loads(raw)
        if isinstance(vals, list):
            return [int(x) for x in vals if x is not None]
    except (TypeError, ValueError):
        pass
    return None


def _remaining_release_ids(task: Dict) -> List[int]:
    """本任务仍应释放的库存 id 列表：优先精确的 reserved_ids，历史行回退按剩余数切片。"""
    exact = task.get("reserved_ids")
    if exact is not None:
        return list(exact)
    ids = task.get("inventory_ids") or []
    remaining = int(task.get("reserved_qty") or 0)
    return ids if remaining >= len(ids) else ids[:max(0, remaining)]


def _set_reserved_qty(task_id: int, qty: int) -> None:
    DatabaseManager().execute_update(
        "UPDATE [task_queue] SET [reserved_qty] = ? WHERE [id] = ?",
        (max(0, int(qty)), int(task_id)),
    )


def consume(inventory_id: int, n: int = 1) -> None:
    """在售 +n 后核销该库存最早的 n 笔占用。

    由 ``inventory_counters._adjust_on_sale`` 在正增量时调用。多核销只会让可上架偏大一点点
    （下一次在售同步即自愈），少核销才会锁死余量，因此方向上宁可多核销。全程吞异常。
    """
    inv_id = int(inventory_id)
    left = max(1, int(n))
    try:
        touched = False
        for task in _held_tasks():
            if left <= 0:
                break
            # pending 任务还没执行，其出品不可能是本次增量的来源——核销它会在任务真正
            # 执行前打开重复出品的闸门（外部手动上架/自动补挂吃掉排队任务的占用）。
            if task["status"] == "pending":
                continue
            # 历史行（reserved_ids 为 NULL）回退用与释放同口径的「按剩余数切片」，
            # 而非完整 payload 列表：升级前已部分核销的行若按完整列表持久化，
            # 之后释放会超量归还（列表长度 > 实际剩余占用）。
            remaining_ids = _remaining_release_ids(task)
            # 一条挂牌含多件时同一 id 在本任务里占了多件，按本次增量能核销几件就核销几件
            take = min(left, remaining_ids.count(inv_id))
            if take <= 0:
                continue
            _decr(inv_id, take)
            # 精确记录剩余占用（移除 take 个该库存 id），释放时不会落错库存
            new_ids = list(remaining_ids)
            for _ in range(take):
                new_ids.remove(inv_id)
            DatabaseManager().execute_update(
                "UPDATE [task_queue] SET [reserved_qty] = ?, [reserved_ids] = ? WHERE [id] = ?",
                (max(0, task["reserved_qty"] - take), json.dumps(new_ids), int(task["id"])),
            )
            left -= take
            touched = True
            log.info(
                "[reservations] 任务 #%s 商品 %s 已被在售同步计入，核销 %s 件占用",
                task["id"], inv_id, take,
            )
        if touched:
            _recompute([inv_id])
    except Exception:
        log.exception("[reservations] 核销占用失败 inventory_id=%s", inv_id)


def settle_task(task: Dict, *, released: bool) -> None:
    """出品任务收尾：``released=True`` 立即释放本任务全部**剩余**占用，否则继续持有等在售同步。

    worker 传入的 task 是认领时的快照，执行期间 consume 可能已核销部分占用——
    这里重读 DB 取最新的 reserved_qty / reserved_ids，避免用过期值多释放。
    """
    try:
        if not released:
            return
        rows = DatabaseManager().execute_query(
            "SELECT [reserved_qty], [reserved_ids], [payload] FROM [task_queue] WHERE [id] = ?",
            (int(task["id"]),),
        )
        if not rows:
            return
        qty, reserved_ids_raw, payload_raw = rows[0]
        try:
            payload = json.loads(payload_raw) if payload_raw else {}
        except (TypeError, ValueError):
            payload = {}
        fresh = {
            "id": int(task["id"]),
            "reserved_qty": int(qty or 0),
            "reserved_ids": _parse_reserved_ids(reserved_ids_raw),
            "inventory_ids": [int(x) for x in (payload.get("inventory_ids") or []) if x is not None],
        }
        to_release = _remaining_release_ids(fresh)
        if to_release:
            release(to_release)
        _set_reserved_qty(int(task["id"]), 0)
    except Exception:
        log.exception("[reservations] 任务 #%s 占用收尾失败", task.get("id"))


def sweep_stale() -> int:
    """TTL 兜底：占用超时的强制释放并写系统日志告警。返回释放的件数。

    出品成功但暗号丢失 / 在售同步始终绑不上时，占用不会被 ``consume``——
    没有这道兜底，该商品的可上架会被永久锁死。
    """
    ttl = _ttl_sec()
    deadline = now_ts() - ttl
    freed = 0
    for task in _held_tasks():
        # 仍在排队/执行中的任务不清理：长队列尾部任务的 created_at 很容易超 TTL，
        # 但它还没跑，释放会在任务执行前就打开重复出品的闸门。只兜底终态任务
        # （出品完成/失败后在售同步始终没核销的场景）。
        if task["status"] in ("pending", "running"):
            continue
        # TTL 从任务**结束**算起：从创建算的话，排在长任务后面的出品一跑完就被当成超时，
        # 在在售同步核销之前释放预扣，可上架回升 → 重复出品。
        if (task["finished_at"] or task["created_at"]) >= deadline:
            continue
        ids = task["inventory_ids"]
        # 只释放剩余占用（精确按 reserved_ids；部分已被 consume 核销时不全量释放）
        to_release = _remaining_release_ids(task)
        if to_release:
            release(to_release)
        _set_reserved_qty(task["id"], 0)
        freed += len(to_release)
        log.warning(
            "[reservations] 任务 #%s 占用超过 %ds 未被在售同步核销，已强制释放：%s",
            task["id"], ttl, ids,
        )
        try:
            from ..db_manage.models.system.system_log import SystemLogModel

            SystemLogModel.add(
                category="listing",
                level="warning",
                message=f"出品预扣减超时释放：任务 #{task['id']}（商品 {ids}）",
                detail={
                    "task_id": task["id"],
                    "inventory_ids": ids,
                    "ttl_sec": ttl,
                    "hint": "该出品可能未成功挂牌，或新挂牌的管理番号暗号丢失导致在售同步无法绑定，请人工核对",
                },
            )
        except Exception:
            log.debug("[reservations] 写超时释放日志失败", exc_info=True)
    return freed


# 出品结果拿不准的任务，任务结束到在售同步开始之间留的余量（秒）：抵消两端时钟误差
_UNCERTAIN_CREATED_MARGIN_SEC = 600


def _is_uncertain(task: Dict, result_raw) -> bool:
    """这条出品任务是否「不知道挂没挂上」：成功但结果不确定，或失败/取消后仍持有占用。

    确认已提交的（submitted）不算——那种在售同步找不到是绑定问题，仍交给 TTL 告警。
    """
    if task["status"] in ("failed", "canceled"):
        return True
    if task["status"] != "success":
        return False
    try:
        result = json.loads(result_raw) if result_raw else {}
    except (TypeError, ValueError):
        return False
    return isinstance(result, dict) and bool(result.get("submit_uncertain"))


def release_after_list_sync(
    account_id: int,
    seller_key: str,
    fetch_started_at: int,
    capture_complete: bool,
) -> int:
    """一次**完整**的在售同步（含新增详情绑定）跑完后，释放该账号「结果不确定」出品的占用。

    条件全部满足才释放：
      · 本次在售列表抓取完整（与缺席软删同一道闸门）；
      · 任务在本次抓取开始**之前**就已结束（否则新挂牌可能还没出现在列表里）；
      · 该卖家没有「出品时刻 ≥ 任务开始」却仍未绑回库存的在售行——有的话可能正是这次的挂牌，
        只是详情绑定失败，释放会诱导重复出品，留给 TTL。
    返回释放的件数。全程吞异常：失败只是退回到等 TTL。
    """
    if not capture_complete:
        return 0
    freed = 0
    try:
        db = DatabaseManager()
        for task in _held_tasks():
            if task["status"] in ("pending", "running"):
                continue
            if not task["finished_at"] or task["finished_at"] >= int(fetch_started_at):
                continue
            rows = db.execute_query(
                "SELECT [payload], [result], [started_at] FROM [task_queue] WHERE [id] = ?",
                (task["id"],),
            ) or []
            if not rows:
                continue
            payload_raw, result_raw, started_at = rows[0]
            try:
                payload = json.loads(payload_raw) if payload_raw else {}
            except (TypeError, ValueError):
                payload = {}
            try:
                if int(payload.get("account_id") or 0) != int(account_id):
                    continue
            except (TypeError, ValueError):
                continue
            if not _is_uncertain(task, result_raw):
                continue
            since = int(started_at or task["created_at"]) - _UNCERTAIN_CREATED_MARGIN_SEC
            unbound = db.execute_query(
                """
                SELECT COUNT(*) FROM [on_sale_items]
                WHERE TRIM([seller_id]) = TRIM(?) AND COALESCE([is_delete], 0) = 0
                  AND COALESCE([counted_on_sale], 0) = 0 AND COALESCE([created], 0) >= ?
                """,
                (str(seller_key), since),
            ) or [(0,)]
            if int(unbound[0][0] or 0) > 0:
                log.info(
                    "[reservations] 任务 #%s 结果不确定，但卖家 %s 有未绑定的新挂牌，继续持有占用",
                    task["id"], seller_key,
                )
                continue
            to_release = _remaining_release_ids(task)
            if to_release:
                release(to_release)
            _set_reserved_qty(task["id"], 0)
            freed += len(to_release)
            log.warning(
                "[reservations] 任务 #%s 结果不确定，完整在售同步未见新挂牌，已释放占用：%s",
                task["id"], to_release,
            )
            try:
                from ..db_manage.models.system.system_log import SystemLogModel

                SystemLogModel.add(
                    category="listing",
                    level="warning",
                    message=f"出品结果不确定，在售同步未见新挂牌，已释放预扣减：任务 #{task['id']}（商品 {to_release}）",
                    detail={
                        "task_id": task["id"],
                        "account_id": int(account_id),
                        "inventory_ids": to_release,
                        "fetch_started_at": int(fetch_started_at),
                    },
                )
            except Exception:
                log.debug("[reservations] 写释放日志失败", exc_info=True)
    except Exception:
        log.exception("[reservations] 在售同步后释放不确定出品占用失败 account=%s", account_id)
    return freed


def held_count(inventory_id: Optional[int] = None) -> int:
    """当前仍被持有的占用件数（不传则统计全部）。供排查用。

    ⚠️ 目前**无调用方**。留着是因为排查「可上架为什么偏低」时它很顺手，但别照抄旧写法：
    原实现按 ``payload.inventory_ids``（整单的完整列表）判断，部分占用已被 ``consume``
    核销后会继续把它算进去，数出来比实际偏大。这里改用 ``_remaining_release_ids``——
    和 ``release`` / ``sweep_stale`` 同一口径，即「这条任务此刻还欠着哪些库存」。
    """
    total = 0
    for task in _held_tasks():
        remaining = _remaining_release_ids(task)
        if inventory_id is None:
            total += len(remaining)
        else:
            total += sum(1 for i in remaining if int(i) == int(inventory_id))
    return total
