# -*- coding: utf-8 -*-
"""派送数据收集任务处理器：查一批已完成订单的配送履历与派送局（系统概览热点地图）。

每条任务只查一小批，剩下的由 ``delivery_tracking.destinations.delivery_geo_loop`` 续排。
号码过期查不到等是常态（日本郵便 约 100 天），已各自记在 ``delivery_destinations``，不算任务失败。
"""
from __future__ import annotations

from typing import Any, Dict

from .. import store


async def handle_delivery_geo(task: Dict[str, Any]) -> Dict[str, Any]:
    from ...delivery_tracking.destinations import run_batch

    task_id = int(task["id"])
    return await run_batch(lambda step, text: store.set_progress(task_id, step, text))
