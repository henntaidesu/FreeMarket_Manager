# -*- coding: utf-8 -*-
"""日文住所 → 市区町村（政令市到区）。数据见 ``_municipality_data``。

做法是**按县内候选名做最长前缀匹配**，不写通用的「市/区/町/村」正则：
「市川市」「四日市市」「郡山市」这类名字里本身带 市 / 郡，正则切分会切错，
而查表只会命中真实存在的名字。郡下的町村同时认带郡名与不带郡名两种写法。
"""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from ._municipality_data import DATA
from .prefectures import prefecture_of


@lru_cache(maxsize=1)
def _index() -> Dict[str, List[Tuple[str, str, str]]]:
    """``{都道府县: [(匹配前缀, 代码, 显示名), …]}``，同县内按前缀长度降序。"""
    out: Dict[str, List[Tuple[str, str, str]]] = {}
    for code, pref, name, full in json.loads(DATA):
        keys = {name, full}
        if "郡" in full and not name.endswith("区"):
            keys.add(full.split("郡", 1)[1])  # 糟屋郡粕屋町 → 粕屋町
        for k in keys:
            if k:
                out.setdefault(pref, []).append((k, code, name))
    for items in out.values():
        items.sort(key=lambda x: -len(x[0]))
    return out


def municipality_of(address: Optional[str]) -> Optional[Dict[str, str]]:
    """返回 ``{"code", "name", "prefecture"}``；认不出就 None。"""
    s = unicodedata.normalize("NFKC", address or "").replace(" ", "")
    pref = prefecture_of(s)
    if not pref:
        return None
    rest = s[s.find(pref) + len(pref):] if pref in s else s
    for key, code, name in _index().get(pref, []):
        if rest.startswith(key):
            return {"code": code, "name": name, "prefecture": pref}
    return None
