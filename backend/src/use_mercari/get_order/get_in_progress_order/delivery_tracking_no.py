# -*- coding: utf-8 -*-
"""卖家侧订单：补抓 宅急便 / ゆうパック 等的快递单号。

``transaction_evidences/get`` 不带らくらくメルカリ便（ヤマト 宅急便 / 宅急便コンパクト）与
ゆうゆうメルカリ便（ゆうパック）的单号。发货后它在两个地方出现：

- 卖家取引页的「配送情報」区：``送り状番号 623109239093``（实测 m18126716017，宅急便 100サイズ）；
- 配送状态接口的 ``denpyo_no``：ヤマト ``delivery/status`` / 日本郵便 ``delivery_japan_post/status``
  （买家页实测会发起，卖家页未实测）。MITM 已按 ``transaction_evidence_id`` 分文件截获。

两路在同一个短窗口里轮询，先拿到哪个用哪个；都没有就算了，不影响订单回填。
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Dict, Optional

from ....ssl_mitm_proxy.capture_config import read_delivery_status_response

# 只有这些状态（已发货之后）才会有单号；其余状态不白等。
_SHIPPED_STATUSES = frozenset({"wait_review", "wait_done", "done"})

_GRACE_SEC = 8.0

# 「送り状番号」行：标题与值在相邻行（innerText 以换行/制表分隔）
_PAGE_TRACKING_RE = re.compile(r"送り状番号[\s:：]*([0-9][0-9\-]{5,})")


def _data_of(body: Dict[str, Any]) -> Dict[str, Any]:
    d = body.get("data") if isinstance(body, dict) else None
    return d if isinstance(d, dict) else {}


def needs_delivery_tracking(body: Dict[str, Any]) -> bool:
    return str(_data_of(body).get("status") or "").strip() in _SHIPPED_STATUSES


def _from_capture(teid: str, since_ms: int) -> Optional[str]:
    if not teid.isdigit():
        return None
    wrapped = read_delivery_status_response(teid)
    if not wrapped or int(wrapped.get("ts") or 0) < since_ms:
        return None
    inner = wrapped.get("body")
    data = inner.get("data") if isinstance(inner, dict) else None
    if not isinstance(data, dict):
        data = inner  # 兼容裸对象响应（同购入详情的 _unwrap）
    if not isinstance(data, dict):
        return None
    return str(data.get("denpyo_no") or "").strip() or None


async def _from_page(mgr: Any, auto_key: str) -> Optional[str]:
    try:
        page = await mgr.active_tab_page(auto_key)
        text = await page.inner_text("body", timeout=1500)
    except Exception:
        return None
    m = _PAGE_TRACKING_RE.search(text or "")
    return m.group(1).replace("-", "") if m else None


async def wait_delivery_tracking_no(
    body: Dict[str, Any], *, mgr: Any, auto_key: str, since_ms: int
) -> Optional[str]:
    """在浏览器仍开着时短暂轮询页面「送り状番号」与配送状态抓包，返回单号；没有则 None。"""
    if not needs_delivery_tracking(body):
        return None
    teid = str(_data_of(body).get("id") or "").strip()
    deadline = time.monotonic() + _GRACE_SEC
    while time.monotonic() < deadline:
        no = await _from_page(mgr, auto_key) or _from_capture(teid, since_ms)
        if no:
            return no
        await asyncio.sleep(0.5)
    return None
