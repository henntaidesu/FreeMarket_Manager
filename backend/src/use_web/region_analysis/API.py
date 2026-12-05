# -*- coding: utf-8 -*-
"""地区分析页（/#/region-analysis）的接口：围绕购入热点地图的地区销售 / 配送时效 / 商品偏好 / 趋势。

完整 URL：GET /mercariV2/src/use_web/region-analysis/summary
地图边界复用 /dashboard/geo-boundary/{key}（该组的页面权限里也列了本页）。
"""
from fastapi import APIRouter

from .units.summary import region_analysis_summary

router = APIRouter()

router.add_api_route("/summary", region_analysis_summary, methods=["GET"])
