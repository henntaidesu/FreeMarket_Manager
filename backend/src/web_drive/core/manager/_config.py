# -*- coding: utf-8 -*-
"""manager 包：全局调试开关 / 无头判定 / 线程级浏览器状态。"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, Optional



log = logging.getLogger(__name__)




# ── 全局调试开关：强制所有自动化浏览器有头（DEBUG）──
# True  = 无视环境变量与各处 headless=True 入参，全部以「有头」启动，方便肉眼调试；
# False = 走正常无头逻辑。
# 持久化在 [config] 表的 FORCE_HEADED_DEBUG_KEY（系统配置页修改）；启动时 load_force_headed_debug()
# 读入，修改时 save_force_headed_debug() 落库并同步本进程缓存——之后新启动的浏览器立即按新值，
# 已开着的会话不受影响。
FORCE_HEADED_DEBUG_KEY = "web_drive_force_headed_debug"
# 库里没有该键时的默认值：部分环境（如 Windows 打包后）无头模式无法正常使用，故默认有头
_FORCE_HEADED_DEBUG_DEFAULT = True
_FORCE_HEADED_DEBUG = _FORCE_HEADED_DEBUG_DEFAULT




def set_force_headed_debug(enabled: bool) -> None:
    """设置本进程的「强制有头调试」开关（只改内存，不落库）。"""
    global _FORCE_HEADED_DEBUG
    _FORCE_HEADED_DEBUG = bool(enabled)




def load_force_headed_debug() -> bool:
    """从 [config] 表读入开关（须在 init_database 之后调用）。

    优先级：库里的值 > 环境变量 WEB_DRIVE_FORCE_HEADED_DEBUG > 默认（有头）。
    """
    from ....db_manage.models.system.config_entry import ConfigEntryModel

    raw = ConfigEntryModel.get_value(FORCE_HEADED_DEBUG_KEY)
    if raw is None:
        raw = os.environ.get("WEB_DRIVE_FORCE_HEADED_DEBUG")
    if raw is None:
        enabled = _FORCE_HEADED_DEBUG_DEFAULT
    else:
        enabled = raw.strip().lower() in ("1", "true", "yes", "on")
    set_force_headed_debug(enabled)
    return enabled




def save_force_headed_debug(enabled: bool) -> bool:
    """写入 [config] 表并立即生效（显式存 0/1：空值会被 set_value 当成删除）。"""
    from ....db_manage.models.system.config_entry import ConfigEntryModel

    ConfigEntryModel.set_value(FORCE_HEADED_DEBUG_KEY, "1" if enabled else "0")
    set_force_headed_debug(enabled)
    return bool(enabled)




def force_headed_debug_enabled() -> bool:
    """是否开启了「强制有头调试」。开启时所有自动化浏览器一律有头。"""
    return _FORCE_HEADED_DEBUG




def automation_headless_enabled() -> bool:
    """所有自动化任务（除 /mercari-accounts 用户手动外）是否切真·无头浏览器。

    通过 ``WEB_DRIVE_AUTOMATION_HEADLESS`` 环境变量控制，**默认 1（无头静默）**：
    除前端「打开浏览器」外，所有调用 WebDrive 的自动化都不在前台显示。
    生效范围：系统启动预热、MITM 自动化（数据获取/出品/删除/改价）、煤炉账号 MITM 抓取；
    不生效范围：``/use_web/web-drive/sessions/open``（前端 /mercari-accounts 手动按钮，恒有头）。

    设 ``WEB_DRIVE_AUTOMATION_HEADLESS=0`` 可改回有头+最小化（调试观察浏览器用）。

    另：「强制有头调试」开启时（系统配置页开关）会强制返回 False（有头）。
    """
    if _FORCE_HEADED_DEBUG:
        return False
    v = (os.environ.get("WEB_DRIVE_AUTOMATION_HEADLESS") or "1").strip().lower()
    return v in ("1", "true", "yes", "on")




class _DriveThreadState:
    """单个 OS 线程内的浏览器状态（Lock / Playwright / 会话表）。"""

    __slots__ = ("lock", "playwright", "playwright_loop", "contexts", "session_meta")

    def __init__(self) -> None:
        self.lock: Optional[asyncio.Lock] = None
        self.playwright: Any = None
        self.playwright_loop: Optional[asyncio.AbstractEventLoop] = None
        self.contexts: Dict[str, Any] = {}
        # account_key -> {"interactive": bool, "headless": bool}
        self.session_meta: Dict[str, Dict[str, bool]] = {}
