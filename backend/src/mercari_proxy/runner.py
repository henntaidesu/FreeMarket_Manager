# -*- coding: utf-8 -*-
"""mercari-proxy（Node 反代）子进程生命周期 + Cookie 注入。

源自 github.com/Gosoki/mercari-proxy，改造为后端托管的子进程，随系统启停。
- 独立 HTTPS 端口，默认根挂载（与原项目设计一致，SPA 导航/刷新/前进后退均正常）；
  系统配置页的「挂载子路径」（或 ``MERCARI_PROXY_BASE_PATH``）可改为子路径挂载
  （如 ``/mp``），把代理经 nginx 收进 SPA 的同一个域名 + 端口之下——代价见 :func:`base_path`；
- 默认监听 0.0.0.0:<MERCARI_PROXY_PORT>（默认 9610），不按来源地址设限——本机、局域网、
  nginx、门户整站代理转发过来的都一样，授权只看下面那张注入会话票据；
- 自签证书使浏览器处于安全上下文（DPoP 所需），用户首次访问点「继续」即可；
- ``register_injection`` 把账号 Cookie 以一次性 token 推送到 Node 进程内存，
  用户随后访问 ``/__boot?token=...`` 时写入本地浏览器；
- ``/__boot`` 同时下发一张 HMAC 签名的**注入会话票据**，代理的其余路径没票即 403。
  票据绝对过期、不续期（见 :func:`session_ttl_sec`）——经 nginx 对外发布时，按来源地址
  判断的那道检查恒真，这张票是唯一的授权凭据。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import socket
import subprocess
import time
from typing import Any, Dict, List, Optional

import requests

from .cert import ensure_cert

log = logging.getLogger(__name__)

_proc: Optional[subprocess.Popen] = None
_internal_secret: str = ""
_scheme: str = "http"


def proxy_port() -> int:
    return int(os.environ.get("MERCARI_PROXY_PORT", "9610"))


def bind_host() -> str:
    # 用户常从局域网另一台机器访问管理系统，前端按 window.location.hostname 拼 boot 地址，
    # 只绑 127.0.0.1 时那个地址根本连不上。授权交给 server.js 的注入会话票据，这里放开监听。
    return os.environ.get("MERCARI_PROXY_BIND_HOST", "0.0.0.0")


def proxy_scheme() -> str:
    return _scheme


#: ``system.db``（bootstrap 存储）里的键名：代理挂载子路径
BASE_PATH_KEY = "mercari_proxy_base_path"

#: 合法的子路径前缀：一段或多段 /xxx，不含查询串、空格等
_BASE_PATH_RE = re.compile(r"^(?:/[A-Za-z0-9._~-]+)+$")


def normalize_base_path(raw: Optional[str]) -> Optional[str]:
    """规范化子路径前缀：``mp/`` → ``/mp``；空/None = 根挂载（空串）；非法返回 ``None``。"""
    s = (raw or "").strip().rstrip("/")
    if not s:
        return ""
    if not s.startswith("/"):
        s = "/" + s
    return s if _BASE_PATH_RE.match(s) else None


def base_path() -> str:
    """代理挂载的子路径前缀（如 ``/mp``）；空串 = 根挂载。

    优先级与本项目其它部署开关一致（见 CLAUDE.md「数据库后端」那条）：
    ``system.db`` 里的界面设置 > 环境变量 ``MERCARI_PROXY_BASE_PATH`` > 根挂载。

    存在 ``system.db`` 而不是业务库的 ``config`` 表，是因为 lifecycle 在
    ``init_database()`` **之前**就启动本代理（见「Startup Sequence」）——那一刻业务库
    还没连上。``system.db`` 是独立的 SQLite bootstrap 存储，任何时候都可读。这也是
    打包成 exe 后唯一能配它的地方：那种形态下用户没有地方去设环境变量。

    这个值必须和 nginx 的 ``location`` 前缀逐字一致。它是启动时下发给 Node 子进程的，
    改完要重起代理才生效——系统配置页保存时会停掉它，下次 Cookie 注入按需拉起。

    取值非法时退回根挂载并告警，而不是把畸形前缀塞给 Node：后者会让每个请求都拼出
    畸形的上游地址，且错误只出现在浏览器里，日志中一片干净。

    ⚠ 挂到 SPA 自己的源下**就放弃了独立域名换来的源隔离**：代理会剥掉上游的 CSP 并注入
    劫持 fetch/XHR 的脚本，于是市集页面的 JS（含买家留言这类攻击者可控文本）与 SPA 同源，
    能直接读走 ``localStorage`` 里的 auth_token。``JWT_EXPIRE_HOURS=0`` 时那个令牌永不
    过期，务必改成正数。上游 Cookie 虽已被收敛到 ``Path=<前缀>``，但 Path 从来不是安全边界。
    """
    # 延迟导入：本模块在 init_database() 之前就被 lifecycle 载入。db_manage/__init__.py
    # 是空的，db_settings 只依赖 sqlite3 + app_paths，不会把业务库依赖提前到那一刻。
    from ..db_manage.db_settings import get_setting

    try:
        stored = get_setting(BASE_PATH_KEY)
    except Exception as exc:  # noqa: BLE001
        log.warning("读取代理挂载子路径失败，回退环境变量: %s", exc)
        stored = None
    raw = stored if stored is not None else os.environ.get("MERCARI_PROXY_BASE_PATH")
    norm = normalize_base_path(raw)
    if norm is None:
        log.warning("代理挂载子路径取值非法，按根挂载处理: %r", raw)
        return ""
    return norm


#: 注入会话票据有效期的硬上限（秒）。不是建议值——超过这个数的配置会被直接钳下来。
_SESSION_TTL_MAX_SEC = 3600


def session_ttl_sec() -> int:
    """注入会话票据的有效期（秒）：绝对过期，不续期、不滑动，上限硬性 1 小时。

    这是**唯一**的口径来源：``start_proxy`` 把算好的值下发给 Node 进程，``server.js``
    自己那份钳制只是脱离本后端单独运行时的兜底（两边都只能往更短收，不会放宽）。
    到期后用户必须回「店铺账号」页重新点「Cookie 注入」——「浏览器里长期留着一张通往
    煤炉/雅虎登录态的门票」这件事，就是在这里被限制成一小时的。
    """
    try:
        v = int(os.environ.get("MERCARI_PROXY_SESSION_TTL_SEC", "") or 0)
    except ValueError:
        v = 0
    return min(v, _SESSION_TTL_MAX_SEC) if v > 0 else _SESSION_TTL_MAX_SEC


#: [config] 表键名：代理对外基址（系统配置页「Cookie 注入域名」写入）
PUBLIC_BASE_KEY = "mercari_proxy_public_base"


def proxy_public_base() -> str:
    """代理的对外基址（如 ``https://mp.example.com``）；未配置则为空串。

    默认情况下前端按「当前访问的主机名 + 本代理端口」拼 ``/__boot`` 地址——同一台机器
    同时提供 SPA 和代理时这是对的。但把代理经 nginx 以**另一个域名**发布后就不成立了：
    SPA 在 fmm.example.com、代理在 mp.example.com，主机名和端口都对不上，拼出来的地址
    根本连不上。配置本项后由后端直接给出完整地址，前端不再自行拼接。

    只影响给用户的引导链接；``register_injection`` 始终走环回，与此无关。

    经门户整站代理打开本系统时前端不用这一项，而是走门户（同一张卡片、同一台主机、换成
    代理端口），见 ShopAccounts 页的 ``injectCookieForAccount``。

    注意：代理不按来源地址设限，挡住「开放反向代理」的是 ``/__boot`` 下发的注入会话票据
    （见 :func:`session_ttl_sec`）：没票的访客在任何路径上都只拿得到 403。nginx /
    Cloudflare Access 侧的认证仍建议叠加一层，但不再是唯一防线。
    """
    # 延迟导入：lifecycle 在 init_database() **之前**就导入本模块启动代理，模块级导入
    # DB 模型会把数据库依赖提前到那一刻。本函数只在注入请求时调用，那时库早已就绪。
    from ..db_manage.models.system.config_entry import ConfigEntryModel

    try:
        return (ConfigEntryModel.get_value(PUBLIC_BASE_KEY) or "").strip().rstrip("/")
    except Exception as exc:  # noqa: BLE001
        # 读不到就退回「主机名 + 端口」的老拼法：内网直连仍然可用，不该因为一个
        # 可选配置读失败就让 Cookie 注入整个不能用。
        log.warning("读取代理对外基址失败，回退默认拼法: %s", exc)
        return ""


def proxy_upstream() -> str:
    return os.environ.get("MERCARI_PROXY_UPSTREAM", "jp.mercari.com")


def server_js_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.js")


def boot_path(token: str, slot: str = "") -> str:
    """引导地址路径，**含子路径前缀**（前端结合 scheme + 主机名[:端口] 拼成完整 URL）。

    前缀必须在这里加上：对外基址那一项只存到域名为止，前端也只负责拼主机部分，
    漏掉前缀就会把 /__boot 打到 SPA 的路由兜底上，浏览器只得到一个空白页。
    ``slot`` 非空时引导落在账号槽位 ``/__acct/<slot>`` 下（见 server.js），每个槽位的
    登录态各自落在自己的 Cookie 路径上，多个账号可在同一浏览器里同时打开。
    """
    mount = f"{base_path()}/__acct/{slot}" if slot else base_path()
    return f"{mount}/__boot?token={token}"


def _ensure_secret() -> str:
    global _internal_secret
    if not _internal_secret:
        _internal_secret = os.environ.get("MERCARI_PROXY_INTERNAL_SECRET") or os.urandom(24).hex()
    return _internal_secret


def _node_executable() -> Optional[str]:
    return shutil.which("node") or shutil.which("node.exe")


def _wait_listen(host: str, port: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    target = "127.0.0.1" if host in ("0.0.0.0", "") else host
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((target, port), timeout=1.0):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def _ping_identity() -> Optional[int]:
    """问一下 ``127.0.0.1:<port>/__ping``「你是谁」，返回应答进程的 pid。

    拿不到 pid 就返回 None——可能是旧版本没有这个路由（会把 /__ping 转发给上游，
    返回的是 HTML 而不是这段 JSON），也可能压根不是 mercari-proxy。两种都算「不是我」。
    """
    try:
        resp = requests.get(
            f"{proxy_scheme()}://127.0.0.1:{proxy_port()}/__ping",
            headers={"x-internal-secret": _ensure_secret()},
            timeout=5,
            verify=False,  # 自签证书
        )
        data = resp.json()
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict) or data.get("proxy") != "mercari-proxy":
        return None
    pid = data.get("pid")
    return int(pid) if isinstance(pid, int) else None


def _kill_orphan_proxies(js: str) -> List[int]:
    """结束上次后端被强杀后遗留的 mercari-proxy（父进程已不在的 ``node <本 server.js>``）。

    孤儿拿的是旧后端的密钥，对 /__ping 只会回 403，下面的验明正身永远过不去，
    而用户在界面上只能看到报错、无从下手。父进程还活着的（例如同一份代码另起的后端）不碰。
    Windows 的 pid 会复用：父 pid 指向的进程若晚于子进程创建，那也不是它真正的父进程。
    """
    try:
        import psutil
    except ImportError:
        return []
    target = os.path.normcase(os.path.abspath(js))
    killed: List[int] = []
    # 只预取 name：一次性取全体进程的 cmdline 在 Windows 上要近 20 秒，会把启动整段拖住。
    for p in psutil.process_iter(["name"]):
        try:
            if not (p.info["name"] or "").lower().startswith("node"):
                continue
            args = p.cmdline()
            if not any(os.path.normcase(os.path.abspath(a)) == target for a in args[1:]):
                continue
            try:
                parent = psutil.Process(p.ppid())
                if parent.create_time() <= p.create_time():
                    continue  # 父进程还在
            except psutil.NoSuchProcess:
                pass
            p.kill()
            p.wait(timeout=5)
            killed.append(p.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
            continue
    if killed:
        log.warning("已结束遗留的 mercari-proxy 孤儿进程: %s", killed)
    return killed


def is_running() -> bool:
    return _proc is not None and _proc.poll() is None


def proxy_status() -> Dict[str, Any]:
    return {
        "running": is_running(),
        "port": proxy_port(),
        "scheme": proxy_scheme(),
        "base_path": base_path(),
        "upstream": proxy_upstream(),
        "node_available": bool(_node_executable()),
    }


def start_proxy() -> Dict[str, Any]:
    global _proc, _scheme
    if is_running():
        return {"started": False, **proxy_status(), "message": "已在运行"}

    node = _node_executable()
    if not node:
        return {"started": False, "error": "未找到 node（请安装 Node 18+ 并加入 PATH）"}

    js = server_js_path()
    if not os.path.isfile(js):
        return {"started": False, "error": f"找不到 server.js: {js}"}

    _kill_orphan_proxies(js)

    port = proxy_port()
    host = bind_host()
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["BIND_HOST"] = host
    env["BASE_PATH"] = base_path()  # 空串 = 根挂载
    env["UPSTREAM"] = proxy_upstream()
    env["MERCARI_PROXY_INTERNAL_SECRET"] = _ensure_secret()
    env["MERCARI_PROXY_SESSION_TTL_SEC"] = str(session_ttl_sec())

    cert_path, key_path = ensure_cert()
    if cert_path and key_path:
        env["TLS_CERT"] = cert_path
        env["TLS_KEY"] = key_path
        _scheme = "https"
    else:
        _scheme = "http"
        log.warning("mercari-proxy 无法生成自签证书，回退 http（仅 localhost 可用，DPoP 在内网/远程会失败）")

    try:
        _proc = subprocess.Popen(
            [node, js],
            env=env,
            cwd=os.path.dirname(js),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # windowed 打包后 node 子进程会弹出一个常驻黑色控制台窗口；CREATE_NO_WINDOW 抑制之（非 Windows 为 0）
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001
        return {"started": False, "error": str(exc)}

    if not _wait_listen(host, port, timeout=10.0):
        stop_proxy()
        return {"started": False, "error": f"mercari-proxy 未在 {host}:{port} 监听"}

    # 端口通了 ≠ 通的是**我们刚拉起的那个**进程。
    # 上次后端被强杀（任务管理器/断电）时不会走 stop_proxy，node 会成孤儿继续占着端口；
    # 这时新 node 因 EADDRINUSE 立刻退出，而 _wait_listen 连上的是那个孤儿 → 判定「已启动」。
    # 随后 register_injection 带着**本进程新生成的** secret 去 POST，孤儿必然拒绝，
    # 用户只看到一句无从下手的「Cookie 注入失败」，而 stdout/stderr 都是 DEVNULL，没有任何线索。
    if _proc.poll() is not None:
        _proc = None
        return {
            "started": False,
            "error": (
                f"{host}:{port} 已被占用：本次拉起的 node 立即退出，端口上监听的是其它进程"
                "（多为上次后端未正常退出遗留的 mercari-proxy）。"
                "请在任务管理器结束残留的 node 进程后重试，或用 MERCARI_PROXY_PORT 换一个端口。"
            ),
        }

    # 上面那一条只能抓住「新进程退出了」。绑 0.0.0.0 之后它**不再够用**：
    # Windows 允许 0.0.0.0:P 与已存在的 127.0.0.1:P 共存，于是新进程活得好好的，
    # 而连接按最具体匹配分流——局域网打到新进程，环回打到残留进程。
    # register_injection / boot 恰好一个走环回一个走局域网，登录态就注进了两个不同的进程内存，
    # 表现为「注入成功但打开就是未登录 / 链接已失效」。所以这里必须验明正身而不是只看端口通不通。
    own_pid = _proc.pid
    stale_pid = _ping_identity()
    if stale_pid != own_pid:
        stop_proxy()
        return {
            "started": False,
            "error": (
                f"{host}:{port} 的环回地址上应答的不是本次拉起的 mercari-proxy"
                f"（期望 pid {own_pid}，实际 {stale_pid or '无法识别，多为旧版本进程'}）。"
                "这通常是另一个仍在运行的后端拉起的 node 进程占着该端口。"
                "请结束残留的 node 进程后重试，或用 MERCARI_PROXY_PORT 换一个端口。"
            ),
        }

    log.info("mercari-proxy 已启动 %s://%s:%s（根挂载）", _scheme, host, port)
    return {"started": True, **proxy_status()}


def stop_proxy() -> None:
    global _proc
    if _proc is None:
        return
    if _proc.poll() is None:
        try:
            _proc.terminate()
            try:
                _proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                _proc.kill()
        except Exception:  # noqa: BLE001
            pass
    _proc = None


def register_injection(
    token: str,
    cookies: List[Dict[str, Any]],
    ttl_sec: int = 120,
    *,
    site: str = "mercari",
    slot: str = "",
) -> None:
    """把一次性 token + Cookie 列表推送到 Node 进程内存（用户随后访问 /__boot 时写入浏览器）。

    cookies: [{"name": str, "value": str, "httpOnly": bool}, ...]
    site: 目标市集（``mercari`` / ``yahoo``，见 server.js 的 SITES）——决定 /__boot 之后
    这个代理端口把根相对请求发往哪个上游。未知值由 Node 端 400 拒绝，不会静默退回煤炉。
    抛出异常表示推送失败（Node 未运行 / 网络错误 / 站点未知）。
    """
    url = f"{proxy_scheme()}://127.0.0.1:{proxy_port()}/__inject"
    resp = requests.post(
        url,
        json={"token": token, "cookies": cookies, "ttl_sec": ttl_sec, "site": site, "slot": slot},
        headers={"x-internal-secret": _ensure_secret()},
        timeout=5,
        verify=False,  # 自签证书
    )
    resp.raise_for_status()


def register_login(
    token: str,
    *,
    site: str,
    capture_id: str,
    start_url: str,
    ttl_sec: int = 120,
    slot: str = "",
) -> None:
    """代理登录：推送一个**不带 Cookie** 的一次性 token。

    用户打开 /__boot 后浏览器从未登录状态开始，落在 ``start_url``（该站点自己的 https 地址），
    此后经代理的每个上游响应的 Set-Cookie 都按原始 Domain/Path 记进 ``capture_id`` 名下，
    由 :func:`fetch_login_capture` 取回。
    """
    url = f"{proxy_scheme()}://127.0.0.1:{proxy_port()}/__inject"
    resp = requests.post(
        url,
        json={
            "token": token,
            "cookies": [],
            "ttl_sec": ttl_sec,
            "site": site,
            "capture": capture_id,
            "start": start_url,
            "slot": slot,
        },
        headers={"x-internal-secret": _ensure_secret()},
        timeout=5,
        verify=False,  # 自签证书
    )
    resp.raise_for_status()


def fetch_login_capture(capture_id: str, *, drop: bool = False) -> Dict[str, Any]:
    """读代理登录的抓取结果：``{alive, site, authed, redirect, cookies:[...]}``。

    ``alive=False`` = 代理里没有这份记录（过期 / 代理重启过 / 已取走）。``drop=True`` 取完即删。
    """
    url = f"{proxy_scheme()}://127.0.0.1:{proxy_port()}/__capture"
    resp = requests.get(
        url,
        params={"id": capture_id, "drop": "1" if drop else "0"},
        headers={"x-internal-secret": _ensure_secret()},
        timeout=5,
        verify=False,
    )
    resp.raise_for_status()
    return resp.json()
