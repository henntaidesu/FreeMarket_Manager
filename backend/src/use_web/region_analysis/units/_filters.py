# -*- coding: utf-8 -*-
"""地区分析的筛选口径：已完成订单 × 已解析出派送目的地。

时间按 ``purchase_time``（与系统概览一致）；平台 / 卖出账号 / 归属人复用订单页的
``OrderModel._build_list_filter``，所以三者的含义与订单页逐字相同。
「焦点」= 地图上选中的县 / 市区町村，只收窄商品偏好、配送时效、趋势这几块；地图本身始终是全量。
"""
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from ....db_manage.models.orders.order import OrderModel

_JOIN = "FROM [orders] o JOIN [delivery_destinations] d ON d.[tracking_no] = o.[tracking_no]"


@dataclass
class Filters:
    start_ts: int
    end_ts: int
    platform: Optional[str] = None
    seller_id: Optional[str] = None
    owner_user_id: Optional[int] = None
    prefecture: Optional[str] = None
    municipality_code: Optional[str] = None

    @property
    def owner(self) -> int:
        try:
            return max(0, int(self.owner_user_id or 0))
        except (TypeError, ValueError):
            return 0

    def base(self, start_ts: Optional[int] = None, end_ts: Optional[int] = None,
             *, focus: bool = False) -> Tuple[str, List[Any]]:
        """``FROM orders o JOIN delivery_destinations d WHERE …``，只含已解析出都道府县的已完成订单。"""
        sql, params = OrderModel._build_list_filter(
            status="done",
            start_ts=self.start_ts if start_ts is None else start_ts,
            end_ts=self.end_ts if end_ts is None else end_ts,
            owner_user_id=self.owner or None,
            platform=self.platform or None,
            seller_id=self.seller_id or None,
            time_field="purchase",
        )
        sql = sql.replace("FROM [orders] o", _JOIN, 1) + " AND d.[prefecture] IS NOT NULL"
        if focus:
            if self.municipality_code:
                sql += " AND d.[municipality_code] = ?"
                params.append(self.municipality_code)
            elif self.prefecture:
                sql += " AND d.[prefecture] = ?"
                params.append(self.prefecture)
        return sql, params

    @property
    def has_focus(self) -> bool:
        return bool(self.municipality_code or self.prefecture)
