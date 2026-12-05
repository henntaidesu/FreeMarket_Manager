# -*- coding: utf-8 -*-
"""派送局字典（``delivery_offices``）的读写：局代码 → 名称 / 住所 / 都道府县 / 市区町村。

同一个局只请求一次局详情页：已有住所的行直接返回；没有行或上次没取到住所才去请求。
请求失败不抛，记 ``error`` 返回已有的部分（调用方仍可用履历里的県名兜底）。
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from ..db_manage.database import DatabaseManager
from . import CARRIER_YAMATO
from .municipalities import municipality_of
from .offices import (
    JAPAN_POST_OFFICE_URL,
    YAMATO_OFFICE_URL,
    japan_post_office_address,
    yamato_office_address,
)
from .prefectures import prefecture_of

_COLS = ("office_code", "carrier", "name", "address", "prefecture", "municipality_code",
         "municipality", "detail_url", "fetched_at", "error")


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
    elif not row["error"]:
        row["error"] = "局详情页解析不出住所"
    _write(row, current is not None)
    return row
