# -*- coding: utf-8 -*-
"""地区 × 商品偏好：焦点地区卖得最多的商品 / 商品类型，以及相对全国的偏好度（lift）。

lift = 该商品在焦点地区的件数占比 ÷ 全国件数占比；> 1 表示这个地区比全国平均更偏爱它。
件数取出库明细 ``order_outbound_lines.quantity``；明细可能指向归档库存（``inventory_old``），
名称 / 图片 / 类型用 ``LINE_INVENTORY_JOINS`` + ``inv_col`` 两路取。按归属人筛选时只算该归属人的明细行。
"""
import json
from typing import Any, Dict, List, Optional, Tuple

from ....db_manage.database import DatabaseManager
from ....db_manage.models.orders.order_outbound_line import LINE_INVENTORY_JOINS, OWNER_SQL, inv_col
from ._filters import Filters

_TOP_ITEMS = 15
_TOP_TYPES = 10


def _lines(f: Filters, focus: bool) -> Dict[Tuple[int, int], Dict[str, Any]]:
    base, params = f.base(focus=focus)
    owner_sql = ""
    if f.owner:
        owner_sql = f" AND {OWNER_SQL} = ?"
        params.append(f.owner)
    rows = DatabaseManager().execute_query(
        f"""
        SELECT l.[inventory_id], COALESCE(l.[inventory_archived], 0),
               SUM(COALESCE(l.[quantity], 1)), COALESCE(SUM(l.[ratio_price]), 0),
               COUNT(DISTINCT o.[order_no]),
               MAX({inv_col("name")}), MAX({inv_col("images_json")}), MAX({inv_col("product_type_id")})
        {base.replace(" WHERE ", f" JOIN [order_outbound_lines] l ON l.[order_no] = o.[order_no] {LINE_INVENTORY_JOINS} WHERE ", 1)}
          AND l.[inventory_id] IS NOT NULL{owner_sql}
        GROUP BY l.[inventory_id], COALESCE(l.[inventory_archived], 0)
        """,
        tuple(params),
    )
    out = {}
    for iid, archived, qty, amt, orders, name, images, ptype in rows or []:
        out[(int(iid), int(archived or 0))] = {
            "inventory_id": int(iid), "archived": bool(archived), "qty": int(qty or 0),
            "amount": int(amt or 0), "orders": int(orders or 0), "name": name or "",
            "image": _first_image(images), "product_type_id": ptype,
        }
    return out


def _first_image(images_json: Any) -> str:
    try:
        imgs = json.loads(images_json or "[]")
    except (TypeError, ValueError):
        return ""
    return str(imgs[0]) if isinstance(imgs, list) and imgs else ""


def _type_names() -> Dict[str, str]:
    rows = DatabaseManager().execute_query(
        "SELECT [mapping_id], [product_type] FROM [product_type_category_mappings]"
    )
    return {str(mid): str(name or "") for mid, name in rows or []}


def _lift(share: float, nat_share: Optional[float]) -> Optional[float]:
    return round(share / nat_share, 2) if nat_share else None


def build_products(f: Filters) -> Dict[str, Any]:
    focus = _lines(f, True)
    nation = _lines(f, False) if f.has_focus else focus
    f_total = sum(x["qty"] for x in focus.values()) or 0
    n_total = sum(x["qty"] for x in nation.values()) or 0

    items: List[Dict[str, Any]] = []
    for key, x in sorted(focus.items(), key=lambda kv: (-kv[1]["qty"], -kv[1]["amount"]))[:_TOP_ITEMS]:
        share = x["qty"] / f_total if f_total else 0.0
        nat = nation.get(key)
        nat_share = (nat["qty"] / n_total) if (nat and n_total) else None
        items.append({**{k: v for k, v in x.items() if k != "product_type_id"},
                      "share": round(share, 4), "lift": _lift(share, nat_share) if f.has_focus else None})

    names = _type_names()

    def by_type(src: Dict[Tuple[int, int], Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
        agg: Dict[str, Dict[str, int]] = {}
        for x in src.values():
            tid = str(x["product_type_id"]) if x["product_type_id"] not in (None, "") else ""
            a = agg.setdefault(tid, {"qty": 0, "amount": 0})
            a["qty"] += x["qty"]
            a["amount"] += x["amount"]
        return agg

    f_types, n_types = by_type(focus), by_type(nation)
    types = []
    for tid, a in sorted(f_types.items(), key=lambda kv: -kv[1]["qty"])[:_TOP_TYPES]:
        share = a["qty"] / f_total if f_total else 0.0
        nat = n_types.get(tid)
        nat_share = (nat["qty"] / n_total) if (nat and n_total) else None
        types.append({"product_type_id": tid or None, "name": names.get(tid, ""), "qty": a["qty"],
                      "amount": a["amount"], "share": round(share, 4),
                      "lift": _lift(share, nat_share) if f.has_focus else None})
    return {"items": items, "types": types, "total_qty": f_total}
