# -*- coding: utf-8 -*-
"""购入热点地图：区间内已完成订单按派送都道府县 / 市区町村 / 派送局计数。

派送目的地由 ``delivery_tracking.destinations`` 在后台回填，这里只读。
区间口径与整页一致（``purchase_time``）；``coverage`` 告诉前端还有多少单没解析出来。
"""
from typing import Any, Dict, List

import gzip

from fastapi import HTTPException, Request
from fastapi.responses import Response

from ....db_manage.database import DatabaseManager
from ....delivery_tracking.geo_store import get_geojson

_TOP_OFFICES = 10
_TOP_PER_PREFECTURE = 5


def build_geo(rng: Dict[str, int]) -> Dict[str, Any]:
    db = DatabaseManager()
    params = (rng["start_ts"], rng["end_ts"])
    rows = db.execute_query(
        """
        SELECT d.[prefecture], COALESCE(d.[office], ''),
               COALESCE(d.[municipality_code], ''), COALESCE(d.[municipality], ''), COUNT(*)
        FROM [orders] o
        JOIN [delivery_destinations] d ON d.[tracking_no] = o.[tracking_no]
        WHERE o.[status] = 'done'
          AND o.[purchase_time] BETWEEN ? AND ?
          AND d.[prefecture] IS NOT NULL
        GROUP BY d.[prefecture], COALESCE(d.[office], ''),
                 COALESCE(d.[municipality_code], ''), COALESCE(d.[municipality], '')
        """,
        params,
    )
    prefectures: Dict[str, Dict[str, Any]] = {}
    munis: Dict[str, Dict[str, Any]] = {}
    office_count: Dict[tuple, int] = {}
    for pref, office, mcode, mname, cnt in rows or []:
        n = int(cnt or 0)
        p = prefectures.setdefault(pref, {"prefecture": pref, "count": 0, "offices": {}})
        p["count"] += n
        p["offices"][office] = p["offices"].get(office, 0) + n
        office_count[(office, pref)] = office_count.get((office, pref), 0) + n
        if mcode:
            m = munis.setdefault(mcode, {"code": mcode, "name": mname, "prefecture": pref,
                                         "count": 0, "offices": {}})
            m["count"] += n
            m["offices"][office] = m["offices"].get(office, 0) + n
    for bucket in (*prefectures.values(), *munis.values()):
        bucket["offices"] = [
            {"office": o, "count": c}
            for o, c in sorted(bucket["offices"].items(), key=lambda kv: -kv[1])[:_TOP_PER_PREFECTURE]
        ]
    offices: List[Dict[str, Any]] = sorted(
        ({"office": o, "prefecture": pf, "count": c} for (o, pf), c in office_count.items()),
        key=lambda o: -o["count"],
    )

    points = db.execute_query(
        """
        SELECT d.[office_code], MAX(f.[name]), MAX(f.[address]), MAX(f.[lat]), MAX(f.[lng]),
               MAX(d.[prefecture]), MAX(d.[municipality]), COUNT(*)
        FROM [orders] o
        JOIN [delivery_destinations] d ON d.[tracking_no] = o.[tracking_no]
        JOIN [delivery_offices] f ON f.[office_code] = d.[office_code]
        WHERE o.[status] = 'done'
          AND o.[purchase_time] BETWEEN ? AND ?
          AND f.[lat] IS NOT NULL AND f.[lng] IS NOT NULL
        GROUP BY d.[office_code]
        """,
        params,
    )
    office_points = [
        {
            "office_code": code, "name": name or "", "address": addr or "",
            "lat": float(lat), "lng": float(lng),
            "prefecture": pref, "municipality": muni or "", "count": int(cnt or 0),
        }
        for code, name, addr, lat, lng, pref, muni, cnt in points or []
    ]
    office_points.sort(key=lambda p: -p["count"])

    cov = db.execute_query(
        """
        SELECT COUNT(*),
               SUM(CASE WHEN d.[prefecture] IS NOT NULL THEN 1 ELSE 0 END),
               SUM(CASE WHEN d.[id] IS NULL
                         OR (d.[municipality_code] IS NULL AND COALESCE(d.[failures], 0) < 3)
                        THEN 1 ELSE 0 END)
        FROM [orders] o
        LEFT JOIN [delivery_destinations] d ON d.[tracking_no] = o.[tracking_no]
        WHERE o.[status] = 'done'
          AND COALESCE(o.[tracking_no], '') <> ''
          AND o.[purchase_time] BETWEEN ? AND ?
        """,
        params,
    )[0]
    return {
        "prefectures": sorted(prefectures.values(), key=lambda p: -p["count"]),
        "municipalities": sorted(munis.values(), key=lambda m: -m["count"]),
        "top_offices": offices[:_TOP_OFFICES],
        "office_points": office_points,
        "coverage": {
            "with_tracking": int(cov[0] or 0),
            "resolved": int(cov[1] or 0),
            "pending": int(cov[2] or 0),
        },
    }


def geo_boundary(map_key: str, request: Request):
    """地图边界 GeoJSON（``jp`` / ``muni-all`` / ``muni-<两位县代码>``），原文透传，不经 JSON 反序列化。

    后端没挂全局 GZip 中间件，``muni-all`` 约 2.2MB，这里按 ``Accept-Encoding`` 单独压缩（约 1/4）。
    """
    text = get_geojson(map_key)
    if text is None:
        raise HTTPException(status_code=404, detail=f"没有这张地图: {map_key}")
    headers = {"Cache-Control": "private, max-age=3600", "Vary": "Accept-Encoding"}
    body = text.encode("utf-8")
    if "gzip" in (request.headers.get("accept-encoding") or "").lower():
        body = gzip.compress(body, compresslevel=6)
        headers["Content-Encoding"] = "gzip"
    return Response(content=body, media_type="application/json", headers=headers)
