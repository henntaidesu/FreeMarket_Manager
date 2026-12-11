# -*- coding: utf-8 -*-
"""ヤフオク!出品页（``auctions.yahoo.co.jp/sell/jp/show/submit``）的 URL / 选择器 / 枚举映射。

与 Yahoo!フリマ 出品页（``post_to_yahoo``）完全是两套表单：这边是服务端渲染的老式 form，
字段有稳定的 ``name`` / ``id``，所以按 name 定位，不按文案。以下均为 2026-12 实测：

- 分类：``/sell/jp/show/topsubmit?category=<ID>`` 会把分类树预选到该 ID，点
  ``#updateCategory``（「このカテゴリに出品」）进入表单，表单里 ``input[name=category]`` 即该 ID；
- 说明：富文本编辑器（iframe designMode），纯文本 textarea 是隐藏的，只能经页面全局
  ``editor.SetHTML(html, 'html')`` 写入；
- 终了日时：``select#ClosingYMD``（今天起 8 个日期）+ ``select#ClosingTime``（整点）；
  ``Duration`` 由页面脚本按日期自动算；
- 「確認する」只进确认页（``/show/preview``），确认页的 ``#auc_preview_submit_up``
  （「ガイドラインに同意して出品する」）才真正出品。
"""
from __future__ import annotations

from typing import Dict, Tuple

AUCTION_HOST = "auctions.yahoo.co.jp"
#: 分类预选页；{cid} = ヤフオク分类 ID
TOPSUBMIT_URL_TPL = "https://auctions.yahoo.co.jp/sell/jp/show/topsubmit?category={cid}"
SUBMIT_PATH = "/sell/jp/show/submit"
PREVIEW_PATH = "/sell/jp/show/preview"

#: 登录 Cookie 与 Yahoo!フリマ 相同（Yahoo! JAPAN ID）
AUCTION_COOKIE_DOMAINS: Tuple[str, ...] = ("yahoo",)
AUCTION_LOGIN_HINT = AUCTION_HOST

DEFAULT_PAGE_LOAD_TIMEOUT_MS = 60_000
DEFAULT_ELEMENT_TIMEOUT_MS = 20_000
#: 单张图片上传到雅虎图床（回填 ImageFullPathN）的等待上限
IMAGE_UPLOAD_TIMEOUT_MS = 60_000
SUBMIT_CONFIRM_TIMEOUT_MS = 60_000

# ── 选择器 ── #
CATEGORY_CONFIRM_BUTTON = "#updateCategory"
CATEGORY_INPUT = "input[name=category]"
#: 进表单时可能弹出的活动弹层（遮住整页、拦截点击），按钮文案「出品を続ける」
CAMPAIGN_MODAL = "#js-CampaignPRModal"
CAMPAIGN_CONTINUE_TEXT = "出品を続ける"

IMAGE_FILE_INPUT = "#selectFileMultiple"
IMAGE_FULLPATH_TPL = "#auc_image_fullpath{n}"
IMAGE_MAX_COUNT = 10

TITLE_INPUT = "#fleaTitleForm"
CONDITION_SELECT = "select[name=istatus]"
LOCATION_SELECT = "select[name=loc_cd]"
SHIP_SCHEDULE_SELECT = "select[name=shipschedule]"
SHIPPING_PAYER_RADIO_TPL = "input[name=shipping_dummy][value={v}]"
SHIPPING_PAYER_HIDDEN = "input[name=shipping]"
SHIP_METHOD_RADIO_TPL = "input[name=shipmethod_dummy][data-delivertype={t}]"
SALESMODE_AUCTION_RADIO = "#salesmode_auction"
START_PRICE_INPUT = "#auc_StartPrice"
BUYOUT_EXPAND_TRIGGER = "#expand_BidOrBuyPrice .js-expand-trigger"
BUYOUT_EXPAND_BOX = "#expand_BidOrBuyPrice"
BUYOUT_PRICE_INPUT = "#auc_BidOrBuyPrice"
CLOSING_DATE_SELECT = "#ClosingYMD"
CLOSING_HOUR_SELECT = "#ClosingTime"
CONFIRM_BUTTON = "#submit_form_btn"
PREVIEW_SUBMIT_BUTTON = "#auc_preview_submit_up"
#: 确认页校验不过时页面顶部的提示（其后逐条列出错误）
PREVIEW_ERROR_MARK = "入力内容に誤りがあります"

# 商品の状態：API status → istatus 的 option value
CONDITION_VALUE: Dict[str, str] = {
    "new_unused": "new",
    "almost_unused": "used10",
    "good": "used20",
    "fair": "used40",
    "used": "used60",
    "bad": "used80",
}

# 支払いから発送までの日数：shipschedule 的 option value（1〜2日 / 2〜3日 / 3〜7日）
SHIP_SCHEDULE_VALUE: Dict[str, str] = {
    "1_2_days": "1",
    "2_3_days": "7",
    # 煤炉的 4~7 日对应 3〜7日（ヤフオク没有 4~7 档）
    "4_7_days": "2",
}

#: 配送方式（出品弹窗的取值）→ おてがる配送 radio 的 data-delivertype。
#: 只收不需要另选尺寸 / 重量的全国一律价方式；「ゆうパケット」那个 radio 同时涵盖
#: ゆうパケットポスト（页面把两者画在同一个选项里）。
SHIP_METHOD_DELIVERTYPE: Dict[str, str] = {
    "nekoposu": "is_yahuneko_nekoposu_ship",
    "taqbin_compact": "is_yahuneko_taqbin_compact_ship",
    "yupacket_post_mini": "is_jp_yupacket_post_mini_official_ship",
    "yupacket": "is_jp_yupacket_official_ship",
    "yupacket_plus": "is_jp_yupacket_plus_official_ship",
}
DEFAULT_SHIP_METHOD = "yupacket"

#: 拍卖天数（终了日 = 今天(JST) + N 天）。实测可选窗口是「此刻 ~ 此刻 + 7 天」按整点切：
#: ClosingYMD 列今天起 8 个日期，今天只剩此刻之后的时段，第 8 天只到此刻的钟点。
#: 所以 7 天只能配此刻之前的终了时段——默认取 6 天，任何时段都可用。
AUCTION_DAYS_MIN = 1
AUCTION_DAYS_MAX = 7
DEFAULT_AUCTION_DAYS = 6
DEFAULT_AUCTION_END_HOUR = 22

START_PRICE_MIN = 1
PRICE_MAX = 9_999_999_999

#: 出品完成页（POST 落在 ``/sell/jp/config/submit``）的判定文案，2026-12 实测为
#: 「以下の商品の出品手続きが完了しました。」，同页带 ``/jp/auction/<aID>`` 链接（如 u1255892009）
SUBMIT_SUCCESS_TEXTS: Tuple[str, ...] = ("出品手続きが完了しました",)
