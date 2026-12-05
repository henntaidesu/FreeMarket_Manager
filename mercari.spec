# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec —— 主程序「FreeMarket Manager.exe」（FastAPI + uvicorn，同端口提供 API 与前端）。

输出单文件 FreeMarket Manager.exe（windowed 无控制台；启动即显示运行窗口，点 X 可选「退出程序 /
收入任务栏」，见 src/log_window.py + src/tray.py）。前端 webside/dist
打入 exe，main.py 冻结后优先从 exe 同级目录读取，缺失时回退打入的产物。

环境变量 BUNDLE_OCR=1 时额外打入 easyocr/torch（体积巨大）；默认不打，OCR 端点会优雅提示未安装。
"""
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules, collect_data_files

BACKEND = os.path.join(os.path.abspath(os.getcwd()), "backend")

datas = []
binaries = []
hiddenimports = []


def add_pkg(name):
    """尽力收集一个包（数据/二进制/隐藏导入）；包不存在则跳过，不让构建失败。"""
    try:
        d, b, h = collect_all(name)
    except Exception as exc:  # noqa: BLE001
        print(f"[mercari.spec] 跳过 {name}: {exc}")
        return
    datas.extend(d)
    binaries.extend(b)
    hiddenimports.extend(h)
    print(f"[mercari.spec] 已收集 {name}: {len(d)} datas / {len(b)} binaries")


# 动态导入 / 含数据文件 / 二进制扩展的依赖
for pkg in ("uvicorn", "mitmproxy", "mitmproxy_rs", "playwright", "zxingcpp",
            "cryptography", "PIL", "multipart", "pystray"):
    add_pkg(pkg)

# uvicorn[standard] 的可选协议实现
hiddenimports += [
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "websockets.legacy",
    "httptools",
]

# backend.exe 自调用充当 mitmdump 的入口（main.py 顶部守卫会导入并运行）
hiddenimports += [
    "mitmproxy.tools.main",
    "mitmproxy.tools.dump",
]

# 运行窗口 src/log_window.py 使用 tkinter（import 写在函数里），显式声明确保 tcl/tk 被打入
hiddenimports += ["tkinter"]

# 业务源码（backend/src）整体打入，覆盖函数内的延迟 import
hiddenimports += collect_submodules("src")
hiddenimports = list(dict.fromkeys(hiddenimports))  # 去重

# src 下的非 .py 配置/数据文件（如 delivery_tracking/geo_seed/ 地图边界种子）。
# 不用 collect_data_files("src")：spec 在项目根目录执行，src 在这里不是可导入的包，
# PyInstaller 只警告「not a package」然后一个文件都不收。直接按目录遍历。
_DATA_EXTS = (".json", ".txt", ".ini", ".yaml", ".yml", ".pem")
_SRC_DIR = os.path.join(BACKEND, "src")
_src_data_count = 0
for _root, _dirs, _files in os.walk(_SRC_DIR):
    _dirs[:] = [d for d in _dirs if d != "__pycache__"]
    for _f in _files:
        if _f.lower().endswith(_DATA_EXTS):
            _rel = os.path.relpath(_root, BACKEND)  # src/...
            datas.append((os.path.join(_root, _f), _rel))
            _src_data_count += 1
print(f"[mercari.spec] 已收集 src 数据文件 {_src_data_count} 个")

# mitm_addon.py 需以「磁盘文件」形式存在，供子进程 mitmdump -s <addon> 加载
datas.append((
    os.path.join(BACKEND, "src", "ssl_mitm_proxy", "mitm_addon.py"),
    os.path.join("src", "ssl_mitm_proxy"),
))

# mercari_proxy/server.js 由 `node server.js` 子进程加载，需以磁盘文件形式打入
# （server_js_path() 用 os.path.dirname(__file__)/server.js，冻结后即 _MEIPASS/src/mercari_proxy/）
datas.append((
    os.path.join(BACKEND, "src", "mercari_proxy", "server.js"),
    os.path.join("src", "mercari_proxy"),
))

# 前端构建产物 webside/dist 整体打入 exe（onefile 运行时解压到 _MEIPASS/webside；
# web_static.py 优先读 exe 同级 webside/，缺失时回退到此打入产物）
WEBSIDE_DIST = os.path.join(os.path.abspath(os.getcwd()), "webside", "dist")
if os.path.isdir(WEBSIDE_DIST):
    for _dp, _ds, _fs in os.walk(WEBSIDE_DIST):
        for _f in _fs:
            _full = os.path.join(_dp, _f)
            _rel = os.path.relpath(_dp, WEBSIDE_DIST)
            _dest = "webside" if _rel == "." else os.path.join("webside", _rel)
            datas.append((_full, _dest))
    print("[mercari.spec] 已打入前端 webside/dist -> webside")
else:
    print("[mercari.spec] 警告：未找到 webside/dist，前端未打入（请先 npm run build）")

# 托盘图标 png 打入 _MEIPASS/static（tray.py 运行时读取）；
# exe 图标直接用仓库里的多尺寸 favicon.ico（16~256，与浏览器 favicon 同源，无需构建期再生成）。
STATIC_DIR = os.path.join(os.path.abspath(os.getcwd()), "webside", "public", "static")
ICON_PNG = os.path.join(STATIC_DIR, "logo.png")
ICON_ICO = os.path.join(STATIC_DIR, "favicon.ico")

if os.path.isfile(ICON_PNG):
    datas.append((ICON_PNG, "static"))
else:
    print("[mercari.spec] 警告：未找到托盘图标 logo.png，托盘将无图标")

if os.path.isfile(ICON_ICO):
    icon_arg = ICON_ICO
    print(f"[mercari.spec] exe 图标 {ICON_ICO}")
else:
    icon_arg = None
    print("[mercari.spec] 警告：未找到 favicon.ico，exe 使用 PyInstaller 默认图标")

# 可选：打入 OCR（torch 体系，约 2GB，启动变慢）
if os.environ.get("BUNDLE_OCR", "0").strip() == "1":
    for pkg in ("easyocr", "torch", "torchvision", "cv2", "skimage",
                "scipy", "numpy", "shapely", "pyclipper"):
        add_pkg(pkg)


a = Analysis(
    [os.path.join("backend", "main.py")],
    pathex=["backend"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[] if os.environ.get("BUNDLE_OCR", "0").strip() == "1"
    else ["easyocr", "torch", "torchvision", "cv2", "skimage", "scipy"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FreeMarket Manager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    # 解压到 exe 旁边的 runtime\ 而不是默认的 %TEMP%：存储感知 / 磁盘清理会删掉 %TEMP% 里放了
    # 7 天左右的文件，程序挂着跑一周就被掏空。_PYI_ARCHIVE_FILE 是引导程序放 exe 路径的内部变量，
    # 「exe\..」折回 exe 所在目录；为什么不直接写相对路径、它没了会怎样、占住文件与清强杀残留，
    # 都在 backend/src/meipass_lock.py。最后一级目录名与那个模块的 _RUNTIME_DIR_NAME 一致，改要一起改。
    runtime_tmpdir=r"%_PYI_ARCHIVE_FILE%\..\runtime",
    console=False,
    icon=icon_arg,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
