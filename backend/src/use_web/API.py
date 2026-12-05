# -*- coding: utf-8 -*-
"""
use_web V2 API 聚合模块（按前端页面归类）

层级蓝图注册：
- 从 src/API.py 接收前缀 /mercariV2/src
- 向下传递给各资源模块，添加 /use_web/<page> 路径段
- 完整 URL 格式: /mercariV2/src/use_web/<page>/<endpoint>

页面归类：
- login           前端 /login 页（含启动种子管理员事件）
- inventory       前端 /inventory 页（含 ocr/scan 辅助识别）
- orders          前端 /orders 页
- on_sale_items   前端 /on-sale-items 页
- purchases       前端 /system/purchases 页（购入商品，系统管理二级）
- transactions    前端 /transactions 页
- mercari_accounts  前端 /shop-accounts 页（店铺账号）
- product_type_category_mappings  前端 /product-type-category-mappings 页
- system          前端 /system 页（一级 + 二级：cost_records/cost_expenses/warehouses/categories）
- web_drive       跨页面共享的浏览器自动化基础设施
- store           对外商城（独立前端 /store）；唯一一组公开的业务数据端点
"""

from fastapi import APIRouter, Depends

from ..auth import require_auth
from ..page_access import require_page

from .login.API import router as login_router
from .sso.API import router as sso_router
from .dashboard.API import router as dashboard_router
from .system.API import router as system_router
from .system.API import public_router as system_public_router
from .product_types.API import router as product_types_router
from .web_drive.API import router as web_drive_router
from .on_sale_items.API import router as on_sale_items_router
from .purchases.API import router as purchases_router
from .orders.API import router as orders_router
from .region_analysis.API import router as region_analysis_router
from .inventory.API import router as inventory_router
from .inventory.API import public_router as inventory_public_router
from .inventory.API import series_router as inventory_series_router
from .shop_accounts.API import router as shop_accounts_router
from .todos.API import router as todos_router
from .tasks.API import router as tasks_router
from .notifications.API import router as notifications_router
from .memos.API import router as memos_router
from .calendar.API import router as calendar_router
from .talk_scripts.API import router as talk_scripts_router
from .title_keywords.API import router as title_keywords_router
from .gotion.API import router as gotion_router
from .mercari_image.API import public_router as mercari_image_public_router
from .store.API import public_router as store_public_router

router = APIRouter(prefix="/use_web")

# ============ 公开端点（无需认证） ============
# 登录页：login 端点 + 启动种子事件（自带失败锁定，见 login_handler）
router.include_router(login_router, prefix="/login", tags=["login"])
# 门户单点登录（登录页的「门户登录」按钮）。本系统没开时除 /status 外一律 404，见 sso/API.py
router.include_router(sso_router, prefix="/sso", tags=["sso"])

# 两个图片端点是公开的（前端 <img> 直接用 URL 访问，带不了 Bearer 头），但它们都会让
# 服务端干重活：缩略图要解码+落盘，代理要发外网请求+落盘。服务绑 0.0.0.0、CORS 为 *，
# 未认证即可触发。缓存体积已有 maintenance.py 兜底，CPU / 外网带宽 / 磁盘 IO 没有——
# 所以这两条（也只有这两条）挂按 IP 的令牌桶限速。PUBLIC_RATE_LIMIT=0 可关。
# 限速改在**处理器内部**调用，而不是挂成路由依赖：依赖跑在处理器之前，无从知道这次是
# 命中缓存还是要真的生成/下载。命中缓存只是回传一个已经躺在 /imges 路由下（无认证、
# 无限速就能直接取）的小文件，对它计费挡不住任何东西，却会让库存卡片视图这种一屏 30 张图
# 的自家页面被判成滥用（429 破图）。见两个处理器里 check_public_rate_limit 的落点。
# 库存公开缩略图
router.include_router(inventory_public_router, prefix="/inventory", tags=["inventory-public"])
# 煤炉图片代理（跨页面共享，前端 <img> 直接通过 URL 访问，无需 token）
router.include_router(mercari_image_public_router, tags=["mercari-image"])

# 对外商城（独立前端挂在 /store）：整组只读端点，面向未登录访客。
# 返回字段是白名单挑出来的，不是库存行原样外发——条码/SKU/货架/归属人/内部备注都不在其中，
# 见 store/units/store_query.py 模块注释。每个处理器自己调 check_public_rate_limit。
router.include_router(store_public_router, prefix="/store", tags=["store-public"])

# 网页自签证书下载（公钥证书，非机密；手机浏览器直接打开才能安装）
router.include_router(system_public_router, prefix="/system", tags=["system-public"])

# ============ 需要认证的端点 ============
_AUTH = [Depends(require_auth)]


def _page(*pages, reads_open=False):
    """登录 + 系统角色页面权限：用户拥有其中任一页面即放行（口径见 src/page_access.py）。

    列的是「哪些页面会调用这组接口」——订单页要读库存、待办页要写订单出库，漏一个那页就 403。
    只挂 ``_AUTH`` 的几组是全站共用的基础设施（任务队列、浏览器自动化、系统配置读取等），
    不按页面拦。
    """
    return [Depends(require_auth), Depends(require_page(*pages, reads_open=reads_open))]


# 控制台：整页 KPI / 趋势 / 待处理 / 库存健康度 / 平台对比的一次性聚合
# 地区分析页也读这组的地图边界（/dashboard/geo-boundary）
router.include_router(
    dashboard_router, prefix="/dashboard", tags=["dashboard"], dependencies=_page("dashboard", "region-analysis"),
)
# 地区分析：围绕购入热点地图的销售 / 配送时效 / 商品偏好 / 趋势
router.include_router(
    region_analysis_router, prefix="/region-analysis", tags=["region-analysis"],
    dependencies=_page("region-analysis"),
)
# 系统管理（含二级页面；各二级页面的页面权限在 system/API.py 里逐组挂）
router.include_router(system_router, prefix="/system", tags=["system"], dependencies=_AUTH)
router.include_router(product_types_router, prefix="/product-types", tags=["product-types"], dependencies=_AUTH)
router.include_router(web_drive_router, prefix="/web-drive", tags=["web-drive"], dependencies=_AUTH)
router.include_router(
    on_sale_items_router, prefix="/on-sale-items", tags=["on-sale-items"],
    dependencies=_page("on-sale-items", "inventory", "system/inventory-history"),
)
router.include_router(
    purchases_router, prefix="/purchases", tags=["purchases"],
    dependencies=_page("system/purchases", "system/purchase-settlement"),
)
router.include_router(orders_router, prefix="/orders", tags=["orders"], dependencies=_page("orders", "todos"))
# 商品系列：须在 inventory_router 之前挂，否则 GET /inventory/series 会被 /{pid} 吃掉
router.include_router(
    inventory_series_router, prefix="/inventory/series", tags=["inventory-series"],
    dependencies=_page("inventory", "system/series", "system/inventory-history"),
)
router.include_router(
    inventory_router, prefix="/inventory", tags=["inventory"],
    dependencies=_page(
        "inventory", "on-sale-items", "orders", "system/inbound-shipments", "system/inventory-history",
    ),
)
# 店铺账号：账号下拉全站都要读，只有店铺账号页能改（含 Cookie / 请求头）
router.include_router(
    shop_accounts_router, prefix="/shop-accounts", tags=["shop-accounts"],
    dependencies=_page("shop-accounts", reads_open=True),
)
router.include_router(todos_router, prefix="/todos", tags=["todos"], dependencies=_page("todos"))
# 任务队列：出品/同步/改价等重型操作的统一提交入口与状态查询（各页面都会提交任务）
router.include_router(tasks_router, prefix="/tasks", tags=["tasks"], dependencies=_AUTH)
# 待办页也列降价请求，并在页内打开同一个处理弹窗（见 todos/units/todos_price_offers.py）
router.include_router(notifications_router, prefix="/notifications", tags=["notifications"], dependencies=_page("notifications", "todos"))
router.include_router(memos_router, prefix="/memos", tags=["memos"], dependencies=_page("system/memos"))
# 日历：全员共享的一份事项表（前端 /system/calendar）
router.include_router(calendar_router, prefix="/calendar", tags=["calendar"], dependencies=_page("system/calendar"))
router.include_router(talk_scripts_router, prefix="/talk-scripts", tags=["talk-scripts"], dependencies=_page("system/talk-scripts"))
# 出品标题关联词：配置页之外，库存表单的出品标题输入框也读它
router.include_router(title_keywords_router, prefix="/title-keywords", tags=["title-keywords"], dependencies=_page("system/title-keywords", "inventory", "system/inventory-history"))
router.include_router(gotion_router, prefix="/gotion", tags=["gotion"], dependencies=_AUTH)
