# -*- coding: utf-8 -*-
"""ヤフオク!出品表单各字段的设值。每一步设完都回读，没吃进去就抛错（由主流程转成 *_error）。"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, List, Sequence

from ..post_to_yahoo._constants import PREFECTURE_BY_AREA_ID
from ._constants import (
    AUCTION_DAYS_MAX,
    AUCTION_DAYS_MIN,
    BUYOUT_EXPAND_BOX,
    BUYOUT_EXPAND_TRIGGER,
    BUYOUT_PRICE_INPUT,
    CAMPAIGN_CONTINUE_TEXT,
    CAMPAIGN_MODAL,
    CATEGORY_CONFIRM_BUTTON,
    CATEGORY_INPUT,
    CLOSING_DATE_SELECT,
    CLOSING_HOUR_SELECT,
    CONDITION_SELECT,
    CONDITION_VALUE,
    IMAGE_FILE_INPUT,
    IMAGE_FULLPATH_TPL,
    IMAGE_MAX_COUNT,
    IMAGE_UPLOAD_TIMEOUT_MS,
    LOCATION_SELECT,
    SALESMODE_AUCTION_RADIO,
    SHIP_METHOD_DELIVERTYPE,
    SHIP_METHOD_RADIO_TPL,
    SHIP_SCHEDULE_SELECT,
    SHIP_SCHEDULE_VALUE,
    SHIPPING_PAYER_HIDDEN,
    SHIPPING_PAYER_RADIO_TPL,
    START_PRICE_INPUT,
    TITLE_INPUT,
)

log = logging.getLogger(__name__)

_JST = timezone(timedelta(hours=9))


async def dismiss_campaign_modal(page: Any) -> None:
    """活动弹层盖住整页时，后续一切点击都会被它拦下——有就点「出品を続ける」。"""
    try:
        shown = await page.evaluate(
            "(sel) => { const m = document.querySelector(sel); return !!m && m.classList.contains('is-show'); }",
            CAMPAIGN_MODAL,
        )
    except Exception:
        return
    if not shown:
        return
    try:
        await page.locator(CAMPAIGN_MODAL).get_by_text(CAMPAIGN_CONTINUE_TEXT, exact=True).first.click(
            timeout=5000
        )
        log.info("[yahoo_auction] 已关闭活动弹层")
    except Exception as exc:
        log.warning("[yahoo_auction] 活动弹层关闭失败: %s", exc)


async def enter_form(page: Any, category_id: str, *, element_timeout_ms: int) -> str:
    """在分类预选页点「このカテゴリに出品」进入出品表单，并确认表单带上了该分类。"""
    btn = page.locator(CATEGORY_CONFIRM_BUTTON)
    try:
        await btn.wait_for(state="visible", timeout=element_timeout_ms)
    except Exception as exc:
        raise RuntimeError(
            f"分类页没有出现「このカテゴリに出品」（分类 ID {category_id} 可能不存在或不是末级分类）"
        ) from exc
    await btn.click(timeout=element_timeout_ms)
    await page.locator(TITLE_INPUT).wait_for(state="attached", timeout=element_timeout_ms)
    await dismiss_campaign_modal(page)
    got = await page.evaluate(
        "(sel) => (document.querySelector(sel) || {}).value || ''", CATEGORY_INPUT
    )
    if str(got).strip() != str(category_id):
        raise RuntimeError(f"表单里的分类是 {got!r}，不是配置的 {category_id}")
    try:
        label = await page.evaluate(
            "() => { const b = document.querySelector('#acMdCateChange');"
            " const box = b && b.parentElement && b.parentElement.parentElement;"
            " return box ? box.innerText.split('\\n')[0].trim() : ''; }"
        )
    except Exception:
        label = ""
    return str(label or category_id)


async def upload_images(page: Any, local_images: Sequence[str]) -> int:
    """多选上传后逐张等 ``ImageFullPathN`` 回填雅虎图床地址——回填了才算传上去。"""
    files: List[str] = list(local_images)[:IMAGE_MAX_COUNT]
    if not files:
        return 0
    await page.set_input_files(IMAGE_FILE_INPUT, files)
    for n in range(1, len(files) + 1):
        sel = IMAGE_FULLPATH_TPL.format(n=n)
        try:
            await page.wait_for_function(
                "(sel) => !!((document.querySelector(sel) || {}).value || '').trim()",
                arg=sel,
                timeout=IMAGE_UPLOAD_TIMEOUT_MS,
            )
        except Exception as exc:
            raise RuntimeError(f"第 {n} 张图片未上传成功（共 {len(files)} 张）") from exc
    return len(files)


async def fill_title(page: Any, name: str, *, element_timeout_ms: int) -> None:
    loc = page.locator(TITLE_INPUT)
    await loc.fill(name.strip(), timeout=element_timeout_ms)
    if (await loc.input_value()).strip() != name.strip():
        raise RuntimeError("商品名未写入")


async def _select_value(page: Any, sel: str, value: str, *, what: str, element_timeout_ms: int) -> None:
    await page.select_option(sel, value=value, timeout=element_timeout_ms)
    got = await page.evaluate("(s) => (document.querySelector(s) || {}).value", sel)
    if str(got) != str(value):
        raise RuntimeError(f"{what}未选中（期望 {value}，实际 {got}）")


async def select_condition(page: Any, status: str, *, element_timeout_ms: int) -> str:
    value = CONDITION_VALUE.get((status or "").strip())
    if not value:
        raise ValueError(f"不支持的商品状态：{status!r}")
    await _select_value(page, CONDITION_SELECT, value, what="商品状态", element_timeout_ms=element_timeout_ms)
    return value


async def set_description(page: Any, description: str) -> None:
    """富文本编辑器只认页面自己的 ``editor.SetHTML``：纯文本转义后把换行换成 <br>。"""
    body = html.escape(description.strip()).replace("\r\n", "\n").replace("\n", "<br>")
    ok = await page.evaluate(
        "(h) => { if (typeof editor === 'undefined' || !editor || !editor.SetHTML) return false;"
        " editor.SetHTML(h, 'html'); return true; }",
        body,
    )
    if not ok:
        raise RuntimeError("说明编辑器未就绪（页面没有 editor.SetHTML）")


async def set_location(page: Any, area_id: str, *, element_timeout_ms: int) -> str:
    """loc_cd 的 option value 不是 JIS 顺序（15=山梨県），所以按都道府県名选。"""
    pref = PREFECTURE_BY_AREA_ID.get(str(area_id or "").strip())
    if not pref:
        raise ValueError("ヤフオク出品必须指定发货地区（都道府県），不支持「未定」")
    await page.select_option(LOCATION_SELECT, label=pref, timeout=element_timeout_ms)
    got = await page.evaluate(
        "(s) => { const e = document.querySelector(s); return e ? e.options[e.selectedIndex].text.trim() : ''; }",
        LOCATION_SELECT,
    )
    if got != pref:
        raise RuntimeError(f"发货地区未选中（期望 {pref}，实际 {got}）")
    return pref


async def _check_radio(page: Any, sel: str, *, element_timeout_ms: int) -> None:
    loc = page.locator(sel).first
    try:
        await loc.check(timeout=element_timeout_ms)
    except Exception:
        # 自绘单选：input 本体可能被样式挡住，退回点它所在的 label
        await page.evaluate(
            "(s) => { const r = document.querySelector(s); if (r) (r.closest('label') || r).click(); }",
            sel,
        )


async def set_shipping_payer(page: Any, payer: str, *, element_timeout_ms: int) -> str:
    value = "buyer" if (payer or "").strip() == "buyer" else "seller"
    await _check_radio(page, SHIPPING_PAYER_RADIO_TPL.format(v=value), element_timeout_ms=element_timeout_ms)
    got = await page.evaluate("(s) => (document.querySelector(s) || {}).value", SHIPPING_PAYER_HIDDEN)
    if got != value:
        raise RuntimeError(f"送料負担未切换（期望 {value}，实际 {got}）")
    return value


async def set_ship_method(page: Any, method: str, *, element_timeout_ms: int) -> str:
    """点おてがる配送的 radio；页面把选中项写进同名隐藏字段 ``<delivertype>=yes``，以此回读。"""
    dtype = SHIP_METHOD_DELIVERTYPE.get((method or "").strip())
    if not dtype:
        raise ValueError(f"不支持的ヤフオク配送方式：{method!r}")
    await _check_radio(page, SHIP_METHOD_RADIO_TPL.format(t=dtype), element_timeout_ms=element_timeout_ms)
    flags = await page.evaluate(
        "(names) => Object.fromEntries(names.map((n) => [n, (document.querySelector(`input[type=hidden][name=${n}]`) || {}).value || '']))",
        list(SHIP_METHOD_DELIVERTYPE.values()),
    )
    if flags.get(dtype) != "yes":
        raise RuntimeError(f"配送方式未选中：{flags}")
    others = [k for k, v in flags.items() if k != dtype and v == "yes"]
    if others:
        raise RuntimeError(f"选中了多个配送方式：{[dtype] + others}")
    return dtype


async def set_ship_schedule(page: Any, shipping_days: str, *, element_timeout_ms: int) -> None:
    value = SHIP_SCHEDULE_VALUE.get((shipping_days or "").strip())
    if not value:
        raise ValueError(f"不支持的发货天数：{shipping_days!r}")
    await _select_value(page, SHIP_SCHEDULE_SELECT, value, what="发货天数", element_timeout_ms=element_timeout_ms)


async def _fill_price(page: Any, sel: str, price: int, *, what: str, element_timeout_ms: int) -> None:
    loc = page.locator(sel)
    await loc.fill(str(int(price)), timeout=element_timeout_ms)
    await loc.dispatch_event("change")  # 页面在 onchange 里转半角 + 校验
    got = (await loc.input_value()).strip()
    if got != str(int(price)):
        raise RuntimeError(f"{what}未写入（期望 {price}，实际 {got!r}）")


async def set_auction_prices(
    page: Any, start_price: int, buyout_price: int, *, element_timeout_ms: int
) -> None:
    """販売形式选「オークション」→ 開始価格；即決価格 > 0 时展开「即決価格を設定する」再填。"""
    await _check_radio(page, SALESMODE_AUCTION_RADIO, element_timeout_ms=element_timeout_ms)
    if not await page.locator(SALESMODE_AUCTION_RADIO).is_checked():
        raise RuntimeError("販売形式未切到「オークション」")
    await _fill_price(page, START_PRICE_INPUT, start_price, what="开始价格", element_timeout_ms=element_timeout_ms)
    if buyout_price and buyout_price > 0:
        closed = await page.evaluate(
            "(s) => { const e = document.querySelector(s); return !!e && e.classList.contains('is-close'); }",
            BUYOUT_EXPAND_BOX,
        )
        if closed:
            await page.locator(BUYOUT_EXPAND_TRIGGER).click(timeout=element_timeout_ms)
        await _fill_price(page, BUYOUT_PRICE_INPUT, buyout_price, what="即决价格", element_timeout_ms=element_timeout_ms)


def closing_date(days: int) -> str:
    """终了日 = 今天（JST）+ days，格式与 ClosingYMD 的 option value 一致。"""
    d = max(AUCTION_DAYS_MIN, min(AUCTION_DAYS_MAX, int(days)))
    return (datetime.now(_JST).date() + timedelta(days=d)).isoformat()


async def set_closing(page: Any, days: int, end_hour: int, *, element_timeout_ms: int) -> str:
    """终了日 + 终了时段。时段选项随所选日期变化（当天之后的整点），所以先选日期再读时段。"""
    ymd = closing_date(days)
    dates = await page.evaluate(
        "(s) => [...(document.querySelector(s) || {options: []}).options].map((o) => o.value)",
        CLOSING_DATE_SELECT,
    )
    if ymd not in dates:
        raise RuntimeError(f"终了日 {ymd} 不在可选范围 {dates}")
    await _select_value(page, CLOSING_DATE_SELECT, ymd, what="终了日", element_timeout_ms=element_timeout_ms)
    hour = str(int(end_hour))
    hours = await page.evaluate(
        "(s) => [...(document.querySelector(s) || {options: []}).options].map((o) => o.value)",
        CLOSING_HOUR_SELECT,
    )
    if hour not in hours:
        raise RuntimeError(
            f"终了时段 {hour} 时不在 {ymd} 的可选范围（{','.join(hours)} 时）；"
            "ヤフオク最长 7 天，7 天时只能选此刻之前的时段"
        )
    await _select_value(page, CLOSING_HOUR_SELECT, hour, what="终了时段", element_timeout_ms=element_timeout_ms)
    return f"{ymd} {hour}:00"
