# -*- coding: utf-8 -*-
"""结算固定费表模型

每次结算都扣除的费用（名称/数量/单价/币种）。与待结算物品不同，保存结算时不绑定、
不消耗：一直留在这里，下一次结算照样带入。结算当时的那份清单作为快照存进
settlement_records（沿用 consumables_json 列），之后改动这里不影响已有结算。
"""

from typing import Dict, Any
from ...base_model import BaseModel


class SettlementFixedFeeModel(BaseModel):
    """结算固定费表"""

    @classmethod
    def get_table_name(cls) -> str:
        return "settlement_fixed_fees"

    @classmethod
    def get_fields(cls) -> Dict[str, Dict[str, Any]]:
        return {
            'id': {
                'type': 'INTEGER',
                'primary_key': True,
                'autoincrement': True,
                'not_null': True,
            },
            'name': {'type': 'TEXT', 'not_null': True, 'default': None},
            'quantity': {'type': 'INTEGER', 'not_null': True, 'default': 0},
            # 人民币单价带小数，故用 REAL
            'unit_price': {'type': 'REAL', 'not_null': True, 'default': 0},
            'currency': {'type': 'TEXT', 'not_null': True, 'default': "'JPY'"},
            'operator': {'type': 'TEXT', 'not_null': False, 'default': None},
            'created_at': {
                'type': 'DATETIME',
                'not_null': False,
                'default': 'CURRENT_TIMESTAMP',
            },
        }
