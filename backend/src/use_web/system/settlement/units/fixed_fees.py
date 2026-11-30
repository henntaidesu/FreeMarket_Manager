# -*- coding: utf-8 -*-
"""结算固定费：每次结算都扣除的费用，登记一次长期生效。

与待结算物品同构（名称/数量/单价/币种），区别只在生命周期：保存结算时不绑定、
不消耗，下一次结算照样全部带入。分摊口径沿用原「耗材」：按各归属人净收益分摊。
"""

from typing import Any, Dict

from fastapi import Depends, HTTPException

from .....auth import require_auth
from .....db_manage.models.system.settlement_fixed_fee import SettlementFixedFeeModel
from .pending_items import PendingItemBody, normalize_item_body


def _to_item(rec: SettlementFixedFeeModel) -> Dict[str, Any]:
    d = rec.to_dict()
    return {
        "id": d.get("id"),
        "name": d.get("name") or "",
        "quantity": int(d.get("quantity") or 0),
        "unit_price": float(d.get("unit_price") or 0),
        "currency": d.get("currency") or "JPY",
        "operator": d.get("operator"),
        "created_at": d.get("created_at"),
    }


def list_fixed_fees(_auth: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    recs = SettlementFixedFeeModel.find_all(order_by="[id]")
    return {"items": [_to_item(r) for r in recs]}


def create_fixed_fee(
    body: PendingItemBody,
    auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    name, quantity, unit_price, currency = normalize_item_body(body)
    rec = SettlementFixedFeeModel(
        name=name,
        quantity=quantity,
        unit_price=unit_price,
        currency=currency,
        operator=auth.get("username"),
    )
    if not rec.save():
        raise HTTPException(status_code=500, detail="保存结算固定费失败")
    return {"ok": True, "id": rec.id}


def delete_fixed_fee(
    fid: int,
    _auth: Dict[str, Any] = Depends(require_auth),
) -> Dict[str, Any]:
    """删除一项固定费。已保存的结算里存的是快照，不受影响。"""
    rec = SettlementFixedFeeModel.find_by_id(id=int(fid))
    if rec is None:
        raise HTTPException(status_code=404, detail="结算固定费不存在")
    if not rec.delete():
        raise HTTPException(status_code=500, detail="删除结算固定费失败")
    return {"ok": True}
