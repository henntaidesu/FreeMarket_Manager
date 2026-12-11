# -*- coding: utf-8 -*-
"""ヤフオク!拍卖出品主流程 ``post_to_yahoo_auction``。

雅虎账号选「拍卖」时由出品分派（``web_drive_handler/listing.py``）调到这里；即购仍走
Yahoo!フリマ 的 ``post_to_yahoo``。返回值字段与另外两个平台一致（``submitted`` /
``submit_clicked`` / ``submit_uncertain`` / 各步 ``*_error``），任务队列无需分支。

流程：分类预选页 → 「このカテゴリに出品」→ 填表 → 「確認する」→ 确认页
（校验不过会留在确认页并列出错误，此时按失败处理、什么都没出品）→ 「出品する」。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from ._constants import (
    AUCTION_COOKIE_DOMAINS,
    AUCTION_LOGIN_HINT,
    CONFIRM_BUTTON,
    DEFAULT_ELEMENT_TIMEOUT_MS,
    DEFAULT_PAGE_LOAD_TIMEOUT_MS,
    PREVIEW_ERROR_MARK,
    PREVIEW_PATH,
    PREVIEW_SUBMIT_BUTTON,
    PRICE_MAX,
    SHIP_METHOD_DELIVERTYPE,
    START_PRICE_MIN,
    SUBMIT_CONFIRM_TIMEOUT_MS,
    SUBMIT_SUCCESS_TEXTS,
    TOPSUBMIT_URL_TPL,
)
from ._fields import (
    dismiss_campaign_modal,
    enter_form,
    fill_title,
    select_condition,
    set_auction_prices,
    set_closing,
    set_description,
    set_location,
    set_ship_method,
    set_ship_schedule,
    set_shipping_payer,
    upload_images,
)

log = logging.getLogger(__name__)

_LOGIN_URL_MARKERS = ("login.yahoo.co.jp", "account.edit.yahoo.co.jp")
#: 完成页里指向新拍品的链接：page.auctions.yahoo.co.jp/jp/auction/<ID>
_AUCTION_ID_RE = re.compile(r"/jp/auction/([a-z]?\d{6,})")


def validate_auction_params(
    *, category_id: str, start_price: int, buyout_price: int, ship_method: str
) -> None:
    """进浏览器之前就能判定的错误：抛 ValueError（分派层转 400，任务判「确未挂牌」）。"""
    if not str(category_id or "").strip():
        raise ValueError("该商品类型未配置ヤフオク分类 ID，请到「系统管理 → 商品类型映射」补充后再出品")
    if not (START_PRICE_MIN <= int(start_price) <= PRICE_MAX):
        raise ValueError(f"开始价格须在 {START_PRICE_MIN}~{PRICE_MAX} 円之间")
    if buyout_price and int(buyout_price) <= int(start_price):
        raise ValueError("即决价格必须高于开始价格")
    if (ship_method or "").strip() not in SHIP_METHOD_DELIVERTYPE:
        raise ValueError(f"不支持的ヤフオク配送方式：{ship_method!r}")


async def _preview_errors(page: Any) -> str:
    """确认页校验不过时，取「入力内容に誤りがあります」之后的那几行错误。"""
    try:
        text = await page.evaluate("document.body.innerText")
    except Exception:
        return ""
    i = text.find(PREVIEW_ERROR_MARK)
    if i < 0:
        return ""
    lines = [ln.strip() for ln in text[i:].splitlines() if ln.strip()]
    out: List[str] = []
    for ln in lines[1:8]:
        if ln == "商品の情報":
            break
        out.append(ln)
    return "；".join(out) or PREVIEW_ERROR_MARK


async def run_form(
    page: Any,
    *,
    category_id: str,
    name: str,
    description: str,
    local_images: Sequence[str],
    status: str,
    shipping_payer: str,
    ship_method: str,
    shipping_days: str,
    shipping_from_area_id: str,
    start_price: int,
    buyout_price: int,
    auction_days: int,
    auction_end_hour: int,
    element_timeout_ms: int,
    report: Any,
    result: Dict[str, Any],
    dry_run: bool = False,
) -> Dict[str, Any]:
    """在已打开的分类预选页上完成整张表单并出品。

    ``dry_run=True`` 时走到确认页为止、不点「出品する」——确认页本身不会出品。
    """
    from ..post_to_macket._helpers import _abort_listing

    steps = [
        ("category", "分类", "category_error", "正在进入ヤフオク出品表单…",
         lambda: enter_form(page, category_id, element_timeout_ms=element_timeout_ms), "category_label"),
        ("upload_images", "图片上传", "images_error", f"正在上传商品图片（{len(local_images)} 张）…",
         lambda: upload_images(page, local_images), "images_uploaded"),
        ("name", "商品名称", "name_error", "正在填写商品名称…",
         lambda: fill_title(page, name, element_timeout_ms=element_timeout_ms), None),
        ("condition", "商品状态", "condition_error", "正在选择商品状态…",
         lambda: select_condition(page, status, element_timeout_ms=element_timeout_ms), "condition_label"),
        ("description", "商品说明", "description_error", "正在填写商品说明…",
         lambda: set_description(page, description), None),
        ("shipping_from", "发货地区", "shipping_from_error", "正在选择发货地区…",
         lambda: set_location(page, shipping_from_area_id, element_timeout_ms=element_timeout_ms), None),
        ("shipping_payer", "送料負担", "shipping_payer_error", "正在选择送料負担…",
         lambda: set_shipping_payer(page, shipping_payer, element_timeout_ms=element_timeout_ms), None),
        ("shipping_method", "配送方式", "shipping_method_error", "正在选择配送方式…",
         lambda: set_ship_method(page, ship_method, element_timeout_ms=element_timeout_ms), "shipping_method_note"),
        ("shipping_days", "发货天数", "shipping_days_error", "正在选择发货天数…",
         lambda: set_ship_schedule(page, shipping_days, element_timeout_ms=element_timeout_ms), None),
        ("sale_price", "价格", "sale_price_error", "正在填写开始价格 / 即决价格…",
         lambda: set_auction_prices(page, start_price, buyout_price, element_timeout_ms=element_timeout_ms), None),
        ("auction_closing", "拍卖期限", "auction_closing_error", "正在选择终了日时…",
         lambda: set_closing(page, auction_days, auction_end_hour, element_timeout_ms=element_timeout_ms), "auction_closing"),
    ]
    done_flags = {
        "category": "category_selected", "name": "name_filled", "condition": "condition_set",
        "description": "description_filled", "shipping_from": "shipping_from_set",
        "shipping_method": "shipping_method_set", "shipping_days": "shipping_days_set",
        "sale_price": "price_filled",
    }
    for step, label_zh, error_key, msg, action, value_key in steps:
        if step == "upload_images" and not local_images:
            continue
        report(step, msg)
        try:
            value = await action()
        except Exception as exc:
            _abort_listing(result, report, step=step, label_zh=label_zh, error_key=error_key, exc=exc)
        if value_key:
            result[value_key] = value
        if step in done_flags:
            result[done_flags[step]] = True
    result["sale_type_set"] = True

    # ── 確認する → 确认页 ── #
    report("confirm", "正在进入确认页…")
    try:
        await dismiss_campaign_modal(page)
        await page.locator(CONFIRM_BUTTON).click(timeout=element_timeout_ms)
        await page.wait_for_url(f"**{PREVIEW_PATH}**", timeout=element_timeout_ms * 2)
        await page.wait_for_load_state("domcontentloaded")
    except Exception as exc:
        _abort_listing(result, report, step="confirm", label_zh="确认页", error_key="submit_error", exc=exc)
    errors = await _preview_errors(page)
    if errors or not await page.locator(PREVIEW_SUBMIT_BUTTON).count():
        _abort_listing(result, report, step="confirm", label_zh="ヤフオク表单校验", error_key="submit_error",
                       exc=errors or "确认页没有「出品する」按钮")

    if dry_run:
        report("dry_run", "演练模式：已到确认页，未点击「出品する」")
        result["dry_run"] = True
        return result

    # ── 出品する ── #
    report("submit", "正在点击「出品する」提交…")
    try:
        await page.locator(PREVIEW_SUBMIT_BUTTON).click(timeout=element_timeout_ms)
        result["submit_clicked"] = True
    except Exception as exc:
        _abort_listing(result, report, step="submit", label_zh="出品提交", error_key="submit_error", exc=exc)

    # 完成页（实测）：「出品手続きが完了しました」+ 指向新拍品的 /jp/auction/<aID> 链接，任一即成功。
    # 判不出来就按「不确定」处理：保留预扣减，绝不当失败重来。
    try:
        await page.wait_for_function(
            """([texts, path]) => {
                if (location.pathname.includes(path)) return false;
                const body = document.body ? document.body.innerText : '';
                if (texts.some((t) => body.includes(t))) return true;
                return [...document.querySelectorAll('a[href*="/jp/auction/"]')].length > 0;
            }""",
            arg=[list(SUBMIT_SUCCESS_TEXTS), PREVIEW_PATH],
            timeout=SUBMIT_CONFIRM_TIMEOUT_MS,
        )
        result["submitted"] = True
        hrefs = await page.evaluate(
            "() => [...document.querySelectorAll('a[href*=\"/jp/auction/\"]')].map((a) => a.href)"
        )
        for h in hrefs or []:
            m = _AUCTION_ID_RE.search(str(h))
            if m:
                result["auction_id"] = m.group(1)
                break
        log.info("[yahoo_auction] 出品成功 auction_id=%s 落地页=%s", result.get("auction_id"), page.url)
    except Exception as exc:
        result["submit_uncertain"] = True
        result["submit_uncertain_message"] = str(exc)
        log.warning("[yahoo_auction] 已点击出品但未确认结果（按不确定处理）：%s", exc)
        report("submit_uncertain", "已点击出品但未确认结果，请到ヤフオク「出品中」确认，勿重复出品")
    try:
        result["url_after_submit"] = page.url
    except Exception:
        pass
    return result


def _prepare_images(
    image_urls: Sequence[str],
    *,
    account_id: int,
    watermark: bool,
    dedicated_for: str,
    mgmt_inventory_id: Optional[int],
    listing_qty: int,
    description: str,
    report: Any,
) -> List[str]:
    """本地化 → 专用首图 → 水印 → 管理暗码，顺序与另外两个平台一致。"""
    from ..post_to_macket._helpers import _resolve_image_to_local
    from ..post_to_macket._mgmt_code import embed_listing_mgmt_codes

    local_images: List[str] = []
    for u in image_urls:
        p = _resolve_image_to_local(u)
        if p:
            local_images.append(p)
        else:
            log.warning("无法解析图片路径，跳过: %s", u)
    if (dedicated_for or "").strip():
        from ..post_to_macket._dedicated_cover import prepend_dedicated_cover

        report("dedicated_cover", "正在生成专用出品首图…")
        local_images = prepend_dedicated_cover(local_images, dedicated_for, "yahoo")
    if watermark and local_images:
        from ..post_to_macket._watermark import (
            account_avatar_path,
            apply_watermark_to_images,
            build_watermark_text,
        )

        wm_text = build_watermark_text(account_id)
        wm_avatar = account_avatar_path(account_id)
        if wm_text or wm_avatar:
            report("watermark", f"正在为 {len(local_images)} 张图片添加水印…")
            local_images = apply_watermark_to_images(local_images, wm_text, wm_avatar)
    return embed_listing_mgmt_codes(
        local_images,
        mgmt_inventory_id=mgmt_inventory_id,
        listing_qty=listing_qty,
        description=description,
        report=report,
    )


async def post_to_yahoo_auction(
    manager: Any,
    account_key: str,
    *,
    category_id: str,
    name: str = "",
    description: str = "",
    image_urls: Sequence[str] = (),
    status: str = "",
    shipping_payer: str = "seller",
    ship_method: str = "",
    shipping_days: str = "2_3_days",
    shipping_from_area_id: str = "",
    start_price: int = 0,
    buyout_price: int = 0,
    auction_days: int = 6,
    auction_end_hour: int = 22,
    watermark: bool = False,
    dedicated_for: str = "",
    mgmt_inventory_id: Optional[int] = None,
    listing_qty: int = 1,
    page_load_timeout_ms: int = DEFAULT_PAGE_LOAD_TIMEOUT_MS,
    element_timeout_ms: int = DEFAULT_ELEMENT_TIMEOUT_MS,
    progress_job_id: Optional[str] = None,
) -> Dict[str, Any]:
    """在独立无头出品浏览器里完成一次ヤフオク!拍卖出品（调用方须持有出品锁）。"""
    from ....core.listing_session import listing_automation_browser
    from ....core.manager import EdgeWebDriveManager
    from ....core.paths import mercari_account_key, mercari_id_from_account_key
    from ..post_to_macket._helpers import ListingAborted, _make_listing_progress_reporter

    if not isinstance(manager, EdgeWebDriveManager):
        raise TypeError("manager 须为 EdgeWebDriveManager 实例")
    validate_auction_params(
        category_id=category_id, start_price=start_price,
        buyout_price=buyout_price, ship_method=ship_method,
    )
    account_id = mercari_id_from_account_key(account_key)
    if account_id is None:
        raise ValueError(f"无效的 account_key: {account_key}")
    main_key = mercari_account_key(account_id)
    report = _make_listing_progress_reporter((progress_job_id or "").strip() or None)

    local_images = _prepare_images(
        image_urls, account_id=account_id, watermark=watermark, dedicated_for=dedicated_for,
        mgmt_inventory_id=mgmt_inventory_id, listing_qty=listing_qty,
        description=description, report=report,
    )

    result: Dict[str, Any] = {
        "platform": "yahoo_auction",
        "account_key": main_key,
        "main_account_key": main_key,
        "url": None,
        "images_uploaded": 0,
        "name_filled": False,
        "category_selected": False,
        "condition_set": False,
        "description_filled": False,
        "shipping_method_set": False,
        "shipping_from_set": False,
        "shipping_days_set": False,
        "sale_type_set": False,
        "price_filled": False,
        "submit_clicked": False,
        "submitted": False,
        "aborted": False,
        "browser_kept_open": False,
    }

    report("open_session", "正在初始化独立无头出品浏览器并进入ヤフオク出品页…")
    async with listing_automation_browser(
        account_id,
        start_url=TOPSUBMIT_URL_TPL.format(cid=str(category_id).strip()),
        cookie_domains=AUCTION_COOKIE_DOMAINS,
        login_hint=AUCTION_LOGIN_HINT,
    ) as (mgr, browser_key):
        page = await mgr.active_tab_page(browser_key)
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=page_load_timeout_ms)
        except Exception:
            pass
        await page.wait_for_timeout(1500)
        try:
            url = (page.url or "").lower()
            if any(m in url for m in _LOGIN_URL_MARKERS):
                raise RuntimeError("雅虎账号未登录（ヤフオク出品页跳到了登录页），请重新登录该账号后重试")
            await run_form(
                page,
                category_id=str(category_id).strip(),
                name=name,
                description=description,
                local_images=local_images,
                status=status,
                shipping_payer=shipping_payer,
                ship_method=ship_method,
                shipping_days=shipping_days,
                shipping_from_area_id=shipping_from_area_id,
                start_price=int(start_price),
                buyout_price=int(buyout_price or 0),
                auction_days=int(auction_days),
                auction_end_hour=int(auction_end_hour),
                element_timeout_ms=element_timeout_ms,
                report=report,
                result=result,
            )
        except ListingAborted:
            report("aborted", f"上架已终止（{result.get('abort_message', '步骤失败')}）")
        except Exception as exc:
            result["aborted"] = True
            result["fatal_error"] = str(exc)
            log.exception("[yahoo_auction] 未预期异常，已终止")
            report("fatal_error", f"上架流程异常终止：{exc}")
        try:
            result["url"] = page.url
        except Exception:
            pass
    return result
