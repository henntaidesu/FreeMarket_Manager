# -*- coding: utf-8 -*-
"""派送局 / 营业所 → 住所。两家的局详情页都免登录、服务端渲染。

- 日本郵便：查询页「お問い合わせ窓口局」表「配達」那一行链到
  ``https://www.post.japanpost.jp/cgi-shiten_search/syousai.php?id=200121742830``，
  详情页正文 ``<p>〒812-8799<br>福岡県福岡市博多区大井１－３－２６</p>``（实测博多北郵便局）。
- ヤマト：履历里营业所名链到 ``sneko2…Sngp?…&JC=028401``（Windows-31J），表格里
  ``<th>住所</th><td>〒221-0863　神奈川県横浜市神奈川区羽沢町８９１</td>``（实测 JC=028401）。
"""

from __future__ import annotations

import re
from typing import Optional

from ._common import http_get, text_of

YAMATO_OFFICE_URL = "http://sneko2.kuronekoyamato.co.jp/sneko2/Sngp?ID=NET_C&JC={code}&DN=&MD=&F=2"
JAPAN_POST_OFFICE_URL = "https://www.post.japanpost.jp/cgi-shiten_search/syousai.php?id={id}"


def yamato_office_address(code: str) -> Optional[str]:
    page = http_get(YAMATO_OFFICE_URL.format(code=code))
    m = re.search(r"<th[^>]*>\s*住所\s*</th>\s*<td[^>]*>(.*?)</td>", page, re.S | re.I)
    return text_of(m.group(1)) or None if m else None


def japan_post_office_address(office_id: str) -> Optional[str]:
    page = http_get(JAPAN_POST_OFFICE_URL.format(id=office_id))
    m = re.search(r"〒\s*\d{3}-\d{4}\s*<br\s*/?>\s*(.*?)</p>", page, re.S | re.I)
    return text_of(m.group(1)) or None if m else None
