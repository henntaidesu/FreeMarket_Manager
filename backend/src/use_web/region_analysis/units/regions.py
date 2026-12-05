# -*- coding: utf-8 -*-
"""逐单取出（已完成 × 已解析目的地）后在 Python 里聚合：地区指标 / 配送时效 / 月度趋势 / 增长。

量级是「区间内已完成订单数」（几千），一次查询拉回来比为每个维度各写一条跨方言 GROUP BY 简单，
月份分桶也要按浏览器时区算（服务端时区不一定相同）。
"""
from datetime import datetime, timedelta
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

from ....db_manage.database import DatabaseManager
from ...orders.units.order_goods_ratio import owner_amt_by_order
from ._filters import Filters

_DAY = 86400.0
# 收件 → 送达超过这个天数的视为履历异常（转送 / 保管期满退回等），不计入时效
_MAX_DAYS = 20
_HIST_EDGES = (1, 2, 3, 4, 5)
_SLOW_MIN_ORDERS = 3


def fetch_rows(f: Filters, start_ts: Optional[int] = None, end_ts: Optional[int] = None) -> List[Dict[str, Any]]:
    base, params = f.base(start_ts, end_ts)
    rows = DatabaseManager().execute_query(
        f"""
        SELECT o.[order_no], o.[purchase_time], COALESCE(o.[amount], 0), COALESCE(o.[net_income], 0),
               d.[prefecture], d.[municipality_code], d.[municipality], d.[office_code], d.[office],
               d.[carrier], d.[item_kind], d.[accepted_at], d.[delivered_at],
               o.[request_class_display_name], o.[carrier_display_name]
        {base}
        """,
        tuple(params),
    )
    out = []
    for (ono, pt, amount, net, pref, mcode, mname, ocode, office, carrier, kind,
         acc, dlv, req_cls, carrier_name) in rows or []:
        days = None
        if acc and dlv and int(dlv) > int(acc) > 0:
            d = (int(dlv) - int(acc)) / _DAY
            if d <= _MAX_DAYS:
                days = d
        out.append({
            "order_no": str(ono), "pt": int(pt or 0), "amount": int(amount or 0), "net": int(net or 0),
            "prefecture": pref, "mcode": mcode or "", "mname": mname or "",
            "office_code": ocode or "", "office": office or "",
            "method": _method(carrier, kind, req_cls, carrier_name), "days": days,
        })
    if f.owner:
        # 与订单页按归属人筛选同一口径：金额换成该归属人出库行的分账额，到手金额按同比例缩放
        share = owner_amt_by_order([r["order_no"] for r in out], f.owner)
        for r in out:
            full = r["amount"]
            r["amount"] = int(share.get(r["order_no"], 0))
            r["net"] = int(round(r["net"] * r["amount"] / full)) if full > 0 else 0
    return out


def _method(carrier: Any, kind: Any, req_cls: Any, carrier_name: Any) -> str:
    """配送方式：日本郵便 以履历上的种别为准（订单上多数只写「日本郵便」），其余用订单上的名称。"""
    if kind:
        return str(kind)
    name = str(req_cls or carrier_name or "").strip()
    if "mini" in name:
        return "ゆうパケットポストmini"
    if "ゆうパケットポスト" in name:
        return "ゆうパケットポスト"
    if name:
        return name
    return "ヤマト運輸" if carrier == "yamato" else "日本郵便"


class _Bucket:
    __slots__ = ("orders", "amount", "net", "days")

    def __init__(self) -> None:
        self.orders = 0
        self.amount = 0
        self.net = 0
        self.days: List[float] = []

    def add(self, r: Dict[str, Any]) -> None:
        self.orders += 1
        self.amount += r["amount"]
        self.net += r["net"]
        if r["days"] is not None:
            self.days.append(r["days"])

    def metrics(self) -> Dict[str, Any]:
        return {
            "orders": self.orders,
            "amount": self.amount,
            "net_income": self.net,
            "avg_price": round(self.amount / self.orders) if self.orders else 0,
            "avg_days": round(sum(self.days) / len(self.days), 2) if self.days else None,
            "days_n": len(self.days),
        }


def _top_offices(rows: Iterable[Dict[str, Any]], n: int = 5) -> List[Dict[str, Any]]:
    cnt: Dict[str, int] = {}
    for r in rows:
        cnt[r["office"]] = cnt.get(r["office"], 0) + 1
    return [{"office": o, "count": c} for o, c in sorted(cnt.items(), key=lambda kv: -kv[1])[:n]]


def build_regions(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """地图用：全国各县 / 各市区町村的指标（不受焦点影响）。"""
    prefs: Dict[str, List[Dict[str, Any]]] = {}
    munis: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        prefs.setdefault(r["prefecture"], []).append(r)
        if r["mcode"]:
            munis.setdefault(r["mcode"], []).append(r)

    def pack(group: List[Dict[str, Any]]) -> Dict[str, Any]:
        b = _Bucket()
        for r in group:
            b.add(r)
        return {**b.metrics(), "offices": _top_offices(group)}

    return {
        "prefectures": sorted(
            ({"prefecture": p, **pack(g)} for p, g in prefs.items()), key=lambda x: -x["orders"]),
        "municipalities": sorted(
            ({"code": c, "name": g[0]["mname"], "prefecture": g[0]["prefecture"], **pack(g)}
             for c, g in munis.items()),
            key=lambda x: -x["orders"]),
    }


def build_totals(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    b = _Bucket()
    for r in rows:
        b.add(r)
    return {
        **b.metrics(),
        "median_days": round(median(b.days), 2) if b.days else None,
        "prefecture_count": len({r["prefecture"] for r in rows}),
        "municipality_count": len({r["mcode"] for r in rows if r["mcode"]}),
        "office_count": len({r["office_code"] for r in rows if r["office_code"]}),
    }


def _pct(sorted_vals: List[float], q: float) -> Optional[float]:
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return round(sorted_vals[i], 2)


def _sub_key(f: Filters, r: Dict[str, Any]) -> Optional[tuple]:
    """焦点下一级的分组键：全国 → 县；选了县 → 市区町村；选了市区町村 → 派送局。"""
    if f.municipality_code:
        return (r["office_code"], r["office"]) if r["office_code"] else None
    if f.prefecture:
        return (r["mcode"], r["mname"]) if r["mcode"] else None
    return (r["prefecture"], r["prefecture"])


def build_delivery(f: Filters, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_method: Dict[str, List[float]] = {}
    orders_by_method: Dict[str, int] = {}
    hist = [0] * (len(_HIST_EDGES) + 1)
    sub: Dict[tuple, List[float]] = {}
    for r in rows:
        orders_by_method[r["method"]] = orders_by_method.get(r["method"], 0) + 1
        d = r["days"]
        if d is None:
            continue
        by_method.setdefault(r["method"], []).append(d)
        hist[next((i for i, e in enumerate(_HIST_EDGES) if d <= e), len(_HIST_EDGES))] += 1
        k = _sub_key(f, r)
        if k:
            sub.setdefault(k, []).append(d)
    methods = []
    for m, n in sorted(orders_by_method.items(), key=lambda kv: -kv[1]):
        vals = sorted(by_method.get(m, []))
        methods.append({
            "method": m, "orders": n, "days_n": len(vals),
            "avg_days": round(sum(vals) / len(vals), 2) if vals else None,
            "p50": _pct(vals, 0.5), "p90": _pct(vals, 0.9),
        })
    slow = [
        {"key": k[0], "name": k[1], "orders": len(v), "avg_days": round(sum(v) / len(v), 2)}
        for k, v in sub.items() if len(v) >= _SLOW_MIN_ORDERS
    ]
    slow.sort(key=lambda x: -x["avg_days"])
    return {
        "methods": methods,
        "histogram": [{"edge": e, "count": c} for e, c in zip((*_HIST_EDGES, None), hist)],
        "slowest": slow[:10],
        "fastest": sorted(slow, key=lambda x: x["avg_days"])[:10],
    }


def _month(ts: int, tz_offset_sec: int) -> str:
    return (datetime(1970, 1, 1) + timedelta(seconds=ts + tz_offset_sec)).strftime("%Y-%m")


def build_trend(f: Filters, rows: List[Dict[str, Any]], prev_rows: List[Dict[str, Any]],
                tz_offset_sec: int) -> Dict[str, Any]:
    months: Dict[str, _Bucket] = {}
    sub_month: Dict[tuple, Dict[str, int]] = {}
    sub_total: Dict[tuple, int] = {}
    for r in rows:
        m = _month(r["pt"], tz_offset_sec)
        months.setdefault(m, _Bucket()).add(r)
        k = _sub_key(f, r)
        if k:
            sub_month.setdefault(k, {})[m] = sub_month.setdefault(k, {}).get(m, 0) + 1
            sub_total[k] = sub_total.get(k, 0) + 1
    labels = sorted(months)
    top = sorted(sub_total, key=lambda k: -sub_total[k])[:5]
    prev_total: Dict[tuple, int] = {}
    for r in prev_rows:
        k = _sub_key(f, r)
        if k:
            prev_total[k] = prev_total.get(k, 0) + 1
    growth = []
    for k in set(sub_total) | set(prev_total):
        cur, prev = sub_total.get(k, 0), prev_total.get(k, 0)
        growth.append({"key": k[0], "name": k[1], "current": cur, "previous": prev, "delta": cur - prev})
    growth.sort(key=lambda g: (-g["delta"], -g["current"]))
    return {
        "months": [{"month": m, **months[m].metrics()} for m in labels],
        "series": [{"key": k[0], "name": k[1], "values": [sub_month[k].get(m, 0) for m in labels]} for k in top],
        "growth": [g for g in growth if g["delta"] > 0][:10],
        "decline": sorted((g for g in growth if g["delta"] < 0), key=lambda g: g["delta"])[:10],
        "new_regions": sum(1 for g in growth if g["previous"] == 0 and g["current"] > 0),
        "previous_orders": len(prev_rows),
    }


def build_office_points(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    codes: Dict[str, _Bucket] = {}
    for r in rows:
        if r["office_code"]:
            codes.setdefault(r["office_code"], _Bucket()).add(r)
    if not codes:
        return []
    db = DatabaseManager()
    keys = list(codes)
    info: Dict[str, tuple] = {}
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        for row in db.execute_query(
            f"SELECT [office_code], [name], [address], [lat], [lng], [prefecture], [municipality] "
            f"FROM [delivery_offices] WHERE [lat] IS NOT NULL AND [office_code] IN ({','.join('?' * len(chunk))})",
            tuple(chunk),
        ) or []:
            info[row[0]] = row[1:]
    out = []
    for code, b in codes.items():
        if code not in info:
            continue
        name, addr, lat, lng, pref, muni = info[code]
        out.append({"office_code": code, "name": name or "", "address": addr or "",
                    "lat": float(lat), "lng": float(lng), "prefecture": pref, "municipality": muni or "",
                    "count": b.orders, **b.metrics()})
    out.sort(key=lambda p: -p["orders"])
    return out
