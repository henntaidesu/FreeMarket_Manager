# -*- coding: utf-8 -*-
"""住所 → 经纬度：国土地理院「地名・住所検索」（免登录、免 key 的公开接口）。

``GET https://msearch.gsi.go.jp/address-search/AddressSearch?q=<住所>`` 返回 GeoJSON Feature 列表，
``geometry.coordinates = [经度, 纬度]``。实测（2026-12）：
- 「福岡県福岡市博多区大井１－３－２６」→ 大井一丁目３番２６号 (130.442413, 33.60503)；
- 带「〒221-0863 」前缀查不到——先去掉邮编；
- 门牌写法不认时整串查不到，逐段去掉末尾的番地再查，最多落到丁目 / 町名一级。
只采用 ``title`` 以同一都道府县开头的结果，免得落到别县的同名地名上。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional, Tuple

import requests

from .prefectures import prefecture_of

GSI_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch"
_TIMEOUT = (8, 20)
_ZIP_RE = re.compile(r"^\s*〒?\s*\d{3}-?\d{4}\s*")
_TAIL_RE = re.compile(r"[-‐－ー―0-9０-９]+(番地?|号)?$|[0-9]+番地?$")


def _query(q: str) -> Optional[Tuple[float, float, str]]:
    resp = requests.get(GSI_URL, params={"q": q}, timeout=_TIMEOUT)
    resp.raise_for_status()
    for feat in resp.json() or []:
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        title = (feat.get("properties") or {}).get("title") or ""
        if len(coords) == 2:
            return float(coords[1]), float(coords[0]), title
    return None


def geocode(address: Optional[str]) -> Optional[Tuple[float, float]]:
    """返回 ``(纬度, 经度)``；查不到返回 None。网络异常照常上抛，由调用方记错误。"""
    q = unicodedata.normalize("NFKC", _ZIP_RE.sub("", address or "")).replace(" ", "").strip()
    pref = prefecture_of(q)
    for _ in range(4):
        if not q:
            break
        hit = _query(q)
        if hit and (not pref or hit[2].startswith(pref)):
            return hit[0], hit[1]
        shorter = _TAIL_RE.sub("", q)
        if shorter == q:
            break
        q = shorter
    return None
