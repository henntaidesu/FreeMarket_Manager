# -*- coding: utf-8 -*-
"""ヤフオク!拍卖出品（auctions.yahoo.co.jp/sell/jp/show/submit）自动化包。

- ``_constants``：URL / 选择器 / 枚举映射（实测于 2026-12）
- ``_fields``：各字段设值 + 回读校验
- ``post``：主流程 ``post_to_yahoo_auction``
"""

from ._constants import DEFAULT_AUCTION_DAYS, DEFAULT_AUCTION_END_HOUR, DEFAULT_SHIP_METHOD
from .post import post_to_yahoo_auction, validate_auction_params

__all__ = [
    "post_to_yahoo_auction",
    "validate_auction_params",
    "DEFAULT_AUCTION_DAYS",
    "DEFAULT_AUCTION_END_HOUR",
    "DEFAULT_SHIP_METHOD",
]
