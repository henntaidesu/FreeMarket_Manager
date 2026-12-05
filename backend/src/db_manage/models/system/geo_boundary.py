# -*- coding: utf-8 -*-
"""地图边界数据 [geo_boundaries]：一张地图一行，``geojson`` 存整份 FeatureCollection 文本。

``map_key``：``jp`` = 47 都道府县；``muni-all`` = 全国市区町村合并（全国图放大时用）；``muni-<两位县代码>`` = 该县市区町村（政令市到区，
feature 的 ``code`` = 国土数値情報 N03_007，与 ``delivery_offices.municipality_code`` 对应）。
种子数据随后端发布（``delivery_tracking/geo_seed/``），启动时按 ``version``（内容 sha1）导入 / 更新，
见 ``delivery_tracking.geo_store``。系统概览地图经 ``/dashboard/geo-boundary/{map_key}`` 读取。
"""

from typing import Any, Dict, List

from ...base_model import BaseModel


class GeoBoundaryModel(BaseModel):
    @classmethod
    def get_table_name(cls) -> str:
        return "geo_boundaries"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            "id": {"type": "INTEGER", "primary_key": True, "autoincrement": True, "not_null": True},
            "map_key": {"type": "TEXT", "not_null": True, "unique": True, "max_length": 32},
            "name": {"type": "TEXT", "not_null": False, "default": None, "max_length": 50},
            "geojson": {"type": "TEXT", "not_null": True},
            "version": {"type": "TEXT", "not_null": False, "default": None, "max_length": 64},
            "source": {"type": "TEXT", "not_null": False, "default": None, "max_length": 300},
            "updated_at": {"type": "INTEGER", "not_null": False, "default": None},
        }

    @classmethod
    def get_indexes(cls) -> List[Dict[str, Any]]:
        return [
            {"name": "idx_geo_boundaries_map_key", "columns": ["map_key"], "unique": True},
        ]
