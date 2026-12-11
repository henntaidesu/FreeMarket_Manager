# -*- coding: utf-8 -*-
"""
商品类型表（一行 = 一个商品类型）

各平台的分类配置统一存成「按钮位置数组」：出品时在该平台的分类弹层里逐级点第 N 个条目。
每一级也可以写分类名文本（如 "PCパーツ"），那一级就按名称点，数字与文本可混排。
层级数不固定（数组多长就点几级），所以不再有 1/2/3 级的固定列。
"""

import json
import re
import unicodedata
from typing import Dict, Any, List, Optional, Sequence, Union
from ...base_model import BaseModel

#: 位置下标从 1 起（与页面 DOM 的 nth 语义一致）
POSITION_MIN = 1

#: 平台 → 存该平台位置数组的列名。新增平台时只加一列 + 在这里登记一项。
PLATFORM_POSITION_COLUMNS = {
    'mercari': 'mercari_category_positions',
    'yahoo': 'yahoo_category_positions',
}

#: 一级 = 纯数字（按位置点第 N 项）或分类名文本（按名称点）
CategoryLevel = Union[int, str]

_LIST_NO_RE = re.compile(r"^\s*\d+[.)]\s+")
_MD_LINK_RE = re.compile(r"^\[(.*)\]\([^)]*\)$")
_ARROW_SUFFIX_RE = re.compile(r"\s*\(\s*→[^)]*\)\s*$")


def clean_level_text(raw: Any) -> str:
    """一级的录入文本去掉粘贴带来的外壳：列表序号「1. 」、Markdown 链接、「(→ jp.mercari.com)」。"""
    text = str(raw if raw is not None else "").strip()
    text = _LIST_NO_RE.sub("", text, count=1).strip()
    m = _MD_LINK_RE.match(text)
    if m:
        text = m.group(1).strip()
    return _ARROW_SUFFIX_RE.sub("", text).strip()


def normalize_level_name(text: Any) -> str:
    """按名称比对用：NFKC + 去掉所有空白（全角/半角、换行差异不算不同）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def _parse_level(raw: Any) -> Optional[CategoryLevel]:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return max(POSITION_MIN, raw)
    text = clean_level_text(raw)
    if not text:
        return None
    if text.isdigit():
        return max(POSITION_MIN, int(text))
    return text


def dump_positions(positions: Optional[Sequence[Any]]) -> Optional[str]:
    """位置数组 → 落库文本；空数组存 NULL，好让 SQL 直接筛「未配置」。"""
    cleaned = [lv for lv in (_parse_level(raw) for raw in positions or []) if lv is not None]
    return json.dumps(cleaned, ensure_ascii=False) if cleaned else None


def load_positions(raw: Any) -> List[CategoryLevel]:
    """落库文本 → 位置数组（数字 / 分类名混排）；脏数据一律当「未配置」，不让出品链路炸在解析上。"""
    if isinstance(raw, (list, tuple)):
        parsed: Any = raw
    else:
        text = (raw or "").strip() if isinstance(raw, str) else ""
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return []
    if not isinstance(parsed, list):
        return []
    return [lv for lv in (_parse_level(x) for x in parsed) if lv is not None]


class ProductTypeCategoryMappingModel(BaseModel):
    """商品类型映射（独立模块，不依赖外部表）"""

    @classmethod
    def get_table_name(cls) -> str:
        return "product_type_category_mappings"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            'mapping_id': {
                'type': 'TEXT',
                'primary_key': True,
                'not_null': True,
            },
            'product_type': {
                'type': 'TEXT',
                'not_null': True,
                'default': None,
            },
            # 煤炉出品：分类页里逐级点第 N 个 `<a>`，如 "[2,7,1]"
            'mercari_category_positions': {
                'type': 'TEXT',
                'not_null': False,
                'default': None,
            },
            # 雅虎出品：分类弹层里逐级点第 N 个条目，如 "[8,2,5,1]"
            'yahoo_category_positions': {
                'type': 'TEXT',
                'not_null': False,
                'default': None,
            },
            # ヤフオク!出品：分类 ID（如 "27817"），出品时用 topsubmit?category= 直接预选。
            # 与上面两列不同：ヤフオク的分类页能按 ID 定位，不需要逐级点选。
            'yahoo_auction_category_id': {
                'type': 'TEXT',
                'not_null': False,
                'default': None,
            },
            'description': {
                'type': 'TEXT',
                'not_null': False,
                'default': None,
            },
            'created_at': {
                'type': 'DATETIME',
                'not_null': False,
                'default': 'CURRENT_TIMESTAMP',
            },
        }

    @classmethod
    def get_indexes(cls) -> List[Dict[str, Any]]:
        return [
            {
                'name': 'idx_ptcm_product_type',
                'columns': ['product_type'],
                'unique': False,
            },
        ]

    @classmethod
    def find_by_pair(cls, product_type: str, mapping_id: str):
        result = cls.find_all(
            where="product_type = ? AND mapping_id = ?",
            params=(product_type, mapping_id),
            limit=1
        )
        return result[0] if result else None

    @classmethod
    def positions_for(cls, mapping_id: Any, platform: str) -> List[CategoryLevel]:
        """某商品类型在某平台的分类点选路径；未配置 / 未知平台一律返回空数组。"""
        column = PLATFORM_POSITION_COLUMNS.get((platform or "").strip() or "mercari")
        if not column or not mapping_id:
            return []
        rows = cls.find_all(where="mapping_id = ?", params=(str(mapping_id),), limit=1)
        if not rows:
            return []
        return load_positions(rows[0].to_dict().get(column))

    @classmethod
    def auction_category_id_for(cls, mapping_id: Any) -> str:
        """某商品类型的ヤフオク分类 ID；未配置返回空串。"""
        if not mapping_id:
            return ""
        rows = cls.find_all(where="mapping_id = ?", params=(str(mapping_id),), limit=1)
        if not rows:
            return ""
        return normalize_auction_category_id(rows[0].to_dict().get("yahoo_auction_category_id"))


def normalize_auction_category_id(raw: Any) -> str:
    """ヤフオク分类 ID（纯数字）；解析不出返回空串 = 未配置。

    也接受直接粘贴的分类页地址（``…/category/list/27817/`` 或 ``?category=27817``），取其中的数字。
    """
    text = str(raw if raw is not None else "").strip()
    if not text:
        return ""
    if text.isdigit():
        return text
    m = re.search(r"(?:category[=/]|/list/)(\d+)", text)
    return m.group(1) if m else ""
