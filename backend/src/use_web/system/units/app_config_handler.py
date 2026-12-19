# -*- coding: utf-8 -*-
"""应用配置处理器：出品默认值读写 + 自动出品总开关 + Cookie 注入域名。"""

from typing import Any, Dict, Optional
from urllib.parse import urlparse

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from ....db_manage.models.system.config_entry import ConfigEntryModel

# 系统出品默认值：手动出品表单预填用（发货地/配送/快递费负担/发货天数）
# + 默认出品图片（1=有水印，0=无水印）+ 默认商品描述（出品说明为空时预填）。
# 自动出品（补挂）不读这些默认，只用商品自身保存值。
_K_SHIP_FROM = "listing_defaults_shipping_from_area_id"
_K_SHIP_METHOD = "listing_defaults_shipping_method"
_K_SHIP_PAYER = "listing_defaults_shipping_payer"
_K_SHIP_DAYS = "listing_defaults_shipping_days"
_K_WATERMARK = "listing_defaults_watermark"
_K_DESCRIPTION = "listing_defaults_description"
# 煤炉单账号同时在售上限：库存页出品时据此提示「账号已满」（雅虎固定 100，不在此配置）
_K_MERCARI_LISTING_LIMIT = "listing_mercari_account_limit"
_DEFAULT_MERCARI_LISTING_LIMIT = 150

_ALLOWED_METHODS = frozenset({"undecided", "rakuraku", "yuuyu", "tanome", "regular_mail"})
_ALLOWED_PAYERS = frozenset({"seller", "buyer"})
_ALLOWED_DAYS = frozenset({"1_2_days", "2_3_days", "4_7_days"})


class ListingDefaultsOut(BaseModel):
    """手动出品表单默认值（发货地为煤炉 area id 字符串）+ 默认出品图片。"""

    shipping_from_area_id: Optional[str] = None
    shipping_method: Optional[str] = None
    shipping_payer: Optional[str] = None
    shipping_days: Optional[str] = None
    # 默认出品图片：1=有水印，0=无水印
    watermark: int = 1
    # 默认商品描述（日文出品说明，与库存表单同为 900 字上限）
    description: Optional[str] = None
    # 煤炉单账号同时在售上限
    mercari_listing_limit: int = _DEFAULT_MERCARI_LISTING_LIMIT


class ListingDefaultsUpdate(BaseModel):
    shipping_from_area_id: Optional[str] = Field(default=None, max_length=8)
    shipping_method: Optional[str] = None
    shipping_payer: Optional[str] = None
    shipping_days: Optional[str] = None
    watermark: Optional[int] = None
    description: Optional[str] = Field(default=None, max_length=900)
    # None = 恢复默认 150
    mercari_listing_limit: Optional[int] = Field(default=None, ge=1, le=10000)

    @field_validator("shipping_from_area_id", mode="before")
    @classmethod
    def strip_area(cls, v: Any) -> Any:
        if v is None:
            return None
        s = str(v).strip()
        return s if s else None

    @field_validator(
        "shipping_method", "shipping_payer", "shipping_days",
        mode="before",
    )
    @classmethod
    def strip_opt(cls, v: Any) -> Any:
        if v is None:
            return None
        s = str(v).strip()
        return s if s else None

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, v: Any) -> Any:
        # 只去首尾空白，正文里的换行原样保留；全空白视为清空
        if v is None:
            return None
        s = str(v).strip()
        return s if s else None


def _read_listing_defaults() -> Dict[str, Any]:
    raw_watermark = ConfigEntryModel.get_value(_K_WATERMARK)
    watermark = 1
    if raw_watermark is not None:
        try:
            watermark = 0 if int(str(raw_watermark).strip()) == 0 else 1
        except ValueError:
            watermark = 1
    limit = _DEFAULT_MERCARI_LISTING_LIMIT
    raw_limit = ConfigEntryModel.get_value(_K_MERCARI_LISTING_LIMIT)
    if raw_limit is not None:
        try:
            limit = max(1, int(str(raw_limit).strip()))
        except ValueError:
            pass
    return {
        "shipping_from_area_id": ConfigEntryModel.get_value(_K_SHIP_FROM),
        "shipping_method": ConfigEntryModel.get_value(_K_SHIP_METHOD),
        "shipping_payer": ConfigEntryModel.get_value(_K_SHIP_PAYER),
        "shipping_days": ConfigEntryModel.get_value(_K_SHIP_DAYS),
        "watermark": watermark,
        "description": ConfigEntryModel.get_value(_K_DESCRIPTION),
        "mercari_listing_limit": limit,
    }


class MgmtCipherModeOut(BaseModel):
    """管理番号暗号编码模式：'binary'（二进制 ◇◆）/ 'base5'（五进制 -=~<>）。"""

    mode: str


class MgmtCipherModeUpdate(BaseModel):
    mode: str


def get_mgmt_cipher_mode():
    from ....use_mercari.mgmt_id_cipher import get_cipher_mode

    return MgmtCipherModeOut(mode=get_cipher_mode())


def put_mgmt_cipher_mode(body: MgmtCipherModeUpdate):
    mode = (body.mode or "").strip().lower()
    if mode not in ("binary", "base5"):
        raise HTTPException(status_code=400, detail=f"无效的 mode: {body.mode}")
    from ....use_mercari.mgmt_id_cipher import MGMT_CIPHER_MODE_KEY

    # base5 为默认：存空即删除该键；binary 显式写入
    ConfigEntryModel.set_value(MGMT_CIPHER_MODE_KEY, "binary" if mode == "binary" else None)
    return MgmtCipherModeOut(mode=mode)


class MgmtImageCodeItem(BaseModel):
    """一个出品图暗码：enabled=有码 / 无码，corner = tl / tr / bl / br。"""

    enabled: bool
    corner: str


class MgmtImageCodeSettings(BaseModel):
    """出品图暗码设置：id = 管理番号码，qty = 件数码。"""

    id: MgmtImageCodeItem
    qty: MgmtImageCodeItem


def get_mgmt_image_code():
    from ....use_mercari.mgmt_image_code_settings import get_settings

    return MgmtImageCodeSettings(**get_settings())


def put_mgmt_image_code(body: MgmtImageCodeSettings):
    from ....use_mercari.mgmt_image_code_settings import save_settings

    try:
        return MgmtImageCodeSettings(**save_settings(body.model_dump()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


# 列表页「商品归属」筛选默认选中当前登录人（隐藏页 /x9 设置）。全局一份，各页单独开关，默认全关 = 显示全部。
_K_OWNER_FILTER_DEFAULT_SELF = "owner_filter_default_self"


class OwnerFilterDefaultSelf(BaseModel):
    orders: bool = False
    inventory: bool = False
    inventory_history: bool = False
    on_sale_items: bool = False


def get_owner_filter_default_self():
    import json

    try:
        data = json.loads(ConfigEntryModel.get_value(_K_OWNER_FILTER_DEFAULT_SELF) or "{}")
    except ValueError:
        data = {}
    return OwnerFilterDefaultSelf(**{k: bool(v) for k, v in data.items() if k in OwnerFilterDefaultSelf.model_fields})


def put_owner_filter_default_self(body: OwnerFilterDefaultSelf):
    import json

    data = body.model_dump()
    ConfigEntryModel.set_value(_K_OWNER_FILTER_DEFAULT_SELF, json.dumps(data) if any(data.values()) else None)
    return body


class BrowserDebugSettings(BaseModel):
    """强制有头调试：开启后所有自动化浏览器一律有头启动（存 [config] 表，修改实时生效）。"""

    force_headed: bool


def get_browser_debug():
    from ....web_drive.core.manager import force_headed_debug_enabled

    return BrowserDebugSettings(force_headed=force_headed_debug_enabled())


def put_browser_debug(body: BrowserDebugSettings):
    from ....web_drive.core.manager import save_force_headed_debug

    return BrowserDebugSettings(force_headed=save_force_headed_debug(body.force_headed))


class ProxyPublicBaseOut(BaseModel):
    """Cookie 注入引导地址的对外基址 + 挂载子路径。

    public_base 空串 = 未配置，前端按「访问主机名 + 代理端口」拼；
    base_path 空串 = 根挂载（代理需要独立域名或端口）。
    """

    public_base: str = ""
    base_path: str = ""


class ProxyPublicBaseUpdate(BaseModel):
    public_base: Optional[str] = Field(default=None, max_length=255)
    base_path: Optional[str] = Field(default=None, max_length=128)


def _normalize_public_base(raw: Optional[str]) -> str:
    """校验并规范化对外基址：只接受 ``http(s)://host[:port]``，不带路径/查询。

    这个值会被前端直接当成 URL 打开（``<base>/__boot?token=...``），存进去什么就跳到哪里。
    宁可在保存时 400，也不要把一个畸形地址留到用户点「Cookie 注入」时才炸——那时错误
    出现在一个新开的空白标签页里，没有任何提示。
    """
    s = (raw or "").strip().rstrip("/")
    if not s:
        return ""
    try:
        u = urlparse(s)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"无效的地址: {raw}") from exc
    if u.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="地址必须以 http:// 或 https:// 开头")
    if not u.netloc:
        raise HTTPException(status_code=400, detail="地址缺少域名")
    if u.path or u.query or u.fragment:
        # 子路径挂载时用户很自然会想把 /mp 填进来，但前缀是后端自己接上的（boot_path()），
        # 填在这里只会变成 /mp/mp/__boot。报错里直接把该填的地方和当前值告诉他。
        from ....mercari_proxy.runner import base_path

        bp = base_path()
        raise HTTPException(
            status_code=400,
            detail=(
                "只填协议和域名（可带端口），不要带路径或参数。子路径请填在下面的"
                f"「挂载子路径」里（当前：{bp or '未设置 = 根挂载'}），后端会自动接在这个基址后面。"
            ),
        )
    return f"{u.scheme}://{u.netloc}"


def get_proxy_public_base():
    from ....mercari_proxy import base_path, proxy_public_base

    return ProxyPublicBaseOut(public_base=proxy_public_base(), base_path=base_path())


def put_proxy_public_base(body: ProxyPublicBaseUpdate):
    from ....db_manage.db_settings import set_setting
    from ....mercari_proxy import base_path, stop_proxy
    from ....mercari_proxy.runner import BASE_PATH_KEY, PUBLIC_BASE_KEY, normalize_base_path

    value = _normalize_public_base(body.public_base)
    new_bp = None
    if body.base_path is not None:
        new_bp = normalize_base_path(body.base_path)
        if new_bp is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "挂载子路径只能是 /mp 这样的路径段（字母数字与 . _ - ~），"
                    "不要带查询串、空格或协议。留空 = 根挂载。"
                ),
            )

    # 两项都校验通过后才落库：否则会出现「域名写进去了、子路径 400」的半套状态，
    # 而用户看到的只是一个报错，不会想到前一项其实已经改了。
    ConfigEntryModel.set_value(PUBLIC_BASE_KEY, value or None)
    if new_bp is not None:
        old_bp = base_path()
        # 存 system.db（bootstrap 存储）而不是业务库：代理在 init_database() 之前就启动
        set_setting(BASE_PATH_KEY, new_bp or None)
        if new_bp != old_bp:
            # BASE_PATH 是启动时下发给 Node 子进程的，改了必须重起才生效。这里只停，
            # 下次「Cookie 注入」按需拉起（inject_cookies 本来就有 is_running 分支）。
            stop_proxy()

    return ProxyPublicBaseOut(public_base=value, base_path=base_path())


def get_listing_defaults():
    return ListingDefaultsOut(**_read_listing_defaults())


def put_listing_defaults(body: ListingDefaultsUpdate):
    data = body.model_dump(exclude_unset=True)

    if "shipping_method" in data:
        v = data["shipping_method"]
        if v is not None and v not in _ALLOWED_METHODS:
            raise HTTPException(status_code=400, detail=f"无效的 shipping_method: {v}")

    if "shipping_payer" in data:
        v = data["shipping_payer"]
        if v is not None and v not in _ALLOWED_PAYERS:
            raise HTTPException(status_code=400, detail=f"无效的 shipping_payer: {v}")

    if "shipping_days" in data:
        v = data["shipping_days"]
        if v is not None and v not in _ALLOWED_DAYS:
            raise HTTPException(status_code=400, detail=f"无效的 shipping_days: {v}")

    if "watermark" in data:
        v = data["watermark"]
        if v is not None and int(v) not in (0, 1):
            raise HTTPException(status_code=400, detail=f"无效的 watermark: {v}")

    if "shipping_from_area_id" in data:
        ConfigEntryModel.set_value(_K_SHIP_FROM, data["shipping_from_area_id"])
    if "shipping_method" in data:
        ConfigEntryModel.set_value(_K_SHIP_METHOD, data["shipping_method"])
    if "shipping_payer" in data:
        ConfigEntryModel.set_value(_K_SHIP_PAYER, data["shipping_payer"])
    if "shipping_days" in data:
        ConfigEntryModel.set_value(_K_SHIP_DAYS, data["shipping_days"])
    if "watermark" in data:
        v = data["watermark"]
        ConfigEntryModel.set_value(
            _K_WATERMARK, None if v is None else str(0 if int(v) == 0 else 1)
        )
    if "description" in data:
        ConfigEntryModel.set_value(_K_DESCRIPTION, data["description"])
    if "mercari_listing_limit" in data:
        v = data["mercari_listing_limit"]
        ConfigEntryModel.set_value(_K_MERCARI_LISTING_LIMIT, None if v is None else str(int(v)))

    return ListingDefaultsOut(**_read_listing_defaults())
