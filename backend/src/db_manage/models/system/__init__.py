# -*- coding: utf-8 -*-
"""系统管理页（库存记录 / 包材 / 仓库 / 分类 / 商品类型映射 / 话术 / 日志 / 账号 / 配置）相关表模型。"""

from .transaction import TransactionModel
from .cost_record import CostRecordModel
from .cost_expense import CostExpenseModel
from .settlement_record import SettlementRecordModel
from .pending_settlement_item import PendingSettlementItemModel
from .settlement_fixed_fee import SettlementFixedFeeModel
from .warehouse import WarehouseModel
from .category import CategoryModel
from .product_type import ProductTypeModel
from .product_type_category_mapping import ProductTypeCategoryMappingModel
from .yahoo_category_mapping import YahooCategoryMappingModel
from .talk_script import TalkScriptModel
from .title_keyword import TitleKeywordModel
from .system_log import SystemLogModel
from .task_queue import TaskQueueModel
from .user import UserModel
from .role import RoleModel
from .sso_identity import SsoIdentityModel
from .config_entry import ConfigEntryModel
from .image_asset import ImageAssetModel
from .geo_boundary import GeoBoundaryModel

__all__ = [
    "TransactionModel",
    "CostRecordModel",
    "CostExpenseModel",
    "SettlementRecordModel",
    "PendingSettlementItemModel",
    "SettlementFixedFeeModel",
    "WarehouseModel",
    "CategoryModel",
    "ProductTypeModel",
    "ProductTypeCategoryMappingModel",
    "YahooCategoryMappingModel",
    "TalkScriptModel",
    "TitleKeywordModel",
    "SystemLogModel",
    "TaskQueueModel",
    "UserModel",
    "RoleModel",
    "SsoIdentityModel",
    "ConfigEntryModel",
    "ImageAssetModel",
    "GeoBoundaryModel",
]
