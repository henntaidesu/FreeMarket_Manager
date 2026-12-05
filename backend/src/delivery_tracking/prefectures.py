# -*- coding: utf-8 -*-
"""都道府县名归一化：任意一段日文地址 / 県名 → 47 个全称之一。"""

from __future__ import annotations

from typing import Optional

PREFECTURES = (
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
)

#: 不带「都府県」的短名 → 全称（北海道本身就是全称）
_SHORT = {p[:-1] if p != "北海道" else p: p for p in PREFECTURES}


def prefecture_of(text: Optional[str]) -> Optional[str]:
    """在文本里找第一个都道府县名（全称优先，其次短名，且必须出现在开头附近）。

    日本郵便 的「県名等」列本身就是 ``福岡県``；ヤマト 营业所住所是 ``〒xxx-xxxx　神奈川県横浜市…``。
    短名只认**开头**（去掉邮编后），否则「京都」会在「東京都」里被误认。
    """
    s = (text or "").strip()
    if not s:
        return None
    best = None
    for p in PREFECTURES:
        i = s.find(p)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, p)
    if best:
        return best[1]
    head = s.lstrip("〒0123456789-－‐ 　")
    for short, full in _SHORT.items():
        if head.startswith(short):
            return full
    return None
