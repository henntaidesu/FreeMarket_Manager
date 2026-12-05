# -*- coding: utf-8 -*-
"""地图边界数据（``geo_boundaries``）：种子导入与读取。

种子在本包的 ``geo_seed/``（``japan.json`` + ``muni/<NN>.json``，由 ``tools/build_delivery_geo.py`` 生成，
根目录 ``mercari.spec`` 会把 ``src/**/*.json`` 打进 exe）。导入按内容 sha1（``version``）比对，
相同就跳过，所以每次启动都可以跑；种子更新后下次启动自动覆盖。读取时库里没有就当场从种子补一行，
不必等启动导入跑完。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from typing import Dict, List, Optional, Tuple

from ..db_manage.database import DatabaseManager
from .prefectures import PREFECTURES

log = logging.getLogger(__name__)

SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geo_seed")
SOURCE = (
    "国土数値情報（行政区域 N03, 2021-01-01）/ smartnews-smri/japan-topography; "
    "dataofjapan/land (都道府県)"
)
_KEY_RE = re.compile(r"^(jp|muni-all|muni-(0[1-9]|[1-3]\d|4[0-7]))$")


def _seed_path(map_key: str) -> Optional[str]:
    if map_key == "jp":
        return os.path.join(SEED_DIR, "japan.json")
    if map_key == "muni-all":
        return os.path.join(SEED_DIR, "muni_all.json")
    return os.path.join(SEED_DIR, "muni", f"{map_key[5:]}.json")


def _name_of(map_key: str) -> str:
    if map_key in ("jp", "muni-all"):
        return "全国" if map_key == "jp" else "全国市区町村"
    return PREFECTURES[int(map_key[5:]) - 1]


def all_keys() -> List[str]:
    return ["jp", "muni-all", *(f"muni-{i:02d}" for i in range(1, 48))]


def _read_seed(map_key: str) -> Optional[Tuple[str, str]]:
    path = _seed_path(map_key)
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    return text, hashlib.sha1(text.encode("utf-8")).hexdigest()


def _upsert(map_key: str, text: str, version: str, exists: bool) -> None:
    db = DatabaseManager()
    now = int(time.time())
    if exists:
        db.execute_update(
            "UPDATE [geo_boundaries] SET [name] = ?, [geojson] = ?, [version] = ?, [source] = ?, "
            "[updated_at] = ? WHERE [map_key] = ?",
            (_name_of(map_key), text, version, SOURCE, now, map_key),
        )
    else:
        db.execute_insert(
            "INSERT INTO [geo_boundaries] ([map_key], [name], [geojson], [version], [source], [updated_at]) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (map_key, _name_of(map_key), text, version, SOURCE, now),
        )


def seed_all() -> Dict[str, int]:
    """把种子导入 / 更新进库（内容没变的跳过）。"""
    db = DatabaseManager()
    current = {
        str(k): str(v or "")
        for k, v in db.execute_query("SELECT [map_key], [version] FROM [geo_boundaries]") or []
    }
    stats = {"inserted": 0, "updated": 0, "unchanged": 0, "missing": 0}
    for key in all_keys():
        seed = _read_seed(key)
        if seed is None:
            stats["missing"] += 1
            continue
        text, version = seed
        if current.get(key) == version:
            stats["unchanged"] += 1
            continue
        _upsert(key, text, version, key in current)
        stats["updated" if key in current else "inserted"] += 1
    if stats["inserted"] or stats["updated"] or stats["missing"]:
        log.info("[geo] 地图边界导入: %s", stats)
    return stats


def get_geojson(map_key: str) -> Optional[str]:
    """返回 GeoJSON 文本；非法 key 或种子也没有时返回 None。"""
    if not _KEY_RE.match(map_key or ""):
        return None
    rows = DatabaseManager().execute_query(
        "SELECT [geojson] FROM [geo_boundaries] WHERE [map_key] = ?", (map_key,)
    )
    if rows:
        return str(rows[0][0])
    seed = _read_seed(map_key)
    if seed is None:
        return None
    try:
        _upsert(map_key, seed[0], seed[1], False)
    except Exception:  # noqa: BLE001 与启动导入同时插入撞了唯一键：库里已经有了，照样返回种子
        log.debug("[geo] %s 补写跳过", map_key, exc_info=True)
    return seed[0]
