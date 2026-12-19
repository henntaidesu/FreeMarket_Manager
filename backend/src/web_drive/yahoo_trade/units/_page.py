# -*- coding: utf-8 -*-
"""雅虎卖家交易页的页面原语：底部弹层、表单行点选、就绪判断。

交易页 ``/item/{id}/trade/seller`` 与出品页同源同风格，弹层机制完全一致，判开合也共用一套
口径（详见 ``post_to_yahoo/_fields.py`` 的 ``_SHEET_PRELUDE``，那边在真页面上实测过）：
PC 版是**居中模态**，关闭态照样 ``position:fixed``、照样有尺寸、``opacity``/``visibility``
都不变，唯一变的是 ``pointer-events``；手机版才是底部弹层，关闭态被推出视口。所以只能按
「这一层现在能不能点」判——中心点 ``elementFromPoint`` 落在自己内部才算开着，这一下顺带把
同样会变 ``pointer-events:auto`` 的整屏遮罩也排除掉（遮罩中心命中的是它上面的面板）。
一律用 ``openSheet()`` 取当前打开的那一层。

⚠ 这套判据是照着**出品页**实测结论改的，交易页本身尚未实跑验证（需要一笔待发货交易）。

与出品页不同的一点：交易页的表单行标题是 ``h3``（「サイズ」「発送場所」），既不是 label
也不总是 button——``サイズ`` 那行外层套了 button 而 ``発送場所`` 没有。统一按「首行文案命中
的最深元素」点下去，靠 React 的事件冒泡打开对应弹层。

页面是服务端渲染的（``domcontentloaded`` 时正文已就位，无交易数据 XHR），所以读取只需等
水合完成，不必等接口。**注意 DOM 里同时存在 SSR 与水合后的两份节点**，取元素一律取最后一个。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from ...core.yahoo_session import YAHOO_SEC_BASE_URL

log = logging.getLogger(__name__)

DEFAULT_PAGE_LOAD_TIMEOUT_MS = 45000
DEFAULT_ELEMENT_TIMEOUT_MS = 20000

#: 发货表单的提交按钮：必填项没齐时是禁用的提示文案，齐了才变成可点的动作文案
SHIP_SUBMIT_PENDING_TEXT = "発送情報を入力してください"
SHIP_SUBMIT_READY_TEXT = "配送コードを表示する"

#: 表单行标题
ROW_SIZE = "サイズ"
ROW_LOCATION = "発送場所"

#: 品名输入框（无 name/id，只能靠 placeholder；maxlength=17）
ITEM_NAME_PLACEHOLDER_MARK = "ゲームソフト"
ITEM_NAME_MAX_LEN = 17

#: 取引メッセージ
MESSAGE_TEXTAREA_PLACEHOLDER = "メッセージを入力"
MESSAGE_SEND_BUTTON_TEXT = "取引メッセージを送る"

NOT_FOUND_MARK = "ご指定のページが見つかりませんでした"


def yahoo_trade_url(item_id: str) -> str:
    iid = str(item_id or "").strip()
    if not iid:
        raise ValueError("item_id 不能为空")
    return f"{YAHOO_SEC_BASE_URL}/item/{iid}/trade/seller"


# ── 页面内脚本 ───────────────────────────────────────────────────────── #

_PRELUDE = (
    f"const SHIP_SUBMIT_PENDING_TEXT = {SHIP_SUBMIT_PENDING_TEXT!r};"
    f"const SHIP_SUBMIT_READY_TEXT = {SHIP_SUBMIT_READY_TEXT!r};"
    f"const MESSAGE_SEND_BUTTON_TEXT = {MESSAGE_SEND_BUTTON_TEXT!r};"
    + """
// 底部那条提交栏（「発送情報を入力してください」/「配送コードを表示する」）若是 fixed，
// 同样能通过下面所有判据，认错的话「先关掉上一个弹层」永远关不掉——按文案剔掉它。
const BAR_TEXTS = [SHIP_SUBMIT_PENDING_TEXT, SHIP_SUBMIT_READY_TEXT, MESSAGE_SEND_BUTTON_TEXT];
const isActionBar = (el) => [...el.querySelectorAll('button')]
  .some((b) => BAR_TEXTS.includes(((b.innerText || '').trim().split('\\n')[0] || '').trim()));
const layerVisible = (el) => {
  const cs = getComputedStyle(el);
  if (cs.position !== 'fixed' || cs.pointerEvents === 'none') return false;
  if (cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') < 0.05) return false;
  const r = el.getBoundingClientRect();
  if (r.width < 8 || r.height < 8) return false;
  return r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0;
};
const hitsSelf = (el) => {
  const r = el.getBoundingClientRect();
  const cx = Math.min(Math.max(r.left + r.width / 2, 1), innerWidth - 1);
  const cy = Math.min(Math.max(r.top + r.height / 2, 1), innerHeight - 1);
  const hit = document.elementFromPoint(cx, cy);
  return !!hit && el.contains(hit);
};
const openSheet = () => [...document.querySelectorAll('div')]
  .filter((el) => layerVisible(el) && hitsSelf(el) && !isActionBar(el))
  .pop() || null;
const firstLine = (el) => (el.innerText || '').trim().split('\\n')[0].trim();
const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
// 弹层里一个 radio 选项的名字。label 整体的 innerText 是「选项名 + 尺寸说明 + 价格」连成一串
// （中间没有换行），选项名单独在最里层的那个节点上——取 label 里第一个有文字的叶子节点。
// 读选项 / 点选 / 回读选中项三处都走它，三者口径必须一致。
const radioName = (r) => {
  const lab = r.closest('label') || r.parentElement;
  if (!lab) return '';
  const leaf = [...lab.querySelectorAll('*')].find(
    (el) => el.children.length === 0 && (el.innerText || '').trim()
  );
  return leaf ? firstLine(leaf) : '';
};
"""
)

_SHEET_OPEN_JS = "() => {" + _PRELUDE + "return !!openSheet();}"

_SHEET_TEXT_JS = (
    "() => {" + _PRELUDE + "const s = openSheet(); return s ? (s.innerText || '').trim().slice(0, 400) : '';}"
)

#: 弹层内的候选条目（按首行文案去重）。条目可能是 li / p / label / h3，一律扫一遍。
_SHEET_ITEMS_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return [];
    return [...new Set([...s.querySelectorAll('li, p, label, h3')].map(firstLine).filter(Boolean))];
}"""
)

#: 弹层里的**可选项**：条目都是 radio，取其 label 的首行文案即选项名。
#: 比扫 li/p/label 文本可靠得多——后者会把同一选项的不同嵌套层各收一遍
#: （「ゆうパケットプラス」和「ゆうパケットプラス24cm×17cm以内」），也会混进标题与注意事项。
_SHEET_OPTIONS_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return [];
    const names = [...s.querySelectorAll('input[type=radio]')].map(radioName).filter(Boolean);
    return [...new Set(names)];
}"""
)

#: 在弹层里按选项名找到那个 radio 并点它本身（React 的 radio onChange 认的就是 click）。
#: 不按「文案命中的最深元素」去点：那要靠事件冒泡到 label，点没点中只能事后猜。
_SHEET_CLICK_JS = (
    "(name) => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return false;
    const r = [...s.querySelectorAll('input[type=radio]')].find((x) => radioName(x) === name);
    if (!r) return false;
    r.click();
    return true;
}"""
)

#: 弹层里每个选项的整行原文 + 是否禁用。选项名之外的东西（「※ネコポス利用不可」这类限制、
#: 「税込50円」这类附加费）不在 label 的首个文字节点里，而在同一行的其它节点上——
#: 所以从 radio 往上取「只包含这一个 radio 的最外层祖先」当这一行。
_SHEET_OPTION_ROWS_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return [];
    const radioCount = (el) => el.querySelectorAll('input[type=radio]').length;
    return [...s.querySelectorAll('input[type=radio]')].map((r) => {
      let row = r;
      while (row.parentElement && row.parentElement !== s && radioCount(row.parentElement) === 1) {
        row = row.parentElement;
      }
      return {name: radioName(r), text: (row.innerText || '').trim(), disabled: !!r.disabled};
    }).filter((x) => x.name);
}"""
)

#: 弹层里当前**实际选中**的选项名（点选之后按文本回读核对用）
_SHEET_CHECKED_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return [];
    return [...s.querySelectorAll('input[type=radio]')].filter((r) => r.checked).map(radioName);
}"""
)

#: 点弹层底部的「OK」确认选择（禁用状态说明还没选中任何条目）
_SHEET_OK_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return false;
    const ok = [...s.querySelectorAll('button')]
      .filter((b) => (b.innerText || '').trim() === 'OK' && !b.disabled).pop();
    if (!ok) return false;
    ok.click();
    return true;
}"""
)

_SHEET_CLOSE_JS = (
    "() => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return true;
    const img = s.querySelector('img[alt="閉じるボタン"]');
    const btn = img ? (img.closest('button') || img) : null;
    if (!btn) return false;
    btn.click();
    return true;
}"""
)

#: 点开某个表单行的选择弹层（h3 标题 → 冒泡到行容器）
_OPEN_ROW_JS = (
    "(label) => {"
    + _PRELUDE
    + """
    const hits = [...document.querySelectorAll('h3, p, span, label')].filter((el) => {
      const t = (el.innerText || '').trim();
      return vis(el) && t.split('\\n')[0].trim() === label && t.length < 40;
    });
    if (!hits.length) return false;
    hits[hits.length - 1].click();
    return true;
}"""
)

#: 当前页面上可见按钮的文案 + 禁用状态（判定提交按钮是否就绪）
_BUTTONS_JS = (
    "() => {"
    + _PRELUDE
    + """
    return [...document.querySelectorAll('button')].filter(vis).map((b) => ({
      text: (b.innerText || '').trim().replace(/\\s+/g, ' '),
      disabled: !!b.disabled,
    })).filter((b) => b.text);
}"""
)

#: 按文案点页面主体（非弹层）里的按钮，取可见的最后一个
_CLICK_BUTTON_JS = (
    "(text) => {"
    + _PRELUDE
    + """
    const b = [...document.querySelectorAll('button')]
      .filter((x) => vis(x) && !x.disabled && (x.innerText || '').trim().replace(/\\s+/g, ' ') === text)
      .pop();
    if (!b) return false;
    b.click();
    return true;
}"""
)


# ── Python 侧包装 ────────────────────────────────────────────────────── #

async def wait_ready(page: Any, page_load_timeout_ms: int = DEFAULT_PAGE_LOAD_TIMEOUT_MS) -> None:
    try:
        await page.wait_for_load_state("networkidle", timeout=page_load_timeout_ms)
    except Exception:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=page_load_timeout_ms)
        except Exception:
            pass
    # 正文是 SSR 的，但按钮的禁用态要等 React 水合后才准
    await page.wait_for_timeout(2500)


async def assert_trade_page(page: Any) -> str:
    """确认交易页打开成功，返回正文（供上层解析）。"""
    body = ""
    try:
        body = await page.inner_text("body")
    except Exception:
        pass
    if NOT_FOUND_MARK in body:
        raise RuntimeError("雅虎交易页打不开（商品可能已删除，或账号掉登录）")
    if "商品ID" not in body:
        raise RuntimeError("雅虎交易页未加载出交易信息，页面结构可能已变更")
    return body


async def sheet_is_open(page: Any) -> bool:
    try:
        return bool(await page.evaluate(_SHEET_OPEN_JS))
    except Exception:
        return False


async def sheet_items(page: Any) -> List[str]:
    try:
        return await page.evaluate(_SHEET_ITEMS_JS) or []
    except Exception:
        return []


async def sheet_options(page: Any) -> List[str]:
    """当前弹层的可选项名（按 radio 读；没有 radio 的弹层返回空表）。"""
    try:
        return await page.evaluate(_SHEET_OPTIONS_JS) or []
    except Exception:
        return []


_NOTE_RE = re.compile(r"※[^\n]+")
_FEE_RE = re.compile(r"税込\s*([0-9,]+)\s*円")
#: 「※ネコポス利用不可」→ ネコポス。多项时雅虎用「・」「、」分隔
_UNAVAILABLE_RE = re.compile(r"※\s*(.+?)(?:は|の)?(?:ご)?利用不可")


def _parse_option_row(text: str, disabled: bool) -> Dict[str, Any]:
    notes = [n.strip() for n in _NOTE_RE.findall(text or "")]
    unavailable: List[str] = []
    for note in notes:
        m = _UNAVAILABLE_RE.search(note)
        if m:
            unavailable += [t.strip() for t in re.split(r"[・、/／,，]", m.group(1)) if t.strip()]
    m = _FEE_RE.search(text or "")
    return {
        "notes": notes,
        # 这一项自己标的价格（尺寸是运费，発送場所是附加费，如集荷的 税込50円）
        "fee": int(m.group(1).replace(",", "")) if m else None,
        "disabled": bool(disabled),
        # 雅虎注明「不能配这些」的另一行的选项名（発送場所「※ネコポス利用不可」→ ["ネコポス"]）
        "unavailable_for": unavailable,
    }


async def sheet_option_details(page: Any) -> Dict[str, Dict[str, Any]]:
    """当前弹层每个选项的附加信息：``{选项名: {notes, fee, disabled, unavailable_for}}``。"""
    try:
        rows = await page.evaluate(_SHEET_OPTION_ROWS_JS) or []
    except Exception:
        return {}
    return {r["name"]: _parse_option_row(r.get("text") or "", r.get("disabled")) for r in rows}


def conflicts_with(detail: Optional[Dict[str, Any]], other: str) -> bool:
    """``detail`` 这个选项是否被雅虎注明不能和 ``other``（另一行选中的项）一起用。"""
    target = (other or "").strip()
    if not target or not detail:
        return False
    return any(t == target or t in target or target in t for t in detail.get("unavailable_for") or [])


async def sheet_click(page: Any, name: str) -> bool:
    return bool(await page.evaluate(_SHEET_CLICK_JS, name))


async def sheet_checked(page: Any) -> List[str]:
    """当前弹层里实际选中的选项名（按 radio 回读）。"""
    return await page.evaluate(_SHEET_CHECKED_JS) or []


async def sheet_ok(page: Any) -> bool:
    return bool(await page.evaluate(_SHEET_OK_JS))


async def sheet_text(page: Any) -> str:
    """当前打开那一层的正文（出错时回报用）；没有打开的弹层返回空串。"""
    try:
        return await page.evaluate(_SHEET_TEXT_JS) or ""
    except Exception:
        return ""


async def confirm_sheet(page: Any, *, timeout_ms: int = 5000) -> bool:
    """按弹层的「OK」确认选择，等它自己收起。OK 不可点返回 False。

    先等 OK 生效再考虑点 ×：× 是「放弃这次选择」，抢在 OK 生效前点下去，
    刚换的配送会社 / 尺寸可能一起退回去。
    """
    if not await sheet_ok(page):
        return False
    waited = 0
    while waited < timeout_ms and await sheet_is_open(page):
        await page.wait_for_timeout(300)
        waited += 300
    await page.wait_for_timeout(600)
    await close_sheet(page)
    return True


async def close_sheet(page: Any, *, timeout_ms: int = 4000) -> bool:
    """关掉当前弹层（用于只读侦察完选项后收尾，避免挡住后续元素）。"""
    if not await sheet_is_open(page):
        return True
    await page.evaluate(_SHEET_CLOSE_JS)
    waited = 0
    while waited < timeout_ms:
        if not await sheet_is_open(page):
            return True
        await page.wait_for_timeout(300)
        waited += 300
    return False


async def open_row_sheet(page: Any, label: str, *, element_timeout_ms: int) -> None:
    """点开某个表单行的选择弹层，等它真的展开。

    ⚠️ 上一个弹层**必须先真正关掉**。``sheet_is_open`` 只判断「页面上有没有 bottom:0 的层」，
    分不清那是旧层还是新层——旧层没关掉的话，下面的等待循环会立刻把它当成「新层已展开」
    并返回，调用方接着就在**错误的弹层**上读选项、点条目。在发货流程里这意味着尺寸选错，
    而尺寸决定了配送コード，发行后不能改，运费差额会后续补收。
    所以关不掉就直接报错，绝不带着不确定往下走。
    """
    if await sheet_is_open(page):
        if not await close_sheet(page):
            left = " / ".join((await sheet_text(page)).split("\n"))[:300]
            raise RuntimeError(
                f"打开「{label}」前，上一个选择弹层没能关闭；继续操作会选到错误的弹层，已中止。"
                f"请重新打开该交易页后重试。（未关闭的弹层：{left or '读不出内容'}）"
            )
    if not await page.evaluate(_OPEN_ROW_JS, label):
        raise RuntimeError(f"交易页未找到「{label}」这一行")
    waited = 0
    while waited < element_timeout_ms:
        if await sheet_is_open(page):
            await page.wait_for_timeout(600)
            return
        await page.wait_for_timeout(300)
        waited += 300
    raise RuntimeError(f"「{label}」选择弹层未在 {element_timeout_ms}ms 内展开")


async def visible_buttons(page: Any) -> List[Dict[str, Any]]:
    try:
        return await page.evaluate(_BUTTONS_JS) or []
    except Exception:
        return []


async def click_button(page: Any, text: str) -> bool:
    return bool(await page.evaluate(_CLICK_BUTTON_JS, text))


async def find_button(page: Any, text: str) -> Optional[Dict[str, Any]]:
    for btn in await visible_buttons(page):
        if btn.get("text") == text:
            return btn
    return None


async def submit_button_state(page: Any) -> Dict[str, Any]:
    """发货表单提交按钮的状态：``{text, ready}``。

    必填项没齐时按钮文案是「発送情報を入力してください」且 disabled；齐了会变成
    「配送コードを表示する」且可点——文案变化本身就是「表单已就绪」的判定依据。
    """
    for btn in await visible_buttons(page):
        text = btn.get("text") or ""
        if text in (SHIP_SUBMIT_PENDING_TEXT, SHIP_SUBMIT_READY_TEXT):
            return {
                "text": text,
                "ready": text == SHIP_SUBMIT_READY_TEXT and not btn.get("disabled"),
            }
    return {"text": None, "ready": False}
