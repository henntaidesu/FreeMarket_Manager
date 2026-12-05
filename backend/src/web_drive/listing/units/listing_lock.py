# -*- coding: utf-8 -*-
"""出品锁（进程内、跨请求/跨用户共享），**按平台各一把**。

同一平台同一时刻只允许一个出品自动化在执行（手动「出品」与自动补挂 auto_relist 共用）：
- HTTP 手动出品入口：``wait=False`` → 已被占用时抛 ``ListingBusyError``（入口转 409）；
- 自动补挂（后台任务）：``wait=True`` → 排队等待获取，不丢任务。
独立无头出品 profile（``mercari_{id}__listing``）同一时刻只能被一个 Edge 进程占用，
本锁同时保证该 profile 不被并发打开——账号只属一个平台，所以按平台分锁不会让同一 profile 并发。
煤炉出品读 MITM 抓包，必须与其它煤炉出品串行；雅虎出品不读抓包，可与煤炉出品并行
（任务队列的煤炉 / 雅虎通道并行执行，见 ``task_queue/registry.py``）。
进程重启即清空（内存态）。
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Optional

#: 平台 → 锁 / 当前占用者。锁在首次用到时创建（模块导入时可能还没有事件循环）
_locks: Dict[str, asyncio.Lock] = {}
_holders: Dict[str, Dict[str, object]] = {}


def _platform_key(platform: Optional[str]) -> str:
    return "yahoo" if str(platform or "").strip().lower() == "yahoo" else "mercari"


def _lock_for(platform: str) -> asyncio.Lock:
    lock = _locks.get(platform)
    if lock is None:
        lock = _locks[platform] = asyncio.Lock()
    return lock


class ListingBusyError(RuntimeError):
    """已有其他出品在进行（``wait=False`` 时抛出，HTTP 入口转 409）。"""

    def __init__(self, label_zh: str) -> None:
        self.label_zh = label_zh
        super().__init__(f"{label_zh}，请稍候再试")


def status(platform: Optional[str] = None) -> Dict[str, object]:
    """出品锁状态：``{locked, label_zh, started_at}``。不指定平台 = 任一平台被占用即 locked。"""
    keys = [_platform_key(platform)] if platform else list(_locks)
    for key in keys:
        lock = _locks.get(key)
        holder = _holders.get(key)
        if lock is not None and lock.locked() and holder is not None:
            return {"locked": True, "label_zh": holder.get("label_zh"), "started_at": holder.get("started_at")}
    return {"locked": False, "label_zh": None, "started_at": None}


@asynccontextmanager
async def hold_listing_lock(
    label_zh: str, *, wait: bool = True, platform: Optional[str] = None
) -> AsyncIterator[None]:
    """持有该平台的出品锁执行出品自动化。

    :param label_zh: 占用者的中文说明（如「正在出品」「自动补挂中」），冲突提示用。
    :param wait: True=排队等待（自动补挂）；False=已占用立刻抛 ``ListingBusyError``（手动入口）。
    :param platform: 账号所属平台（``mercari`` 默认 / ``yahoo``）。
    """
    key = _platform_key(platform)
    lock = _lock_for(key)
    if not wait and lock.locked():
        cur = str((_holders.get(key) or {}).get("label_zh") or "已有其他用户正在出品")
        raise ListingBusyError(cur)
    await lock.acquire()
    _holders[key] = {"label_zh": label_zh, "started_at": time.time()}
    try:
        yield
    finally:
        _holders.pop(key, None)
        lock.release()
