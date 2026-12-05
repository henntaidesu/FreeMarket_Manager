# -*- coding: utf-8 -*-
"""派送局字典 [delivery_offices]：一个局 / 营业所一行（局代码、名称、住所、都道府县、市区町村）。

``delivery_destinations.office_code`` 引用这里的 ``office_code``。代码带承运公司前缀，两家编号互不冲突：
``jp:<日本郵便 局详情页 id>``（如 ``jp:200121742830``）/ ``yt:<ヤマト 营业所 JC>``（如 ``yt:028401``）。
住所来自局详情页，查到一次就不再请求；行一旦写入不随订单删除。
"""

from typing import Any, Dict, List

from ...base_model import BaseModel


class DeliveryOfficeModel(BaseModel):
    @classmethod
    def get_table_name(cls) -> str:
        return "delivery_offices"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            "id": {"type": "INTEGER", "primary_key": True, "autoincrement": True, "not_null": True},
            "office_code": {"type": "TEXT", "not_null": True, "unique": True, "max_length": 32},
            "carrier": {"type": "TEXT", "not_null": False, "default": None, "max_length": 20},
            "name": {"type": "TEXT", "not_null": False, "default": None, "max_length": 200},
            "address": {"type": "TEXT", "not_null": False, "default": None, "max_length": 300},
            "prefecture": {"type": "TEXT", "not_null": False, "default": None, "max_length": 20},
            "municipality_code": {"type": "TEXT", "not_null": False, "default": None, "max_length": 10},
            "municipality": {"type": "TEXT", "not_null": False, "default": None, "max_length": 100},
            # 局所在经纬度（国土地理院 地名・住所検索，见 delivery_tracking.geocode）；热点地图的局气泡用
            "lat": {"type": "REAL", "not_null": False, "default": None},
            "lng": {"type": "REAL", "not_null": False, "default": None},
            "geocoded_at": {"type": "INTEGER", "not_null": False, "default": None},
            "geocode_error": {"type": "TEXT", "not_null": False, "default": None, "max_length": 300},
            "detail_url": {"type": "TEXT", "not_null": False, "default": None, "max_length": 300},
            "fetched_at": {"type": "INTEGER", "not_null": False, "default": None},
            "error": {"type": "TEXT", "not_null": False, "default": None, "max_length": 500},
        }

    @classmethod
    def get_indexes(cls) -> List[Dict[str, Any]]:
        return [
            {"name": "idx_delivery_offices_office_code", "columns": ["office_code"], "unique": True},
            {"name": "idx_delivery_offices_municipality", "columns": ["municipality_code"], "unique": False},
        ]
