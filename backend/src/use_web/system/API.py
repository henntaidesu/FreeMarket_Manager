# -*- coding: utf-8 -*-
"""系统管理 API 模块（对应前端 /system 页面 + 4 个二级页面）。

层级蓝图注册：
- 从 use_web/API.py 接收前缀 /mercariV2/src/use_web/system
- 完整 URL 示例:
    POST /mercariV2/src/use_web/system/restart
    GET  /mercariV2/src/use_web/system/cost-records
    GET  /mercariV2/src/use_web/system/warehouses

聚合：
- 一级：系统重启 + 用户管理 + 出品默认值 + SSL MITM 代理控制
- 二级：cost_records / cost_expenses / warehouses / categories
"""

from fastapi import APIRouter, Depends

from ...page_access import require_feature, require_page
from .units.system_handler import RestartOut, restart_system



def _cfg(feature):
    """系统配置页按分区的功能权限（原仅管理员的数据库 / 图床 / 单点登录 / 账号管理等也在其中），
    口径见 src/page_access.py。"""
    return [Depends(require_feature(f"system/config:{feature}"))]



def _page(*pages, reads_open=False):
    """页面权限依赖（系统角色），口径见 src/page_access.py。"""
    return [Depends(require_page(*pages, reads_open=reads_open))]


# 隐藏页 /x9 的暗码设置：读取全站都要，改动要有系统配置页（系统配置各分区的写操作见下方 _cfg）
_CONFIG_WRITE = _page("system/config")
from .units.users_handler import (
    list_users,
    list_user_options,
    get_me,
    create_user,
    update_user,
    change_password,
)
from .units.app_config_handler import (
    ListingDefaultsOut,
    get_listing_defaults,
    put_listing_defaults,
    MgmtCipherModeOut,
    get_mgmt_cipher_mode,
    put_mgmt_cipher_mode,
    MgmtImageCodeSettings,
    get_mgmt_image_code,
    put_mgmt_image_code,
    OwnerFilterDefaultSelf,
    get_owner_filter_default_self,
    put_owner_filter_default_self,
    ProxyPublicBaseOut,
    get_proxy_public_base,
    put_proxy_public_base,
    BrowserDebugSettings,
    get_browser_debug,
    put_browser_debug,
)
from .units.portal_sso_handler import (
    PortalSsoConfigOut,
    get_portal_sso_config,
    put_portal_sso_config,
    test_portal_sso,
    list_portal_sso_bindings,
    delete_portal_sso_binding,
)
from .units.web_access_handler import (
    WebAccessOut,
    download_web_cert,
    get_web_access,
    post_regenerate_cert,
    put_web_access,
)
from .units.barcode_history_handler import (
    BarcodeHistoryStatusOut,
    get_barcode_history,
    get_barcode_merge_item,
    list_barcode_conflicts,
    list_barcode_merge_groups,
    classify_barcode_group,
    confirm_barcode_endpoint,
    mark_barcode_borrowed_endpoint,
    list_barcode_skipped,
    put_barcode_history,
    resolve_barcode_conflict,
)
from .units.shipping_duration_handler import (
    ShippingDurationPreviewOut,
    get_shipping_duration,
    post_shipping_duration,
)
from .units.ai_config_handler import (
    DeepSeekConfigOut,
    get_deepseek_config,
    put_deepseek_config,
)
from .units.printer_config_handler import (
    PrinterParams,
    get_printer_params,
    put_printer_params,
)
from .units.system_log_handler import (
    list_system_logs,
    clear_system_logs,
    create_operation_log,
)
from .units.ssl_mitm_handler import (
    download_ca_cert,
    get_last_capture,
    get_status,
    post_start,
    post_stop,
)
from .units.image_hosting_handler import (
    ImageHostingConfigOut,
    ImageHostingTestOut,
    MigrationStatusOut,
    get_image_hosting_config,
    get_image_hosting_migration,
    post_image_hosting_migrate,
    post_image_hosting_migration_cancel,
    post_image_hosting_rollback,
    put_image_hosting_backend,
    put_image_hosting_config,
    test_image_hosting,
)
from .units.db_admin_handler import (
    DbConfigOut,
    TestResult,
    SwitchOut,
    HotSwitchOut,
    get_database_config,
    test_mysql_connection,
    switch_database,
    migrate_database,
    hot_switch_mysql_database,
)
from .units.db_sync_handler import (
    SyncNowOut,
    SyncStatusOut,
    get_sync_settings,
    post_sync_now,
    put_sync_settings,
    test_sync_target,
)

# 二级子模块 router
from .cost_records.API import router as cost_records_router
from .cost_expenses.API import router as cost_expenses_router
from .warehouses.API import router as warehouses_router
from .inbound_shipments.API import router as inbound_shipments_router
from .categories.API import router as categories_router
from .transactions.API import router as transactions_router
from .product_type_category_mappings.API import router as ptcm_router
from .yahoo_category_mappings.API import router as yahoo_ycm_router
from .settlement.API import router as settlement_router
from .proxy_users.API import router as proxy_users_router
from .roles.API import router as roles_router

router = APIRouter()

# ===== 一级端点：系统主页 =====
# 系统重启（仅管理员）
router.add_api_route("/restart", restart_system, methods=["POST"], response_model=RestartOut, dependencies=_cfg("service"))

# 用户管理（System 页面"用户管理"区）
router.add_api_route("/users", list_users, methods=["GET"], dependencies=_cfg("accounts"))
router.add_api_route("/users", create_user, methods=["POST"], dependencies=_cfg("accounts"))
# 注意顺序：/users/options 要在 /users/{user_id} 之前注册
router.add_api_route("/users/options", list_user_options, methods=["GET"])
router.add_api_route("/users/{user_id}", update_user, methods=["PUT"], dependencies=_cfg("accounts"))
router.add_api_route("/change-password", change_password, methods=["POST"])
# 当前用户（含角色与可访问页面），前端据此过滤菜单与路由
router.add_api_route("/me", get_me, methods=["GET"])

# 应用配置（出品默认值）
router.add_api_route("/listing-defaults", get_listing_defaults, methods=["GET"], response_model=ListingDefaultsOut)
router.add_api_route("/listing-defaults", put_listing_defaults, methods=["PUT"], response_model=ListingDefaultsOut, dependencies=_cfg("listing"))
router.add_api_route("/printer-params", get_printer_params, methods=["GET"], response_model=PrinterParams)
router.add_api_route("/printer-params", put_printer_params, methods=["PUT"], response_model=PrinterParams, dependencies=_cfg("printer"))

# 条码识别（历史数据）：开启即排一条任务，识别历史商品图片条码并合并同条码同归属人的商品
router.add_api_route("/barcode-history", get_barcode_history, methods=["GET"], response_model=BarcodeHistoryStatusOut)
router.add_api_route("/barcode-history", put_barcode_history, methods=["PUT"], response_model=BarcodeHistoryStatusOut, dependencies=_cfg("barcode"))
# 条码冲突（多张图识别出不同条码）的人工处理：列表 + 逐个选定条码 / 标记无条码
router.add_api_route("/barcode-history/conflicts", list_barcode_conflicts, methods=["GET"])
router.add_api_route("/barcode-history/skipped", list_barcode_skipped, methods=["GET"])
router.add_api_route("/barcode-history/conflicts/{inv_id}", resolve_barcode_conflict, methods=["POST"], response_model=BarcodeHistoryStatusOut, dependencies=_cfg("barcode"))
router.add_api_route("/barcode-history/merge-groups", list_barcode_merge_groups, methods=["GET"])
router.add_api_route("/barcode-history/item/{inv_id}", get_barcode_merge_item, methods=["GET"])
router.add_api_route("/barcode-history/classify", classify_barcode_group, methods=["POST"], dependencies=_cfg("barcode"))
router.add_api_route("/barcode-history/item/{inv_id}/borrowed", mark_barcode_borrowed_endpoint, methods=["POST"], dependencies=_cfg("barcode"))
router.add_api_route("/barcode-history/item/{inv_id}/confirm", confirm_barcode_endpoint, methods=["POST"], dependencies=_cfg("barcode"))

# 一键修改发货时效（把范围内在售商品的発送までの日数整批改成同一个值）
router.add_api_route("/shipping-duration", get_shipping_duration, methods=["GET"], response_model=ShippingDurationPreviewOut)
router.add_api_route("/shipping-duration", post_shipping_duration, methods=["POST"], response_model=ShippingDurationPreviewOut, dependencies=_cfg("shipping_duration"))

# 确认后隐藏商品（煤炉订单完成满 24 小时后设为プロフィールから非表示）

# Cookie 注入域名（代理经 nginx 以独立域名发布时的对外基址）
# PUT 限管理员：这个值决定用户点「Cookie 注入」会被送到哪个地址，等同于一次跳转目标的授权。
router.add_api_route("/proxy-public-base", get_proxy_public_base, methods=["GET"], response_model=ProxyPublicBaseOut)
router.add_api_route("/proxy-public-base", put_proxy_public_base, methods=["PUT"], response_model=ProxyPublicBaseOut, dependencies=_cfg("proxy"))

# 管理番号暗号编码模式（隐藏页 /x9 切换：二进制 ◇◆ / 五进制 -=~<>）
router.add_api_route("/mgmt-cipher-mode", get_mgmt_cipher_mode, methods=["GET"], response_model=MgmtCipherModeOut)
router.add_api_route("/mgmt-cipher-mode", put_mgmt_cipher_mode, methods=["PUT"], response_model=MgmtCipherModeOut, dependencies=_CONFIG_WRITE)
router.add_api_route("/mgmt-image-code", get_mgmt_image_code, methods=["GET"], response_model=MgmtImageCodeSettings)
router.add_api_route("/mgmt-image-code", put_mgmt_image_code, methods=["PUT"], response_model=MgmtImageCodeSettings, dependencies=_CONFIG_WRITE)
router.add_api_route("/owner-filter-default", get_owner_filter_default_self, methods=["GET"], response_model=OwnerFilterDefaultSelf)
router.add_api_route("/owner-filter-default", put_owner_filter_default_self, methods=["PUT"], response_model=OwnerFilterDefaultSelf, dependencies=_CONFIG_WRITE)

# 系统配置（DeepSeek AI：API Key / 模型 / API 地址）
router.add_api_route("/deepseek-config", get_deepseek_config, methods=["GET"], response_model=DeepSeekConfigOut, dependencies=_cfg("ai"))
router.add_api_route("/deepseek-config", put_deepseek_config, methods=["PUT"], response_model=DeepSeekConfigOut, dependencies=_cfg("ai"))

# 系统日志（自动上架 / 自动获取 / 操作日志）
router.add_api_route("/system-logs", list_system_logs, methods=["GET"], dependencies=_page("system/system-logs"))
# 原仅管理员，现由角色功能控制
router.add_api_route(
    "/system-logs/clear", clear_system_logs, methods=["POST"],
    dependencies=[Depends(require_feature("system/system-logs:clear"))],
)
# 操作日志上报（前端提示统一写入，记录登录用户）
router.add_api_route("/operation-logs", create_operation_log, methods=["POST"])

# 数据库管理（SQLite / MySQL 切换 + 数据迁移）——除只读 config 外均限管理员
router.add_api_route("/database/config", get_database_config, methods=["GET"], response_model=DbConfigOut)
router.add_api_route("/database/test-connection", test_mysql_connection, methods=["POST"], response_model=TestResult, dependencies=_cfg("database"))
router.add_api_route("/database/switch", switch_database, methods=["POST"], response_model=SwitchOut, dependencies=_cfg("database"))
router.add_api_route("/database/migrate", migrate_database, methods=["POST"], response_model=SwitchOut, dependencies=_cfg("database"))
# MySQL 数据库热切换（同服务器切库：测试库 ⇄ 正式库，无需重启）
router.add_api_route("/database/hot-switch", hot_switch_mysql_database, methods=["POST"], response_model=HotSwitchOut, dependencies=_cfg("database"))
# 同步库 = 数据库备份（当前库整库覆盖到目标 MySQL；可定时自动，也可立即同步一次）
router.add_api_route("/database/sync-settings", get_sync_settings, methods=["GET"], response_model=SyncStatusOut, dependencies=_cfg("database"))
router.add_api_route("/database/sync-target/test", test_sync_target, methods=["POST"], response_model=TestResult, dependencies=_cfg("database"))
router.add_api_route("/database/sync-settings", put_sync_settings, methods=["PUT"], response_model=SyncStatusOut, dependencies=_cfg("database"))
router.add_api_route("/database/sync-now", post_sync_now, methods=["POST"], response_model=SyncNowOut, dependencies=_cfg("database"))

# ===== 图床存储（商品图存本地盘还是存图床） =====
# 写操作全部限管理员：这几个端点能改「图片往哪存」，并能把几千张历史图片整体搬走。
router.add_api_route("/image-hosting/config", get_image_hosting_config, methods=["GET"], response_model=ImageHostingConfigOut)
router.add_api_route("/image-hosting/config", put_image_hosting_config, methods=["PUT"], response_model=ImageHostingConfigOut, dependencies=_cfg("image_hosting"))
router.add_api_route("/image-hosting/test", test_image_hosting, methods=["POST"], response_model=ImageHostingTestOut, dependencies=_cfg("image_hosting"))
# 只切后端、不搬图：立即生效，不重启（历史图片仍从本地读，直到搬运跑完）
router.add_api_route("/image-hosting/backend", put_image_hosting_backend, methods=["PUT"], response_model=ImageHostingConfigOut, dependencies=_cfg("image_hosting"))
# 搬运作业：立刻返回，进度轮询 GET /image-hosting/migration
router.add_api_route("/image-hosting/migrate", post_image_hosting_migrate, methods=["POST"], response_model=MigrationStatusOut, dependencies=_cfg("image_hosting"))
router.add_api_route("/image-hosting/rollback", post_image_hosting_rollback, methods=["POST"], response_model=MigrationStatusOut, dependencies=_cfg("image_hosting"))
router.add_api_route("/image-hosting/migration", get_image_hosting_migration, methods=["GET"], response_model=MigrationStatusOut)
router.add_api_route("/image-hosting/migration/cancel", post_image_hosting_migration_cancel, methods=["POST"], response_model=MigrationStatusOut, dependencies=_cfg("image_hosting"))

# ===== 系统关联 · 门户单点登录（整组限管理员：能决定「谁能不用密码登进来」） =====
router.add_api_route("/sso/config", get_portal_sso_config, methods=["GET"], response_model=PortalSsoConfigOut, dependencies=_cfg("sso"))
router.add_api_route("/sso/config", put_portal_sso_config, methods=["PUT"], response_model=PortalSsoConfigOut, dependencies=_cfg("sso"))
router.add_api_route("/sso/test", test_portal_sso, methods=["POST"], dependencies=_cfg("sso"))
router.add_api_route("/sso/bindings", list_portal_sso_bindings, methods=["GET"], dependencies=_cfg("sso"))
router.add_api_route("/sso/bindings/{binding_id}", delete_portal_sso_binding, methods=["DELETE"], dependencies=_cfg("sso"))

# 网页访问方式：nginx 反代 HTTP / 直连端口自签 HTTPS（改动需重启，限管理员）
router.add_api_route("/web-access", get_web_access, methods=["GET"], response_model=WebAccessOut)
router.add_api_route("/web-access", put_web_access, methods=["PUT"], response_model=WebAccessOut, dependencies=_cfg("web_access"))
router.add_api_route("/web-access/regenerate-cert", post_regenerate_cert, methods=["POST"], response_model=WebAccessOut, dependencies=_cfg("web_access"))

# 公开：自签证书下载（手机要用浏览器直接打开这个地址才能装证书，带不了 Bearer 头）
public_router = APIRouter()
public_router.add_api_route("/web-access/cert", download_web_cert, methods=["GET"])

# SSL MITM 代理控制（start/stop 限管理员）
router.add_api_route("/ssl-mitm/status", get_status, methods=["GET"])
router.add_api_route("/ssl-mitm/start", post_start, methods=["POST"], dependencies=_cfg("service"))
router.add_api_route("/ssl-mitm/stop", post_stop, methods=["POST"], dependencies=_cfg("service"))
router.add_api_route("/ssl-mitm/ca-cert", download_ca_cert, methods=["GET"])
router.add_api_route("/ssl-mitm/last-capture", get_last_capture, methods=["GET"], dependencies=_cfg("service"))
# 强制有头调试（自动化浏览器一律有头；存 [config] 表，改后新启动的浏览器立即生效）
router.add_api_route("/browser-debug", get_browser_debug, methods=["GET"], response_model=BrowserDebugSettings)
router.add_api_route("/browser-debug", put_browser_debug, methods=["PUT"], response_model=BrowserDebugSettings, dependencies=_cfg("service"))

# ===== 二级页面（嵌套到 /system 下） =====
# 每组的页面权限列的是「哪些页面会调用它」，不只是它自己那一页（见 src/page_access.py）。
# 订单 / 待办要读写包材，库存 / 订单要读仓库、分类、商品类型做筛选与表单。
router.include_router(
    cost_records_router, prefix="/cost-records", tags=["cost-records"],
    dependencies=_page("system/cost-records", "system/cost-expenses", "orders", "todos"),
)
router.include_router(
    cost_expenses_router, prefix="/cost-expenses", tags=["cost-expenses"],
    dependencies=_page("system/cost-expenses", "orders", "todos"),
)
router.include_router(
    warehouses_router, prefix="/warehouses", tags=["warehouses"],
    dependencies=_page(
        "system/warehouses", "inventory", "orders", "system/cost-records", "system/transactions",
        "system/inbound-shipments", "system/inventory-history",
    ),
)
# 快递入库：在途 → 到岸扫码上架（业务口径见 src/inbound_shipments）
router.include_router(
    inbound_shipments_router, prefix="/inbound-shipments", tags=["inbound-shipments"],
    dependencies=_page("system/inbound-shipments"),
)
router.include_router(
    categories_router, prefix="/categories", tags=["categories"],
    dependencies=_page("system/categories", "inventory", "orders", "system/inventory-history"),
)
router.include_router(
    transactions_router, prefix="/transactions", tags=["transactions"],
    dependencies=_page("system/transactions", "inventory", "dashboard", "system/inventory-history"),
)
router.include_router(
    ptcm_router,
    prefix="/product-type-category-mappings",
    tags=["product-type-category-mappings"],
    dependencies=_page(
        "system/product-type-category-mappings", "inventory", "on-sale-items", "orders",
        "system/inventory-history",
    ),
)
router.include_router(
    yahoo_ycm_router,
    prefix="/yahoo-category-mappings",
    tags=["yahoo-category-mappings"],
    dependencies=_page("system/product-type-category-mappings"),
)
router.include_router(
    settlement_router, prefix="/settlement", tags=["settlement"],
    dependencies=_page("system/settlement", "system/purchase-settlement"),
)
# 代购用户：购入商品「归属人」的取值来源，与能登录系统的 users 是两张表
router.include_router(
    proxy_users_router, prefix="/proxy-users", tags=["proxy-users"],
    dependencies=_page("system/purchases", "system/purchase-settlement", "system/config"),
)
# 系统角色（页面访问权限）：仅管理员
# 角色列表：账号管理 / 单点登录的「角色」下拉也要读；增删改在 roles/API.py 里要求 roles 功能
router.include_router(
    roles_router, prefix="/roles", tags=["roles"],
    dependencies=[Depends(require_feature("system/config:roles", "system/config:accounts", "system/config:sso"))],
)
