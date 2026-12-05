# -*- coding: utf-8 -*-
"""订单派送目的地 [delivery_destinations]：一个运单号 → 最后派送它的局 / 营业所与所在都道府县、市区町村。

系统概览「购入热点地图」的数据源。已完成订单的运单号拿去问邮局 / 黑猫的公开查询页，
取**送达那一条**履历的取扱局（日本郵便 直接带県名；ヤマト 只给营业所，県名另从营业所页面的住所里取）。

单列一张表而不是给 ``orders`` 加列：订单行由两个平台的同步反复整行写回，
这几列与同步无关，放在别处就不必担心哪条同步路径把它们覆盖成空。
按 ``tracking_no`` 关联（与 ``orders.tracking_no`` 逐字节相同），一个号码只查一次。
"""

from typing import Any, Dict, List

from ...base_model import BaseModel


class DeliveryDestinationModel(BaseModel):
    @classmethod
    def get_table_name(cls) -> str:
        return "delivery_destinations"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            "id": {"type": "INTEGER", "primary_key": True, "autoincrement": True, "not_null": True},
            "tracking_no": {"type": "TEXT", "not_null": True, "unique": True, "max_length": 64},
            "carrier": {"type": "TEXT", "not_null": False, "default": None, "max_length": 20},
            # 派送局 / 营业所名（博多北郵便局 / 横浜神奈川営業所（神奈川栗田谷））
            "office": {"type": "TEXT", "not_null": False, "default": None, "max_length": 200},
            # 派送局代码 → delivery_offices.office_code（``jp:<日本郵便局 id>`` / ``yt:<ヤマト JC>``）
            "office_code": {"type": "TEXT", "not_null": False, "default": None, "max_length": 32},
            # 都道府县全称（東京都 / 福岡県 / 北海道 / 大阪府）；NULL = 还没解析出来
            "prefecture": {"type": "TEXT", "not_null": False, "default": None, "max_length": 20},
            # 市区町村（政令市到区，代码 = 国土数値情報 N03_007）；派送局住所在 delivery_offices
            "municipality_code": {"type": "TEXT", "not_null": False, "default": None, "max_length": 10},
            "municipality": {"type": "TEXT", "not_null": False, "default": None, "max_length": 100},
            "delivered_at": {"type": "INTEGER", "not_null": False, "default": None},
            # 承运公司收件时刻 = 履历第一条（引受 / 荷物受付）。配送时效 = delivered_at − accepted_at，
            # 比 orders.shipped_at（卖家点发货通知的时刻，且约四成历史订单没有）准
            "accepted_at": {"type": "INTEGER", "not_null": False, "default": None},
            # 履历页上的商品种别（日本郵便：ゆうパケット / ゆうパック…；ヤマト 页面没有，留空）。
            # 订单上的配送方式名多数只写「日本郵便」，按方式比时效得靠这一列
            "item_kind": {"type": "TEXT", "not_null": False, "default": None, "max_length": 50},
            # 完整配送履历：查询成功时整份写入（events 全部条目 + 状态 + 查询页 URL），
            # 之后查询失败 / 号码过期都不会覆盖它——日本郵便 约 100 天后就查不到了，这是唯一留存
            "trace_json": {"type": "TEXT", "not_null": False, "default": None},
            "trace_status": {"type": "TEXT", "not_null": False, "default": None, "max_length": 100},
            "fetched_at": {"type": "INTEGER", "not_null": False, "default": None},
            # 失败次数；到上限即退出候选集（号码过期查不到等永久失败直接记满）
            "failures": {"type": "INTEGER", "not_null": False, "default": 0},
            "error": {"type": "TEXT", "not_null": False, "default": None, "max_length": 500},
        }

    @classmethod
    def get_indexes(cls) -> List[Dict[str, Any]]:
        return [
            {"name": "idx_delivery_destinations_tracking_no", "columns": ["tracking_no"], "unique": True},
            {"name": "idx_delivery_destinations_office_code", "columns": ["office_code"], "unique": False},
        ]
