# -*- coding: utf-8 -*-
"""出品端点：post_to_market + 进度 + 分类坐标"""

import logging
import re
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from pydantic import BaseModel as PydanticModel, Field
from .....web_drive import get_web_drive_manager

log = logging.getLogger(__name__)


# 出品进度轮询 job_id：仅允许安全字符（前端 crypto.randomUUID() 等）
_LISTING_JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,128}$")

# ──────────────────────── 出品自动化 ──────────────────────── #

class PostToMarketBody(PydanticModel):
    """出品自动化请求体（全字段）。"""

    account_key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = ""
    description: str = ""
    image_urls: List[str] = []
    # 是否为图片添加水印（出品账号名 + 日期）后再上传
    watermark: bool = False
    # 专用出品：买家名，非空时首图换成自动生成的「{名} 様 専用」
    dedicated_for: str = Field(default="", max_length=40)
    # 图片管理暗码：库存 id（说明末尾已不写文本暗号，图片是唯一关联依据）与本挂牌件数
    mgmt_inventory_id: Optional[int] = Field(default=None, ge=1)
    listing_qty: int = Field(default=1, ge=1, le=999)
    # 商品类型：mapping_id 用于从 DB 查出各级 position
    category_mapping_id: Optional[str] = None
    # 商品状態
    status: str = ""
    # 快递費負担：seller / buyer
    shipping_payer: str = "seller"
    # 配送方法：undecided / rakuraku / yuuyu / tanome / regular_mail
    shipping_method: str = "undecided"
    # 販売タイプ + 价格
    sale_type: str = "instant_buy"   # "instant_buy" | "auction"
    auction_duration: str = "normal"  # "normal" | "3hours"（仅煤炉 auction 时生效）
    price: int = 0  # 即购 = 售价；拍卖 = 开始价格
    # ヤフオク!拍卖（雅虎账号 + sale_type=auction）专用
    buyout_price: int = Field(default=0, ge=0)  # 即决价格，0 = 不设
    auction_days: int = Field(default=6, ge=1, le=7)  # 终了日 = 今天(JST) + N 天
    auction_end_hour: int = Field(default=22, ge=0, le=23)  # 终了时段（整点）
    auction_ship_method: str = "yupacket"  # おてがる配送的具体方式，见 post_to_yahoo_auction
    # 发货
    shipping_days: str = "2_3_days"  # "1_2_days" | "2_3_days" | "4_7_days"
    shipping_from_area_id: str = ""  # Mercari area id，如 "13"
    # 代理
    proxy_server: Optional[str] = None  # 已忽略，固定走本机 MITM
    use_mitm_proxy: bool = True
    # 可选：与 GET /listing/post-progress/{job_id} 配合展示当前步骤
    progress_job_id: Optional[str] = Field(default=None, max_length=128)

def _get_category_positions(mapping_id: Optional[str], platform: str) -> list:
    """该商品类型在指定平台的分类点选路径（逐级点第 N 项）；查不到返回空数组。"""
    if not mapping_id:
        return []
    try:
        from .....db_manage.models.system.product_type_category_mapping import (
            ProductTypeCategoryMappingModel,
        )
        return ProductTypeCategoryMappingModel.positions_for(mapping_id, platform)
    except Exception as exc:
        log.warning("查询 %s 分类位置失败: %s", platform, exc)
        return []


def _get_auction_category_id(mapping_id: Optional[str]) -> str:
    """该商品类型的ヤフオク分类 ID；未配置 / 查询失败返回空串。"""
    if not mapping_id:
        return ""
    try:
        from .....db_manage.models.system.product_type_category_mapping import (
            ProductTypeCategoryMappingModel,
        )
        return ProductTypeCategoryMappingModel.auction_category_id_for(mapping_id)
    except Exception as exc:
        log.warning("查询ヤフオク分类 ID 失败: %s", exc)
        return ""


def _account_platform(account_id: int) -> str:
    """账号所属市集平台：``mercari``（默认）/ ``yahoo``。"""
    try:
        from .....db_manage.models.shop_accounts.shop_account import ShopAccountModel

        acc = ShopAccountModel.find_by_id(id=int(account_id))
        return (str(getattr(acc, "platform", "") or "").strip() or "mercari") if acc else "mercari"
    except Exception as exc:
        log.warning("查询账号平台失败（按煤炉处理）: %s", exc)
        return "mercari"


def listing_post_progress(job_id: str):
    """出品自动化执行过程中轮询当前步骤（与 POST body.progress_job_id 对应）。"""
    from .....web_drive.listing.units.listing_progress import get_listing_progress

    jid = (job_id or "").strip()
    if not _LISTING_JOB_ID_RE.fullmatch(jid):
        raise HTTPException(status_code=400, detail="invalid job_id")
    row = get_listing_progress(jid)
    if not row:
        return {"success": True, "data": {"step": None, "label_zh": None, "ts": None}}
    return {"success": True, "data": row}

async def post_to_market(
    body: PostToMarketBody,
    *,
    background_caller: bool = False,
    wait_for_lock: Optional[bool] = None,
):
    """
    在出品专用**独立无头** profile（``mercari_{id}__listing``）经 SSL 中间人代理打开
    https://jp.mercari.com/sell/create，并自动完成全部表单步骤：
      · Switch 检查 → 图片上传 → 商品名/说明填写
      · 商品类型选择 → 販売タイプ+价格 → 发货天数 → 发货地址
    登录态进入时从主 profile 克隆 Cookie，不占用 ``mercari_{id}``——与自动同步、
    /#/mercari-accounts「打开浏览器」互不冲突；流程结束后无头会话立即关闭。

    **按账号平台分派**：``mercari_accounts.platform`` 为 ``yahoo`` 时改跑 Yahoo!フリマ
    出品（``post_to_yahoo``，分类取映射表的 ``yahoo_category_positions``），返回值字段与煤炉一致；
    雅虎账号选了拍卖（``sale_type=auction``）则跑ヤフオク!出品（``post_to_yahoo_auction``，
    分类取映射表的 ``yahoo_auction_category_id``）。

    全局出品锁：同一时刻只允许一个出品在执行（跨账号、跨用户）。
    - HTTP 手动出品（默认）：锁被占用时直接 409，前端提示稍候再试；
    - ``background_caller=True``（自动补挂等后台任务）：排队等待锁，不丢任务，
      且**不再进账号串行队列**（调用方已在队列槽内，再入队会自我死锁）。
    - ``wait_for_lock``：单独控制「等锁 / 冲突即 409」，默认跟随 ``background_caller``。
      任务队列 worker 传 ``background_caller=False, wait_for_lock=True``——
      既要进账号串行队列（与同账号同步/待办互斥），又要排队等锁而不是失败。
    """
    from .....web_drive.core.account_serial_queue import (
        queue_key_for_mercari_account,
        run_mercari_serial_async,
    )
    from .....web_drive.core.paths import mercari_id_from_account_key
    from .....web_drive.listing.units.listing_lock import (
        ListingBusyError,
        hold_listing_lock,
    )
    from .....web_drive.listing.units.listing_progress import clear_listing_progress
    from .....web_drive.listing.units.post_to_macket import post_to_market as _do_post
    from .....web_drive.listing.units.post_to_yahoo import post_to_yahoo as _do_post_yahoo
    from .....web_drive.listing.units.post_to_yahoo_auction import (
        post_to_yahoo_auction as _do_post_yahoo_auction,
        validate_auction_params,
    )
    from .....ssl_mitm_proxy.runner import default_mitm_proxy_url

    jid = (body.progress_job_id or "").strip() or None
    if jid and not _LISTING_JOB_ID_RE.fullmatch(jid):
        raise HTTPException(status_code=400, detail="invalid progress_job_id")

    account_id = mercari_id_from_account_key(body.account_key)
    if account_id is None:
        raise HTTPException(status_code=400, detail="无效的 account_key")

    try:
        proxy: Optional[str] = None
        if body.use_mitm_proxy:
            proxy = default_mitm_proxy_url()  # 不接受调用方指定代理：会把账号登录态送到外部

        mgr = get_web_drive_manager()
        platform = _account_platform(account_id)

        # 雅虎账号 + 拍卖 = ヤフオク!；分类是映射表里的单个 ID，不是点选路径
        is_yahoo_auction = platform == "yahoo" and (body.sale_type or "").strip() == "auction"
        auction_cid = (
            _get_auction_category_id(body.category_mapping_id) if is_yahoo_auction else ""
        )
        if is_yahoo_auction:
            # 浏览器动作之前就能判定的错误直接 400（任务队列据此判「确未挂牌」、立即释放预扣减）
            validate_auction_params(
                category_id=auction_cid,
                start_price=body.price,
                buyout_price=body.buyout_price,
                ship_method=body.auction_ship_method,
            )

        # 从 DB 查询该商品类型在当前平台的分类点选路径
        cat_pos = [] if is_yahoo_auction else _get_category_positions(body.category_mapping_id, platform)

        async def _run_yahoo() -> Dict[str, Any]:
            """雅虎出品：分类按映射表里的位置数组逐级点选；送料負担/販売形式 雅虎没有，忽略。"""
            if not cat_pos:
                raise HTTPException(
                    status_code=400,
                    detail="该商品类型未配置雅虎分类位置，请到「系统管理 → 商品类型映射」补充后再出品",
                )
            return await _do_post_yahoo(
                mgr,
                body.account_key,
                name=body.name,
                description=body.description,
                image_urls=body.image_urls,
                watermark=body.watermark,
                dedicated_for=body.dedicated_for,
                mgmt_inventory_id=body.mgmt_inventory_id,
                listing_qty=body.listing_qty,
                category_positions=cat_pos,
                status=body.status,
                shipping_method=body.shipping_method,
                price=body.price,
                shipping_days=body.shipping_days,
                shipping_from_area_id=body.shipping_from_area_id,
                progress_job_id=jid,
            )

        async def _run_mercari() -> Dict[str, Any]:
            return await _do_post(
                mgr,
                body.account_key,
                name=body.name,
                description=body.description,
                image_urls=body.image_urls,
                watermark=body.watermark,
                dedicated_for=body.dedicated_for,
                mgmt_inventory_id=body.mgmt_inventory_id,
                listing_qty=body.listing_qty,
                category_positions=cat_pos,
                status=body.status,
                shipping_payer=body.shipping_payer,
                shipping_method=body.shipping_method,
                sale_type=body.sale_type,
                auction_duration=body.auction_duration,
                price=body.price,
                shipping_days=body.shipping_days,
                shipping_from_area_id=body.shipping_from_area_id,
                proxy_server=proxy,
                progress_job_id=jid,
            )

        async def _run_yahoo_auction() -> Dict[str, Any]:
            return await _do_post_yahoo_auction(
                mgr,
                body.account_key,
                category_id=auction_cid,
                name=body.name,
                description=body.description,
                image_urls=body.image_urls,
                status=body.status,
                shipping_payer=body.shipping_payer,
                ship_method=body.auction_ship_method,
                shipping_days=body.shipping_days,
                shipping_from_area_id=body.shipping_from_area_id,
                start_price=body.price,
                buyout_price=body.buyout_price,
                auction_days=body.auction_days,
                auction_end_hour=body.auction_end_hour,
                watermark=body.watermark,
                dedicated_for=body.dedicated_for,
                mgmt_inventory_id=body.mgmt_inventory_id,
                listing_qty=body.listing_qty,
                progress_job_id=jid,
            )

        if is_yahoo_auction:
            _run = _run_yahoo_auction
        else:
            _run = _run_yahoo if platform == "yahoo" else _run_mercari

        # 出品锁（按平台各一把）：手动入口冲突即 409；后台补挂 / 任务队列排队等待
        label = "自动出品（售出补挂）进行中" if background_caller else "其他用户正在出品"
        wait = background_caller if wait_for_lock is None else bool(wait_for_lock)

        async def _locked_run() -> Dict[str, Any]:
            async with hold_listing_lock(label, wait=wait, platform=platform):
                return await _run()

        if background_caller:
            # 自动补挂已在该账号同步队列槽内（auto_relist 内联调用），不可再入队（自我死锁）；
            # 锁序为「账号队列 → 出品锁」，由外层同步任务持有队列。
            data = await _locked_run()
        else:
            # 手动出品：先进该账号串行队列，再取全局出品锁——锁序与 auto_relist 一致
            #（账号队列 → 出品锁），既与同账号同步/待办互斥（避免共享 MITM 截获串扰），又不会死锁。
            data = await run_mercari_serial_async(
                queue_key_for_mercari_account(account_id),
                _locked_run,
            )
        return {"success": True, "data": data}
    except HTTPException:
        raise
    except ListingBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("post_to_market 异常")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if jid:
            clear_listing_progress(jid)
