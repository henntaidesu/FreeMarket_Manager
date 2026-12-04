# -*- coding: utf-8 -*-
"""煤炉类别页：把映射表里的「一级」解析成 ``#main > a`` 的位置（1 起）。

一级是数字就按位置点（原口径）；是分类名文本就在当前层的条目里按首行文案找，
找到后换算成位置，后续仍走 ``CATEGORY_ITEM_XPATH_TPL`` 那一条点击路径。
"""
from __future__ import annotations

import asyncio
from typing import Any, List, Union

from .....db_manage.models.system.product_type_category_mapping import normalize_level_name

#: 与 ``CATEGORY_ITEM_XPATH_TPL``（``//*[@id="main"]/a[pos]``）同一组元素
_CATEGORY_LABELS_JS = """() => [...document.querySelectorAll('#main > a')]
  .map((a) => ((a.innerText || a.textContent || '').trim().split('\\n')[0] || '').trim())"""


async def category_labels(page: Any) -> List[str]:
    try:
        return list(await page.evaluate(_CATEGORY_LABELS_JS) or [])
    except Exception:
        return []


async def resolve_category_pos(page: Any, level: Union[int, str], *, timeout_ms: int) -> int:
    """数字原样返回；文本在当前层按名称找，等到超时仍找不到就报出当前层的可选项。

    点上一级后列表要刷新一下，所以轮询：旧列表里不会恰好有下一级的名称。
    """
    if isinstance(level, int):
        return level
    target = normalize_level_name(level)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(1, timeout_ms) / 1000
    labels: List[str] = []
    while True:
        labels = await category_labels(page)
        normed = [normalize_level_name(x) for x in labels]
        if target in normed:
            return normed.index(target) + 1
        if loop.time() >= deadline:
            raise ValueError(
                f"煤炉类别「{level}」在当前层未找到；当前可选：{'、'.join(labels[:30]) or '（无）'}"
            )
        await asyncio.sleep(0.3)
