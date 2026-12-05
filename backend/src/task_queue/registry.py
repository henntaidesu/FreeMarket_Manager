# -*- coding: utf-8 -*-
"""任务类型注册表：``task_type`` → 处理器 / 展示名 / 去重键 / 标题。

处理器一律**懒加载**（在 ``resolve`` 里 import），避免 ``task_queue`` 与各业务模块循环依赖。
每个处理器签名统一为 ``async def handler(task: dict) -> Any``，``task['payload']`` 为入参 dict，
返回值即写入 ``task_queue.result`` 的内容（相当于原 HTTP 响应的 ``data``）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

# ──────────────── task_type 常量 ──────────────── #

INVENTORY_LISTING = "inventory.listing"
ORDERS_REFRESH_ONE = "orders.refresh_one"
ORDERS_FETCH_ITEM_DETAIL = "orders.fetch_item_detail"
ORDERS_SYNC_NEW_DATA = "orders.sync_new_data"
ORDERS_BATCH_REFRESH = "orders.batch_refresh"
ON_SALE_SYNC = "on_sale.sync"
PURCHASES_SYNC = "purchases.sync"
PURCHASES_REFRESH_ONE = "purchases.refresh_one"
ON_SALE_FULL_UPDATE = "on_sale.full_update"
ON_SALE_REVISE = "on_sale.revise"
ON_SALE_DELIST = "on_sale.delist"
ON_SALE_SUSPEND = "on_sale.suspend"
ON_SALE_RESUME = "on_sale.resume"
TODOS_BULK_REVIEW = "todos.bulk_review"
TODOS_BULK_CONFIRM_SHIP = "todos.bulk_confirm_ship"
TODOS_SHIPPING_QR = "todos.shipping_qr"
TODOS_SYNC = "todos.sync"
TODOS_CONFIRM_CANCELLATION = "todos.confirm_cancellation"
TODOS_ACCEPT_CANCELLATION = "todos.accept_cancellation"
TODOS_RETURN_ADDRESS = "todos.return_address"
TODOS_SEND_MESSAGE = "todos.send_message"
TODOS_SEND_REACTION = "todos.send_reaction"
TODOS_CHANGE_SHIPPING = "todos.change_shipping"
TODOS_SHIP_CODE = "todos.ship_code"
ACCOUNT_SYNC_DATA = "account.sync_data"
SYSTEM_SHIPPING_DURATION = "system.shipping_duration"
SYSTEM_BARCODE_HISTORY = "system.barcode_history"
SYSTEM_PROFILE_HIDE = "system.profile_hide"
SYSTEM_DELIVERY_GEO = "system.delivery_geo"

# ──────────────── 执行通道 ──────────────── #
#
# 每个通道一个 worker，通道内严格串行、通道之间并行。通道在**入队时**定下并落库
# （``task_queue.lane``，口径见 ``lanes.resolve_lane``）。
#
# **浏览器自动化按平台分两条通道**：煤炉一条、雅虎一条。同一平台内即便账号不同也不能并发——
# 煤炉的 MITM 抓包按接口写成全局唯一的 latest 文件（``shipping/get_info``、交易留言、待办、
# 请求头等，URL 里不带账号），两个煤炉账号同时跑会互相读到对方的响应。雅虎侧不读任何 MITM 抓包
# 文件（MITM 只解析煤炉域名），所以能与煤炉并行。
# 不指定账号的「全部账号」任务（会同时处理两个平台）落**煤炉通道**：它的煤炉部分必须与其它煤炉任务
# 串行；雅虎部分与雅虎通道并发时，按账号的浏览器串行队列（``run_mercari_serial_async``）与
# 全局 ``sync_lock`` 仍各自把关——与自动获取循环和任务并发跑的现状同一口径。
# 完全不碰浏览器的任务另开通道。新任务类型默认按平台走浏览器通道——放错到独立通道的代价是串号，
# 放错到浏览器通道只是慢一点。

LANE_MERCARI = "mercari"
LANE_YAHOO = "yahoo"
#: 直连承运公司公开查询页（纯 requests），与浏览器无关
LANE_DELIVERY = "delivery"
#: 本地 CPU 活（图片解码识别），不联网
LANE_LOCAL = "local"
LANES = (LANE_MERCARI, LANE_YAHOO, LANE_DELIVERY, LANE_LOCAL)
LANE_LABELS = {
    LANE_MERCARI: "煤炉",
    LANE_YAHOO: "雅虎",
    LANE_DELIVERY: "派送查询",
    LANE_LOCAL: "本地计算",
}
#: 平台 → 浏览器通道
PLATFORM_LANES = {"mercari": LANE_MERCARI, "yahoo": LANE_YAHOO}


@dataclass(frozen=True)
class TaskSpec:
    task_type: str
    label_zh: str
    #: payload → 语义去重键；返回 None 表示该类型不做语义去重
    dedup_key: Callable[[Dict[str, Any]], Optional[str]]
    #: payload → 任务列表里展示的标题
    title: Callable[[Dict[str, Any]], str]
    #: 固定通道（不碰浏览器的任务）；None = 按任务操作的平台落煤炉 / 雅虎通道
    lane: Optional[str] = None
    #: 该类型只属一个平台（如一键好评只做煤炉）；None = 从 payload 推平台
    platform: Optional[str] = None


def _account_scope(payload: Dict[str, Any]) -> str:
    aid = payload.get("account_id")
    return str(aid) if aid is not None else "all"


def _shipping_duration_scope(payload: Dict[str, Any]) -> str:
    """「一键修改发货时效」标题：目标时效 + 范围。时效名从批量模块取，避免第二份对照表。"""
    from ..bulk_shipping_duration import TARGET_NAMES

    target = str(payload.get("target") or "").strip()
    name = TARGET_NAMES.get(target, target or "?")
    scope = []
    plat = str(payload.get("platform") or "").strip()
    if plat:
        scope.append("煤炉" if plat == "mercari" else "雅虎")
    if payload.get("account_id") is not None:
        scope.append(f"账号#{payload['account_id']}")
    return f"{name}（{'、'.join(scope) if scope else '全部账号'}）"


_SPECS: Dict[str, TaskSpec] = {
    INVENTORY_LISTING: TaskSpec(
        task_type=INVENTORY_LISTING,
        label_zh="出品",
        # 出品不做语义去重：同一商品可上架为 N 时本就允许排 N 条，
        # 由「可上架预扣减」(reservations) 把关，见 reservations.py
        dedup_key=lambda p: None,
        title=lambda p: f"出品：{p.get('name') or '(无标题)'}（¥{p.get('price') or 0}）",
    ),
    ORDERS_REFRESH_ONE: TaskSpec(
        task_type=ORDERS_REFRESH_ONE,
        label_zh="刷新订单",
        dedup_key=lambda p: f"{ORDERS_REFRESH_ONE}:{p.get('order_no')}",
        title=lambda p: f"刷新订单：{p.get('order_no') or ''}",
    ),
    ORDERS_FETCH_ITEM_DETAIL: TaskSpec(
        task_type=ORDERS_FETCH_ITEM_DETAIL,
        label_zh="获取商品说明",
        dedup_key=lambda p: f"{ORDERS_FETCH_ITEM_DETAIL}:{p.get('order_no')}",
        title=lambda p: f"获取商品说明（匹配库存）：{p.get('order_no') or ''}",
    ),
    ORDERS_SYNC_NEW_DATA: TaskSpec(
        task_type=ORDERS_SYNC_NEW_DATA,
        label_zh="更新列表",
        dedup_key=lambda p: ORDERS_SYNC_NEW_DATA,
        title=lambda p: "订单更新列表（全部启用账号）",
    ),
    ORDERS_BATCH_REFRESH: TaskSpec(
        task_type=ORDERS_BATCH_REFRESH,
        label_zh="更新状态",
        dedup_key=lambda p: ORDERS_BATCH_REFRESH,
        title=lambda p: "订单更新状态（批量刷新）",
    ),
    ON_SALE_SYNC: TaskSpec(
        task_type=ON_SALE_SYNC,
        label_zh="在售同步",
        dedup_key=lambda p: f"{ON_SALE_SYNC}:{_account_scope(p)}",
        title=lambda p: (
            "在售同步数据"
            + (f"（账号#{p['account_id']}）" if p.get("account_id") is not None else "（全部启用账号）")
        ),
    ),
    PURCHASES_SYNC: TaskSpec(
        task_type=PURCHASES_SYNC,
        label_zh="购入同步",
        dedup_key=lambda p: f"{PURCHASES_SYNC}:{_account_scope(p)}",
        title=lambda p: (
            "购入商品同步"
            + (f"（账号#{p['account_id']}）" if p.get("account_id") is not None else "（全部启用账号）")
        ),
    ),
    PURCHASES_REFRESH_ONE: TaskSpec(
        task_type=PURCHASES_REFRESH_ONE,
        label_zh="刷新购入详情",
        dedup_key=lambda p: f"{PURCHASES_REFRESH_ONE}:{p.get('item_id')}",
        title=lambda p: f"刷新购入详情：{p.get('item_id') or ''}",
    ),
    ON_SALE_FULL_UPDATE: TaskSpec(
        task_type=ON_SALE_FULL_UPDATE,
        label_zh="全量更新",
        dedup_key=lambda p: f"{ON_SALE_FULL_UPDATE}:{_account_scope(p)}",
        title=lambda p: (
            "在售全量更新"
            + (f"（账号#{p['account_id']}）" if p.get("account_id") is not None else "（全部启用账号）")
        ),
    ),
    ON_SALE_REVISE: TaskSpec(
        task_type=ON_SALE_REVISE,
        label_zh="修改在售商品",
        dedup_key=lambda p: f"{ON_SALE_REVISE}:{p.get('item_id')}",
        title=lambda p: f"修改在售商品：{p.get('item_id') or ''}",
    ),
    ON_SALE_DELIST: TaskSpec(
        task_type=ON_SALE_DELIST,
        label_zh="下架",
        # 同一商品同时只允许排一条下架，避免重复打开编辑页删除
        dedup_key=lambda p: f"{ON_SALE_DELIST}:{p.get('item_id')}",
        title=lambda p: f"下架在售商品：{p.get('item_id') or ''}",
    ),
    ON_SALE_SUSPEND: TaskSpec(
        task_type=ON_SALE_SUSPEND,
        label_zh="暂停出售",
        # 同一商品同时只允许排一条暂停，避免重复打开编辑页操作
        dedup_key=lambda p: f"{ON_SALE_SUSPEND}:{p.get('item_id')}",
        title=lambda p: f"暂停出售：{p.get('item_id') or ''}",
    ),
    ON_SALE_RESUME: TaskSpec(
        task_type=ON_SALE_RESUME,
        label_zh="恢复出售",
        # 同一商品同时只允许排一条恢复，避免重复打开编辑页操作
        dedup_key=lambda p: f"{ON_SALE_RESUME}:{p.get('item_id')}",
        title=lambda p: f"恢复出售：{p.get('item_id') or ''}",
    ),
    TODOS_BULK_REVIEW: TaskSpec(
        task_type=TODOS_BULK_REVIEW,
        label_zh="一键好评",
        dedup_key=lambda p: TODOS_BULK_REVIEW,
        title=lambda p: "待办一键好评（全部启用账号）",
        platform="mercari",
    ),
    TODOS_SYNC: TaskSpec(
        task_type=TODOS_SYNC,
        label_zh="待办同步",
        dedup_key=lambda p: TODOS_SYNC,
        title=lambda p: "待办从煤炉同步（全部启用账号）",
    ),
    TODOS_SHIPPING_QR: TaskSpec(
        task_type=TODOS_SHIPPING_QR,
        label_zh="发货扫码",
        # 同一笔待办同时只允许一次扫码在跑，避免重复喂图把煤炉流程搞乱
        dedup_key=lambda p: f"{TODOS_SHIPPING_QR}:{p.get('todo_id')}",
        title=lambda p: f"发货扫码：{p.get('order_no') or ('待办#' + str(p.get('todo_id')))}",
    ),
    TODOS_CONFIRM_CANCELLATION: TaskSpec(
        task_type=TODOS_CONFIRM_CANCELLATION,
        label_zh="确认签收",
        # 同一笔待办同时只允许排一条：这是不可逆的「完成取消」，重复排队等于重复点击
        dedup_key=lambda p: f"{TODOS_CONFIRM_CANCELLATION}:{p.get('todo_id')}",
        title=lambda p: "确认签收退回商品："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_ACCEPT_CANCELLATION: TaskSpec(
        task_type=TODOS_ACCEPT_CANCELLATION,
        label_zh="回复退货申请",
        # 同一笔待办同时只允许排一条：同意 / 拒绝都不可撤回，重复排队等于重复点击
        dedup_key=lambda p: f"{TODOS_ACCEPT_CANCELLATION}:{p.get('todo_id')}",
        title=lambda p: (
            "拒绝退货申请：" if str(p.get("decision") or "") == "decline" else "确认退货（同意退货申请）："
        )
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_RETURN_ADDRESS: TaskSpec(
        task_type=TODOS_RETURN_ADDRESS,
        label_zh="填写返品先住所",
        # 同一笔待办同时只允许排一条：返品くん 提交后不能改地址，重复排队等于重复提交
        dedup_key=lambda p: f"{TODOS_RETURN_ADDRESS}:{p.get('todo_id')}",
        title=lambda p: "填写返品先住所："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_SEND_MESSAGE: TaskSpec(
        task_type=TODOS_SEND_MESSAGE,
        label_zh="发送回复",
        # 同一笔待办同时只允许排一条：消息发出去就收不回来，重复排队等于重复发给买家
        dedup_key=lambda p: f"{TODOS_SEND_MESSAGE}:{p.get('todo_id')}",
        title=lambda p: "发送回复："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_SEND_REACTION: TaskSpec(
        task_type=TODOS_SEND_REACTION,
        label_zh="发送反应表情",
        # 同一笔待办同时只允许排一条，而且这条去重是**正确性**要求不只是防重复点击：
        # reaction_index 数的是「买家消息里尚无反应的第 N 条」，前一条排队中的反应一旦落地
        # 就会把后一条的下标整体前移，点到别的消息上去。
        dedup_key=lambda p: f"{TODOS_SEND_REACTION}:{p.get('todo_id')}",
        title=lambda p: f"发送反应表情（{p.get('reaction') or ''}）："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_CHANGE_SHIPPING: TaskSpec(
        task_type=TODOS_CHANGE_SHIPPING,
        label_zh="更改发送",
        # 同一笔待办同时只允许排一条：煤炉这一步会作废已发行的发货码，重复排队等于作废两次
        dedup_key=lambda p: f"{TODOS_CHANGE_SHIPPING}:{p.get('todo_id')}",
        title=lambda p: "更改发送（"
        + (str(p.get("location") or "") or " / ".join(
            x for x in (str(p.get("class_text") or ""), str(p.get("facility") or "")) if x
        ))
        + "）："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_SHIP_CODE: TaskSpec(
        task_type=TODOS_SHIP_CODE,
        label_zh="发货出码",
        # 同一笔待办同时只允许排一条：发行配送コード不可撤回，重复排队等于重复发行
        dedup_key=lambda p: f"{TODOS_SHIP_CODE}:{p.get('todo_id')}",
        title=lambda p: "发货出码（"
        + " / ".join(x for x in (str(p.get("class_text") or ""), str(p.get("facility") or "")) if x)
        + "）："
        + (str(p.get("item_id") or "").strip() or f"待办#{p.get('todo_id')}"),
    ),
    TODOS_BULK_CONFIRM_SHIP: TaskSpec(
        task_type=TODOS_BULK_CONFIRM_SHIP,
        label_zh="一键发送",
        dedup_key=lambda p: TODOS_BULK_CONFIRM_SHIP,
        title=lambda p: "待办已打包一键发送（全部账号）",
    ),
    ACCOUNT_SYNC_DATA: TaskSpec(
        task_type=ACCOUNT_SYNC_DATA,
        label_zh="账号同步数据",
        # 按账号去重：同一账号同时只排一条，不同账号可各排一条（worker 仍串行执行）
        dedup_key=lambda p: f"{ACCOUNT_SYNC_DATA}:{_account_scope(p)}",
        title=lambda p: "账号同步数据："
        + (str(p.get("account_name") or "").strip() or f"账号#{p.get('account_id')}"),
    ),
    SYSTEM_SHIPPING_DURATION: TaskSpec(
        task_type=SYSTEM_SHIPPING_DURATION,
        label_zh="一键修改发货时效",
        # 改的是同一批在售商品，同时只允许排一条（重试也走这条去重位）
        dedup_key=lambda p: SYSTEM_SHIPPING_DURATION,
        title=lambda p: "一键修改发货时效：" + _shipping_duration_scope(p),
    ),
    SYSTEM_BARCODE_HISTORY: TaskSpec(
        task_type=SYSTEM_BARCODE_HISTORY,
        label_zh="条码识别（历史数据）",
        # 识别与合并改的是同一批库存，同时只允许排一条
        dedup_key=lambda p: SYSTEM_BARCODE_HISTORY,
        title=lambda p: "条码识别：识别历史商品图片中的条码并合并同条码商品",
        lane=LANE_LOCAL,
    ),
    SYSTEM_PROFILE_HIDE: TaskSpec(
        task_type=SYSTEM_PROFILE_HIDE,
        label_zh="确认后隐藏商品",
        # 候选集是同一批订单，同时只允许排一条；自动循环靠这条去重位避免重复续排
        dedup_key=lambda p: SYSTEM_PROFILE_HIDE,
        title=lambda p: "确认后隐藏商品：已完成满 24 小时的商品设为プロフィールから非表示",
        platform="mercari",
    ),
    SYSTEM_DELIVERY_GEO: TaskSpec(
        task_type=SYSTEM_DELIVERY_GEO,
        label_zh="派送数据收集",
        # 候选集是同一批运单号，同时只排一条；后台循环靠这条去重位避免重复排队
        dedup_key=lambda p: SYSTEM_DELIVERY_GEO,
        title=lambda p: "派送数据收集：查询已完成订单的配送履历与派送局（热点地图）",
        lane=LANE_DELIVERY,
    ),
}


def get_spec(task_type: str) -> Optional[TaskSpec]:
    return _SPECS.get(str(task_type or "").strip())


def known_types() -> Dict[str, str]:
    """``{task_type: 中文名}``，供前端筛选下拉。"""
    return {k: v.label_zh for k, v in _SPECS.items()}


def resolve_handler(task_type: str) -> Callable:
    """懒加载并返回处理器 ``async def handler(task: dict)``。未注册则抛 KeyError。"""
    tt = str(task_type or "").strip()
    if tt == INVENTORY_LISTING:
        from .handlers.listing import handle_listing
        return handle_listing
    if tt == ORDERS_REFRESH_ONE:
        from .handlers.orders import handle_refresh_one
        return handle_refresh_one
    if tt == ORDERS_FETCH_ITEM_DETAIL:
        from .handlers.orders import handle_fetch_item_detail
        return handle_fetch_item_detail
    if tt == ORDERS_SYNC_NEW_DATA:
        from .handlers.orders import handle_sync_new_data
        return handle_sync_new_data
    if tt == ORDERS_BATCH_REFRESH:
        from .handlers.orders import handle_batch_refresh
        return handle_batch_refresh
    if tt == ON_SALE_SYNC:
        from .handlers.on_sale import handle_sync
        return handle_sync
    if tt == ON_SALE_FULL_UPDATE:
        from .handlers.on_sale import handle_full_update
        return handle_full_update
    if tt == PURCHASES_SYNC:
        from .handlers.purchases import handle_sync as handle_purchases_sync
        return handle_purchases_sync
    if tt == PURCHASES_REFRESH_ONE:
        from .handlers.purchases import handle_refresh_one as handle_purchases_refresh_one
        return handle_purchases_refresh_one
    if tt == ON_SALE_REVISE:
        from .handlers.on_sale import handle_revise
        return handle_revise
    if tt == ON_SALE_DELIST:
        from .handlers.on_sale import handle_delist
        return handle_delist
    if tt == ON_SALE_SUSPEND:
        from .handlers.on_sale import handle_suspend
        return handle_suspend
    if tt == ON_SALE_RESUME:
        from .handlers.on_sale import handle_resume
        return handle_resume
    if tt == TODOS_BULK_REVIEW:
        from .handlers.todos import handle_bulk_review
        return handle_bulk_review
    if tt == TODOS_BULK_CONFIRM_SHIP:
        from .handlers.todos import handle_bulk_confirm_ship
        return handle_bulk_confirm_ship
    if tt == TODOS_SHIPPING_QR:
        from .handlers.todos import handle_shipping_qr
        return handle_shipping_qr
    if tt == TODOS_SYNC:
        from .handlers.todos import handle_sync
        return handle_sync
    if tt == TODOS_CONFIRM_CANCELLATION:
        from .handlers.todos import handle_confirm_cancellation
        return handle_confirm_cancellation
    if tt == TODOS_ACCEPT_CANCELLATION:
        from .handlers.todos import handle_accept_cancellation
        return handle_accept_cancellation
    if tt == TODOS_RETURN_ADDRESS:
        from .handlers.todos import handle_return_address
        return handle_return_address
    if tt == TODOS_SEND_MESSAGE:
        from .handlers.todos import handle_send_message
        return handle_send_message
    if tt == TODOS_SEND_REACTION:
        from .handlers.todos import handle_send_reaction
        return handle_send_reaction
    if tt == TODOS_CHANGE_SHIPPING:
        from .handlers.todos_change_shipping import handle_change_shipping
        return handle_change_shipping
    if tt == TODOS_SHIP_CODE:
        from .handlers.todos_ship_code import handle_ship_code
        return handle_ship_code
    if tt == ACCOUNT_SYNC_DATA:
        from .handlers.account import handle_sync_account_data
        return handle_sync_account_data
    if tt == SYSTEM_SHIPPING_DURATION:
        from .handlers.shipping_duration import handle_shipping_duration
        return handle_shipping_duration
    if tt == SYSTEM_BARCODE_HISTORY:
        from .handlers.barcode_history import handle_barcode_history
        return handle_barcode_history
    if tt == SYSTEM_PROFILE_HIDE:
        from .handlers.profile_hide import handle_profile_hide
        return handle_profile_hide
    if tt == SYSTEM_DELIVERY_GEO:
        from .handlers.delivery_geo import handle_delivery_geo
        return handle_delivery_geo
    raise KeyError(f"未注册的任务类型：{task_type}")
