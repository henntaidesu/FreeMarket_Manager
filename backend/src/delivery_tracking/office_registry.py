# -*- coding: utf-8 -*-
"""派送局字典（``delivery_offices``）的读写：局代码 → 名称 / 住所 / 都道府县 / 市区町村。

同一个局只请求一次局详情页：已有住所的行直接返回；没有行或上次没取到住所才去请求。
请求失败不抛，记 ``error`` 返回已有的部分（调用方仍可用履历里的県名兜底）。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from ..db_manage.database import DatabaseManager
from . import CARRIER_YAMATO
from .municipalities import municipality_of
from .offices import (
    JAPAN_POST_OFFICE_URL,
    YAMATO_OFFICE_URL,
    japan_post_office_address,
    yamato_office_address,
)
from .geocode import geocode
from .prefectures import prefecture_of

_COLS = ("office_code", "carrier", "name", "address", "prefecture", "municipality_code",
         "municipality", "lat", "lng", "geocoded_at", "geocode_error", "detail_url", "fetched_at", "error")


def office_key(carrier: str, raw_code: str) -> str:
    raw = str(raw_code or "").strip()
    if not raw:
        return ""
    return f"{'yt' if carrier == CARRIER_YAMATO else 'jp'}:{raw}"


def get(office_code: str) -> Optional[Dict[str, Any]]:
    rows = DatabaseManager().execute_query(
        f"SELECT {', '.join(f'[{c}]' for c in _COLS)} FROM [delivery_offices] WHERE [office_code] = ?",
        (office_code,),
    )
    return dict(zip(_COLS, rows[0])) if rows else None


def _write(row: Dict[str, Any], exists: bool) -> None:
    db = DatabaseManager()
    if exists:
        cols = [c for c in _COLS if c != "office_code"]
        db.execute_update(
            f"UPDATE [delivery_offices] SET {', '.join(f'[{c}] = ?' for c in cols)} WHERE [office_code] = ?",
            (*(row.get(c) for c in cols), row["office_code"]),
        )
    else:
        db.execute_insert(
            f"INSERT INTO [delivery_offices] ({', '.join(f'[{c}]' for c in _COLS)}) "
            f"VALUES ({', '.join('?' for _ in _COLS)})",
            tuple(row.get(c) for c in _COLS),
        )


def ensure(carrier: str, office_code: str, name: Optional[str]) -> Optional[Dict[str, Any]]:
    """返回字典行；需要时请求局详情页补住所并解析市区町村。``office_code`` 为空返回 None。"""
    if not office_code:
        return None
    current = get(office_code)
    if current and current.get("address"):
        if name and not current.get("name"):
            current["name"] = name
            _write(current, True)
        return current

    raw = office_code.split(":", 1)[1]
    is_yamato = carrier == CARRIER_YAMATO
    url = (YAMATO_OFFICE_URL.format(code=raw) if is_yamato
           else JAPAN_POST_OFFICE_URL.format(id=raw))
    row: Dict[str, Any] = {
        **(current or {}),
        "office_code": office_code,
        "carrier": carrier,
        "name": name or (current or {}).get("name"),
        "detail_url": url,
        "fetched_at": int(time.time()),
        "error": None,
    }
    try:
        address = yamato_office_address(raw) if is_yamato else japan_post_office_address(raw)
    except Exception as exc:  # noqa: BLE001
        address = None
        row["error"] = f"局详情页请求失败: {exc}"[:500]
    if address:
        muni = municipality_of(address) or {}
        row.update({
            "address": address[:300],
            "prefecture": muni.get("prefecture") or prefecture_of(address),
            "municipality_code": muni.get("code"),
            "municipality": muni.get("name"),
        })
        if not muni:
            row["error"] = f"解析不出市区町村: {address}"[:500]
        _apply_geocode(row)
    elif not row["error"]:
        row["error"] = "局详情页解析不出住所"
    _write(row, current is not None)
    return row


def _apply_geocode(row: Dict[str, Any]) -> None:
    """按住所补经纬度（原地改 row）。网络异常不记 geocoded_at，下次再试；查不到记错误不再试。"""
    try:
        hit = geocode(row.get("address"))
    except Exception as exc:  # noqa: BLE001
        row["geocode_error"] = f"地理编码请求失败: {exc}"[:300]
        return
    row["geocoded_at"] = int(time.time())
    if hit:
        row["lat"], row["lng"] = hit
        row["geocode_error"] = None
    else:
        row["geocode_error"] = "国土地理院查不到该住所"


def pending_geocode(limit: int) -> List[str]:
    """有住所、还没做过地理编码的局代码（历史行补经纬度用）。"""
    rows = DatabaseManager().execute_query(
        "SELECT [office_code] FROM [delivery_offices] "
        "WHERE [address] IS NOT NULL AND [lat] IS NULL AND [geocoded_at] IS NULL "
        "ORDER BY [id] LIMIT ?",
        (int(limit),),
    )
    return [str(r[0]) for r in rows or []]


def geocode_one(office_code: str) -> bool:
    row = get(office_code)
    if not row or not row.get("address"):
        return False
    _apply_geocode(row)
    _write(row, True)
    return row.get("lat") is not None
