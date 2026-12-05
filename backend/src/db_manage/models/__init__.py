# -*- coding: utf-8 -*-
"""表模型包 —— 按前端页面分类到子文件夹后，在此聚合重新导出，
保持 ``from ..models import XxxModel`` 等旧导入不变。"""

from .system.category import CategoryModel
from .system.warehouse import WarehouseModel
from .system.product_type import ProductTypeModel
from .system.transaction import TransactionModel
from .system.user import UserModel
from .system.role import RoleModel
from .system.sso_identity import SsoIdentityModel
from .system.cost_record import CostRecordModel
from .system.cost_expense import CostExpenseModel
from .system.settlement_record import SettlementRecordModel
from .system.pending_settlement_item import PendingSettlementItemModel
from .system.settlement_fixed_fee import SettlementFixedFeeModel
from .system.product_type_category_mapping import ProductTypeCategoryMappingModel
from .system.yahoo_category_mapping import YahooCategoryMappingModel
from .system.config_entry import ConfigEntryModel
from .system.image_asset import ImageAssetModel
from .system.geo_boundary import GeoBoundaryModel
from .system.talk_script import TalkScriptModel
from .system.title_keyword import TitleKeywordModel
from .system.system_log import SystemLogModel
from .system.task_queue import TaskQueueModel
from .inventory.inventory import InventoryModel
from .inventory.image_embedding import ImageEmbeddingModel
from .inventory.image_hash import ImageHashModel
from .inventory.inventory_batch import InventoryBatchModel
from .inventory.inventory_old import InventoryOldModel, InventoryBatchOldModel
from .inventory.inbound_shipment import InboundShipmentModel
from .inventory.inbound_shipment_line import InboundShipmentLineModel
from .inventory.inbound_receipt import InboundReceiptModel
from .inventory.inventory_manual_outbound import InventoryManualOutboundModel
from .inventory.inventory_series import InventorySeriesModel
from .inventory.inventory_series_item import InventorySeriesItemModel
from .orders.order import OrderModel
from .orders.order_note import OrderNoteModel
from .orders.order_outbound_line import OrderOutboundLineModel
from .orders.delivery_destination import DeliveryDestinationModel
from .orders.delivery_office import DeliveryOfficeModel
from .on_sale_items.on_sale_item import OnSaleItemModel
from .purchases.purchase_item import PurchaseItemModel
from .purchases.proxy_user import ProxyUserModel
from .todos.todo_item import TodoItemModel
from .todos.transaction_message import TransactionMessageModel
from .notifications.notification import NotificationModel
from .notifications.bundle_purchase_request import BundlePurchaseRequestModel
from .notifications.desired_price_offer import DesiredPriceOfferModel
from .shop_accounts.shop_account import ShopAccountModel
from .shop_accounts.yahoo_app_token import YahooAppTokenModel
from .shop_accounts.return_address import ShopAccountReturnAddressModel
from .memos.memo import MemoModel
from .calendar.calendar_event import CalendarEventModel
from .gotion.gotion_table import GotionTableModel
from .gotion.gotion_column import GotionColumnModel
from .gotion.gotion_row import GotionRowModel

__all__ = [
    'CategoryModel',
    'WarehouseModel',
    'ProductTypeModel',
    'InventoryModel',
    'TransactionModel',
    'UserModel',
    'RoleModel',
    'SsoIdentityModel',
    'CostRecordModel',
    'CostExpenseModel',
    'SettlementRecordModel',
    'PendingSettlementItemModel',
    'SettlementFixedFeeModel',
    'OrderModel',
    'ShopAccountModel',
    'YahooAppTokenModel',
    'ShopAccountReturnAddressModel',
    'OnSaleItemModel',
    'PurchaseItemModel',
    'ProxyUserModel',
    'OrderNoteModel',
    'OrderOutboundLineModel',
    'DeliveryDestinationModel',
    'DeliveryOfficeModel',
    'ProductTypeCategoryMappingModel',
    'YahooCategoryMappingModel',
    'ConfigEntryModel',
    'ImageAssetModel',
    'GeoBoundaryModel',
    'TodoItemModel',
    'TransactionMessageModel',
    'NotificationModel',
    'BundlePurchaseRequestModel',
    'DesiredPriceOfferModel',
    'MemoModel',
    'CalendarEventModel',
    'TalkScriptModel',
    'TitleKeywordModel',
    'SystemLogModel',
    'TaskQueueModel',
    'GotionTableModel',
    'GotionColumnModel',
    'GotionRowModel',
    'ImageEmbeddingModel',
    'ImageHashModel',
    'InventoryBatchModel',
    'InventoryOldModel',
    'InventoryBatchOldModel',
    'InventorySeriesModel',
    'InventorySeriesItemModel',
    'InboundShipmentModel',
    'InboundShipmentLineModel',
    'InboundReceiptModel',
    'InventoryManualOutboundModel',
]
