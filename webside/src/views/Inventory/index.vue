<template>
  <div :class="{ 'listing-pick-mode-active': listingPickMode }">
    <!-- 历史库存：同一个页面读 inventory_old 归档表，只能看不能改 -->
    <el-alert v-if="archive" :title="t('inventory.archiveNotice')" type="info" :closable="false" show-icon class="archive-notice" />
    <el-card shadow="never" class="search-card search-card--sticky" :class="{ 'search-card--ios': isIOS }">
      <div class="search-row">
        <div class="search-left-group">
          <el-input
            v-model="keyword"
            class="search-keyword"
            clearable
            prefix-icon="Search"
            @change="load"
          />
          <el-cascader
            v-model="filterCategoryPath"
            :options="categoryCascaderOptions"
            :props="categoryCascaderProps"
            :show-all-levels="false"
            :placeholder="t('inventory.allCategories')"
            popper-class="product-type-cascader-popper"
            clearable
          />
          <el-cascader
            v-model="filterWarehousePath"
            :options="warehouseCascaderOptionsWithDefault"
            :props="warehouseCascaderProps"
            :show-all-levels="false"
            :placeholder="t('inventory.warehouseShelfNamePlaceholder')"
            popper-class="product-type-cascader-popper"
            clearable
            @change="handleFilterWarehouseChange"
          />
          <el-select
            v-model="filterProductType"
            :placeholder="t('inventory.productType')"
            clearable
            @change="handleFilterProductTypeChange"
          >
            <el-option
              v-for="opt in productTypeCascaderOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
          <el-select v-model="filterOwnerUserId" :placeholder="t('inventory.allOwners')" clearable @change="load">
            <el-option v-for="u in ownerUsers" :key="u.id" :label="u.display_name || u.username" :value="u.id" />
          </el-select>
          <el-select v-model="filterSeriesId" :placeholder="t('inventory.allSeries')" clearable @change="load">
            <el-option v-for="s in seriesOptions" :key="s.id" :label="`${s.name} (${s.item_count})`" :value="s.id" />
          </el-select>
          <!-- 开关式筛选：单独占一行 -->
          <div class="search-chips">
            <div
              class="search-filter-chip"
              :class="{ 'search-filter-chip--active': hideNoWarehouseSlot }"
              role="button"
              tabindex="0"
              @click="hideNoWarehouseSlot = !hideNoWarehouseSlot"
              @keyup.enter="hideNoWarehouseSlot = !hideNoWarehouseSlot"
            >{{ t('inventory.hideNoStock') }}</div>
            <div
              class="search-filter-chip"
              :class="{ 'search-filter-chip--active': viewNoImageOnly }"
              role="button"
              tabindex="0"
              @click="viewNoImageOnly = !viewNoImageOnly"
              @keyup.enter="viewNoImageOnly = !viewNoImageOnly"
            >{{ t('inventory.viewNoImageOnly') }}</div>
            <div
              class="search-filter-chip"
              :class="{ 'search-filter-chip--active': viewCombinedOnly }"
              role="button"
              tabindex="0"
              @click="viewCombinedOnly = !viewCombinedOnly"
              @keyup.enter="viewCombinedOnly = !viewCombinedOnly"
            >{{ t('inventory.viewCombinedOnly') }}</div>
            <div
              class="search-filter-chip"
              :class="{ 'search-filter-chip--active': viewAutoListingOnly }"
              role="button"
              tabindex="0"
              @click="viewAutoListingOnly = !viewAutoListingOnly"
              @keyup.enter="viewAutoListingOnly = !viewAutoListingOnly"
            >{{ t('inventory.viewAutoListingOnly') }}</div>
          </div>
        </div>
        <div class="search-actions">
          <template v-if="!listingPickMode">
            <template v-if="$can('inventory:inbound')">
              <el-button type="success" :disabled="archive" @click="openBarcodeInbound">{{ t('inventory.barcodeInbound') }}</el-button>
              <el-button type="success" plain :disabled="archive" @click="openNoCodeInbound">{{ t('inventory.noCodeInbound') }}</el-button>
            </template>
            <el-button type="primary" plain @click="openBarcodeSearch">{{ t('inventory.barcodeSearch') }}</el-button>
            <el-button type="primary" plain :disabled="archive" @click="openImageSearch">{{ t('inventory.imageSearch') }}</el-button>
            <el-button
              v-if="$can('inventory:warehouse') || $can('inventory:series') || $can('inventory:combine')"
              :disabled="archive"
              @click="enterListingPickMode()"
            >{{ t('inventory.multiSelect') }}</el-button>
          </template>
          <template v-else>
            <span class="listing-pick-count">{{ t('inventory.selectedCount', { count: listingPickIds.size }) }}</span>
            <el-button v-if="$can('inventory:warehouse')" type="primary" :disabled="!listingPickIds.size" @click="openBatchWarehouseDialog">
              {{ t('inventory.batchChangeWarehouse') }}
            </el-button>
            <el-button v-if="$can('inventory:series')" type="primary" :disabled="!listingPickIds.size" @click="openSeriesDialog">
              {{ t('inventory.seriesAdd') }}
            </el-button>
            <el-button v-if="$can('inventory:combine')" type="primary" :disabled="!listingPickIds.size" @click="confirmListingPick">
              {{ t('inventory.combinedProduct') }}
            </el-button>
            <el-button @click="exitListingPickMode">{{ t('inventory.cancelSelection') }}</el-button>
          </template>
        </div>
      </div>
    </el-card>

    <!-- 库存统计卡片（全库汇总，不随上面的筛选变化）；手机端不展示 -->
    <el-card v-if="!isMobile" class="stats-card" shadow="never">
      <div class="stat-grid">
        <div
          v-for="card in inventoryStatCards"
          :key="card.label"
          class="stat-card"
          :style="{ borderTopColor: card.color }"
        >
          <div class="stat-icon" :style="{ background: card.color + '20', color: card.color }">
            <el-icon size="20"><component :is="card.icon" /></el-icon>
          </div>
          <div class="stat-info">
            <div class="stat-value">{{ inventorySummary[card.key] ?? '-' }}</div>
            <div class="stat-label">{{ card.label }}</div>
          </div>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="table-card">
      <!-- 图片搜索结果模式提示条 -->
      <div v-if="imageSearchActive" class="image-search-banner">
        <el-tag type="primary" effect="light">{{ t('inventory.imageSearchResultCount', { count: list.length }) }}</el-tag>
        <el-button size="small" link type="primary" @click="clearImageSearch">{{ t('inventory.imageSearchClear') }}</el-button>
      </div>
      <div v-if="!isCardView" class="table-scroll">
      <el-table
        ref="inventoryTableRef"
        :data="pagedList"
        v-loading="loading"
        stripe
        row-key="id"
        :size="isMobile ? 'small' : 'default'"
        :row-class-name="rowClassName"
        @sort-change="onInventorySortChange"
        @expand-change="onInventoryExpandChange"
        @row-click="onTableRowClick"
      >
        <el-table-column type="expand" width="44">
          <template #default="{ row }">
            <div
              v-if="inventoryRowExpandShowsContent(row) || isInventoryExpandLoading(row)"
              class="inventory-expand-wrap"
              v-loading="isInventoryExpandLoading(row)"
            >
              <div v-if="getInventoryExpandRows(row).length" class="inventory-expand-section">
                <el-table
                  :data="getInventoryExpandRows(row)"
                  size="small"
                  border
                  class="inventory-expand-inner-table"
                >
                <el-table-column :label="t('inventory.itemId')" prop="item_id" min-width="130" align="center" />
                <el-table-column :label="t('inventory.itemTitle')" prop="name" min-width="220" align="left" show-overflow-tooltip />
                <el-table-column :label="t('inventory.seller')" prop="seller_name" min-width="120" align="center" show-overflow-tooltip />
                <el-table-column :label="t('inventory.priceYen')" width="90" align="center">
                  <template #default="{ row: r }">{{ Number(r.price || 0) }}</template>
                </el-table-column>
                <el-table-column :label="t('common.status')" width="110" align="center">
                  <template #default="{ row: r }">
                    <el-tag :type="onSaleStatusTagType(r.status)" size="small" effect="light">
                      {{ displayOnSaleStatus(r.status) }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="t('inventory.onSaleQuantity')" width="90" align="center">
                  <template #default="{ row: r }">{{ Number(r.inventory_on_sale_quantity ?? 0) }}</template>
                </el-table-column>
                <el-table-column :label="t('inventory.updateColumn')" width="150" align="center">
                  <template #default="{ row: r }">{{ formatUnixTs(r.updated) }}</template>
                </el-table-column>
                </el-table>
              </div>
              <div v-if="getInventoryOutboundExpandRows(row).length" class="inventory-expand-section">
                <div class="inventory-expand-section-title">{{ t('inventory.pendingOutboundProducts') }}</div>
                <el-table
                  :data="getInventoryOutboundExpandRows(row)"
                  size="small"
                  border
                  class="inventory-expand-inner-table"
                >
                  <el-table-column :label="t('inventory.orderNumber')" prop="order_no" min-width="140" align="left" show-overflow-tooltip />
                  <el-table-column :label="t('inventory.orderStatus')" width="110" align="center">
                    <template #default="{ row: line }">
                      <el-tag :type="orderStatusTagType(line.order_status)" size="small" effect="light">
                        {{ displayOrderStatus(line.order_status) }}
                      </el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column :label="t('common.type')" width="88" align="center">
                    <template #default="{ row: line }">{{ outboundLineKindLabel(line) }}</template>
                  </el-table-column>
                  <el-table-column :label="t('inventory.identifier')" prop="management_id" min-width="120" align="center" show-overflow-tooltip />
                  <el-table-column :label="t('inventory.pieces')" prop="quantity" width="72" align="center" />
                  <el-table-column :label="t('inventory.buyer')" prop="buyer_name" min-width="100" align="left" show-overflow-tooltip />
                  <el-table-column :label="t('inventory.orderAmountYen')" width="100" align="center">
                    <template #default="{ row: line }">{{ Number(line.order_amount || 0) }}</template>
                  </el-table-column>
                </el-table>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.managementId')" prop="id" width="100" align="center" header-align="center">
          <template #default="{ row }">
            <el-tooltip
              v-if="isInventoryAlertRow(row)"
              effect="dark"
              placement="top"
              :show-after="100"
              popper-class="inventory-alert-tooltip-popper"
            >
              <template #content>
                <div class="inventory-alert-tooltip-title">{{ t('inventory.alertReasonTitle') }}</div>
                <ul class="inventory-alert-tooltip-list">
                  <li v-for="(reason, i) in inventoryAlertReasons(row)" :key="i">{{ reason }}</li>
                </ul>
              </template>
              <span class="inventory-alert-id">
                <el-icon class="inventory-alert-icon"><WarningFilled /></el-icon>
                {{ row.mgmt_code || row.id }}
              </span>
            </el-tooltip>
            <span v-else>{{ row.mgmt_code || row.id }}</span>
            <div v-if="row.mgmt_code && row.mgmt_code !== String(row.id)" class="inventory-split-parent">#{{ row.id }}</div>
            <div v-if="row.split_parent_id" class="inventory-split-parent">
              {{ t('inventory.splitFrom') }} {{ row.split_parent_id }}
            </div>
            <div v-if="row.merged_from_ids?.length" class="inventory-split-parent">
              {{ t('inventory.mergedFrom') }} {{ row.merged_from_ids.join(', ') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="imageSearchActive" :label="t('inventory.matchScore')" width="86" align="center" header-align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="Number(row.match_score || 0) >= 0.8 ? 'success' : 'warning'" effect="light">
              {{ Math.round(Number(row.match_score || 0) * 100) }}%
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.productImage')" width="76" align="center" header-align="center">
          <template #default="{ row }">
            <el-image
              v-if="inventoryRowPrimaryImage(row)"
              class="order-thumb"
              :src="thumbUrl(inventoryRowPrimaryImage(row))"
              :preview-src-list="inventoryRowImages(row).length ? inventoryRowImages(row) : [inventoryRowPrimaryImage(row)]"
              :hide-on-click-modal="true"
              :preview-teleported="true"
              :z-index="4000"
              fit="cover"
              referrerpolicy="no-referrer"
              lazy
            >
              <template #error>
                <span class="thumb-fallback">-</span>
              </template>
            </el-image>
            <span v-else class="thumb-fallback">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.productNameCol')" min-width="130" align="left" header-align="left">
          <template #default="{ row }">
            <el-input
              v-if="isEditing(row, 'name')"
              v-model="editingValue"
              size="small"
              class="inline-input"
              @keyup.enter="saveInlineEdit(row, 'name')"
              @blur="saveInlineEdit(row, 'name')"
            />
            <div v-else class="editable-cell" @click="startInlineEdit(row, 'name')">
              <el-tag v-if="Number(row.is_combined || 0) === 1" size="small" type="success" effect="light">{{ t('inventory.combinedTag') }}</el-tag>
              <el-tag
                v-for="sr in row.series || []"
                :key="sr.id"
                size="small"
                type="info"
                effect="plain"
                class="inv-series-tag"
                :title="t('inventory.seriesFilterTip')"
                @click.stop="filterBySeries(sr.id)"
              >{{ sr.name }}</el-tag>
              {{ row.name || '-' }}
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.gameCategory')" width="120" align="center" header-align="center">
          <template #default="{ row }">
            <el-popover
              :visible="editingCategoryRowId === row.id"
              trigger="click"
              :disabled="listingPickMode || archive || !$can('inventory:edit')"
              placement="bottom-start"
              width="auto"
              popper-class="inline-edit-popover inline-edit-popover--cascader"
              @update:visible="(v) => { editingCategoryRowId = v ? row.id : null }"
            >
              <template #reference>
                <div class="editable-cell">{{ row.category_name || t('inventory.uncategorized') }}</div>
              </template>
              <el-cascader-panel
                :model-value="categoryCascaderPath(row.category_id)"
                :options="categoryCascaderOptionsWithNone"
                :props="categoryCascaderProps"
                @change="saveCategoryInlineFromPath(row, $event)"
              />
            </el-popover>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.productType')" width="120" align="center" header-align="center">
          <template #default="{ row }">
            <el-popover
              :visible="editingProductTypeRowId === row.id"
              trigger="click"
              :disabled="listingPickMode || archive"
              placement="bottom-start"
              width="auto"
              popper-class="inline-edit-popover inline-edit-popover--cascader"
              @update:visible="(v) => { editingProductTypeRowId = v ? row.id : null }"
            >
              <template #reference>
                <div class="editable-cell">{{ displayProductTypeName(row) || '-' }}</div>
              </template>
              <el-select
                :model-value="row.product_type_id"
                clearable
                class="inline-product-type-select"
                :placeholder="t('inventory.pleaseSelectProductType')"
                @change="saveProductTypeInline(row, $event)"
              >
                <el-option
                  v-for="opt in productTypeCascaderOptions"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                >
                  <span>{{ opt.label }}</span>
                  <el-tag v-if="opt.mercariReady === false" size="small" type="info" class="pt-platform-flag">
                    {{ t('inventory.mercariUnmapped') }}
                  </el-tag>
                  <el-tag v-if="opt.yahooReady === false" size="small" type="info" class="pt-platform-flag">
                    {{ t('inventory.yahooUnmapped') }}
                  </el-tag>
                </el-option>
              </el-select>
            </el-popover>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.productOwner')" width="120" align="center" header-align="center">
          <template #default="{ row }">
            <el-popover
              :visible="editingOwnerRowId === row.id"
              trigger="click"
              :disabled="listingPickMode || archive"
              placement="bottom-start"
              :width="200"
              popper-class="inline-edit-popover"
              @update:visible="(v) => { editingOwnerRowId = v ? row.id : null }"
            >
              <template #reference>
                <div class="editable-cell">{{ displayOwnerName(row) || '-' }}</div>
              </template>
              <el-scrollbar max-height="240px">
                <div class="inline-edit-option" :class="{ 'is-active': !row.owner_user_id }" @click="saveOwnerInline(row, null)">—</div>
                <div v-for="u in ownerUsers" :key="u.id" class="inline-edit-option" :class="{ 'is-active': row.owner_user_id === u.id }" @click="saveOwnerInline(row, u.id)">{{ u.display_name || u.username }}</div>
              </el-scrollbar>
            </el-popover>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.warehouseLocation')" min-width="160" align="left" header-align="left">
          <template #default="{ row }">
            <span v-if="Number(row.is_combined || 0) === 1" class="cell-muted">-</span>
            <el-popover
              v-else
              :visible="editingWarehouseRowId === row.id"
              trigger="click"
              :disabled="listingPickMode || archive || !$can('inventory:warehouse')"
              placement="bottom-start"
              width="auto"
              popper-class="inline-edit-popover inline-edit-popover--cascader"
              @update:visible="(v) => { editingWarehouseRowId = v ? row.id : null }"
            >
              <template #reference>
                <div class="editable-cell">{{ displayWarehouseLocation(row) }}</div>
              </template>
              <el-cascader-panel
                :model-value="getInlineWarehousePath(row)"
                :options="warehouseCascaderOptionsWithDefault"
                :props="warehouseCascaderProps"
                @change="saveWarehouseInline(row, $event)"
              />
            </el-popover>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.unitPrice')" prop="price" width="120" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">
            {{ Math.round(Number(row.price || 0)) }}
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.stockColumn')" prop="quantity" width="80" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">
            <el-tag :type="quantityTagType(row.quantity)" size="small">
              {{ row.quantity || 0 }}
            </el-tag>
            <!-- 库存含在途（快递单已发出未入库）：可上架但不能发货 -->
            <div v-if="Number(row.transit_quantity || 0) > 0" class="inv-transit-qty">
              {{ t('inventory.inTransitQty', { n: Number(row.transit_quantity) }) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.onSaleColumn')" prop="on_sale_quantity" width="80" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">{{ Number(row.on_sale_quantity ?? 0) }}</template>
        </el-table-column>
        <el-table-column :label="t('inventory.pendingOutboundColumn')" prop="pending_outbound_qty" width="80" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">
            <el-tag v-if="Number(row.pending_outbound_qty || 0) > 0" type="warning" size="small">
              {{ Number(row.pending_outbound_qty || 0) }}
            </el-tag>
            <span v-else class="cell-muted">{{ Number(row.pending_outbound_qty || 0) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.combinedColumn')" prop="combined_quantity" width="80" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">
            <el-tag v-if="Number(row.combined_quantity || 0) > 0" type="info" size="small">
              {{ Number(row.combined_quantity || 0) }}
            </el-tag>
            <span v-else class="cell-muted">{{ Number(row.combined_quantity || 0) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('inventory.listableColumn')" prop="listable_quantity" width="80" align="center" header-align="center" sortable="custom">
          <template #default="{ row }">
            <el-tag :type="isInventoryOverListed(row) ? 'danger' : (listableQuantity(row) > 0 ? 'success' : 'info')" size="small">
              {{ listableQuantity(row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="!listingPickMode" :label="t('common.operate')" :width="isMobile ? 140 : 160" align="center" header-align="center" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button size="small" type="primary" @click.stop="openDialog(row)">{{ archive ? t('inventory.archiveView') : t('common.operate') }}</el-button>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-else :label="t('inventory.selectColumn')" width="64" align="center" header-align="center" fixed="right">
          <template #default="{ row }">
            <el-icon v-if="listingPickIds.has(row.id)" color="#67C23A" :size="20"><Check /></el-icon>
            <span v-else class="cell-muted">-</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-pagination">
        <el-pagination
          v-model:current-page="currentPage"
          :page-size="pageSize"
          layout="total, prev, pager, next"
          :total="displayTotal"
          :pager-count="5"
          @current-change="onInventoryPageChange"
        />
      </div>
      </div>

      <!-- 卡片视图：懒加载滚动窗口。顶部占位块 = 已回收批次的合计高度，
           滚动条长度与位置因此保持连续，往回滚碰到上哨兵会把那几批取回来。 -->
      <div v-if="isCardView" class="inv-card-view">
        <div class="inv-card-spacer" :style="{ height: cardTopSpacer + 'px' }"></div>
        <div ref="cardTopSentinel" class="inv-card-sentinel"></div>
        <div ref="cardGridRef" class="inv-card-grid">
          <div
            v-for="row in cardDisplayRows"
            :key="row.id"
            class="inv-card"
            :class="{
              'is-alert': isInventoryAlertRow(row),
              'is-picked': listingPickMode && listingPickIds.has(row.id)
            }"
            @click="onCardClick(row)"
          >
            <div class="inv-card-thumb">
              <el-image
                v-if="inventoryRowPrimaryImage(row)"
                :src="thumbUrl(inventoryRowPrimaryImage(row), 300)"
                fit="cover"
                lazy
                referrerpolicy="no-referrer"
              >
                <template #error><span class="thumb-fallback">-</span></template>
              </el-image>
              <span v-else class="thumb-fallback">-</span>
              <!-- 压在图上的四角信息：左上=所属游戏，右上=商品ID，右下=物品归属；
                   左下留给匹配度/勾选（图片搜索与组合选择互斥，不会同时出现）。缺值不占位 -->
              <span v-if="row.category_name" class="inv-card-badge inv-card-badge--game">{{ row.category_name }}</span>
              <span class="inv-card-badge inv-card-badge--id">#{{ row.mgmt_code || row.id }}</span>
              <span v-if="displayOwnerName(row)" class="inv-card-badge inv-card-badge--owner">{{ displayOwnerName(row) }}</span>
              <el-tag
                v-if="imageSearchActive"
                class="inv-card-score"
                size="small"
                effect="dark"
                :type="Number(row.match_score || 0) >= 0.8 ? 'success' : 'warning'"
              >{{ Math.round(Number(row.match_score || 0) * 100) }}%</el-tag>
              <el-icon
                v-if="listingPickMode && listingPickIds.has(row.id)"
                class="inv-card-check"
                color="#67C23A"
                :size="22"
              ><Check /></el-icon>
            </div>
            <div class="inv-card-body">
              <div class="inv-card-name">
                <el-tag v-if="Number(row.is_combined || 0) === 1" size="small" type="success" effect="light">{{ t('inventory.combinedTag') }}</el-tag>
                <el-tag
                  v-for="sr in row.series || []"
                  :key="sr.id"
                  size="small"
                  type="info"
                  effect="plain"
                  class="inv-series-tag"
                  @click.stop="filterBySeries(sr.id)"
                >{{ sr.name }}</el-tag>
                {{ row.name || '-' }}
              </div>
              <div class="inv-card-price">¥{{ Math.round(Number(row.price || 0)) }}</div>
              <div class="inv-card-tags">
                <el-tag :type="quantityTagType(row.quantity)" size="small">{{ t('inventory.stockColumn') }} {{ row.quantity || 0 }}</el-tag>
                <el-tag v-if="Number(row.transit_quantity || 0) > 0" type="warning" size="small" effect="plain">
                  {{ t('inventory.inTransitQty', { n: Number(row.transit_quantity) }) }}
                </el-tag>
                <el-tag size="small" effect="plain">{{ t('inventory.onSaleColumn') }} {{ Number(row.on_sale_quantity ?? 0) }}</el-tag>
                <el-tag
                  size="small"
                  :type="isInventoryOverListed(row) ? 'danger' : (listableQuantity(row) > 0 ? 'success' : 'info')"
                >{{ t('inventory.listableColumn') }} {{ listableQuantity(row) }}</el-tag>
              </div>
              <!-- 商品ID 已移到图片右上角，这行只剩货位；标红卡片右侧挂原因（与表格视图管理番号列同一份 tooltip） -->
              <div class="inv-card-meta">
                <span class="inv-card-wh">{{ displayWarehouseLocation(row) }}</span>
                <el-tooltip
                  v-if="isInventoryAlertRow(row)"
                  effect="dark"
                  placement="top"
                  :show-after="100"
                  popper-class="inventory-alert-tooltip-popper"
                >
                  <template #content>
                    <div class="inventory-alert-tooltip-title">{{ t('inventory.alertReasonTitle') }}</div>
                    <ul class="inventory-alert-tooltip-list">
                      <li v-for="(reason, i) in inventoryAlertReasons(row)" :key="i">{{ reason }}</li>
                    </ul>
                  </template>
                  <el-icon class="inventory-alert-icon inv-card-alert" @click.stop><WarningFilled /></el-icon>
                </el-tooltip>
              </div>
            </div>
          </div>
        </div>
        <div ref="cardBottomSentinel" class="inv-card-sentinel"></div>
        <div class="inv-card-foot">
          <span v-if="cardLoading">{{ t('inventory.cardLoading') }}</span>
          <span v-else-if="!cardDisplayRows.length">{{ t('inventory.cardEmpty') }}</span>
        </div>
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :width="productEditDialogWidth"
      class="product-dialog product-dialog--edit"
      :show-close="false"
      destroy-on-close
      :before-close="handleProductDialogClose"
    >
      <!-- size=small 由 el-form 向下透传给所有 input/select/cascader：
           整表行高 32→24px，是「一屏放下」的主要来源，不用逐个控件改 -->
      <el-form
        :model="form"
        :rules="rules"
        ref="formRef"
        label-position="top"
        size="small"
        :disabled="archive || formReadonly"
        class="product-edit-form"
      >
      <div
        class="product-edit-dialog-layout product-edit-dialog-layout--with-aside"
        :class="{ 'product-edit-dialog-layout--combined': showCombinedEditDetail }"
      >
        <div class="product-edit-dialog-layout__form">
        <!-- ===== 基础信息 ===== -->
        <section class="pef-section">
          <!-- 管理番号与管理暗码都是只读派生值（暗码 = 番号的 -=~<> 五进制编码），
               当徽标挂在标题行上，不再各占一个输入框位 -->
          <div class="pef-section__head">
            <span class="pef-section__title">{{ t('inventory.sectionBasic') }}</span>
            <span v-if="form.id" class="pef-section__badge">{{ t('inventory.mgmtPrefix') }} {{ editFormMgmtCode }}<template v-if="editFormMgmtCode !== String(form.id)"> (#{{ form.id }})</template></span>
            <!-- 暗码要手抄进出品说明，所以整枚徽标可点即复制 -->
            <span
              v-if="form.id && editFormMgmtIdCipher"
              class="pef-section__badge pef-section__badge--cipher pef-section__badge--copy"
              :title="`${t('inventory.mgmtCipherTitle')}（${t('common.copy')}）`"
              @click="copyMgmtIdCipher"
            >{{ t('inventory.mgmtCipher') }} {{ editFormMgmtIdCipher }}</span>
            <!-- 从商品图片识别出的产品条码（上传图片时识别 / 系统配置里的历史数据处理） -->
            <!-- 可点击修改；表单开着时扫码枪扫商品条码也会录入（不同则先确认替换） -->
            <span
              v-if="form.product_barcode"
              class="pef-section__badge"
              :class="{ 'pef-section__badge--copy': canEditFormBarcode }"
              :title="canEditFormBarcode ? t('inventory.barcodeEditTip') : ''"
              @click="promptFormBarcode"
            >{{ t('inventory.productBarcode') }} {{ editFormBarcodeCode }}</span>
            <el-button
              v-else-if="canEditFormBarcode"
              size="small"
              type="warning"
              plain
              :title="t('inventory.barcodeEditTip')"
              @click="promptFormBarcode"
            >{{ t('inventory.barcodeInputBtn') }}</el-button>
            <!-- 从历史库存按管理番号带入名称 / 分类 / 类型 / 单价 / 出品设置 -->
            <el-button
              v-if="!archive"
              class="pef-section__action"
              size="small"
              type="primary"
              plain
              :loading="archiveSyncing"
              :title="t('inventory.syncFromArchiveTip')"
              @click="syncListingFromArchive"
            >{{ t('inventory.syncFromArchive') }}</el-button>
          </div>
          <!-- 一码多品：同条码下的其他款式 / 品相，点一下在本弹窗里切过去 -->
          <div v-if="form.id && barcodeSiblings.length > 1" class="pef-siblings">
            <span class="pef-siblings__label">{{ t('inventory.barcodeSiblings') }}</span>
            <button
              v-for="s in barcodeSiblings"
              :key="s.id"
              type="button"
              class="pef-siblings__chip"
              :class="{ 'is-active': Number(s.id) === Number(form.id) }"
              :title="[s.name, s.owner_user_name].filter(Boolean).join(' · ')"
              @click="switchBarcodeSibling(s.id)"
            >{{ Number(s.id) === Number(form.id) ? editFormMgmtCode : (s.mgmt_code || s.id) }}</button>
          </div>
          <!-- 条码不再出现在表单里：进入弹窗的三条路径（扫码入库 / 商品入库 / 编辑已有行）
               都已把 form.barcode 填好，没有需要人手输入的场景 -->
          <div class="pef-inline-row">
            <el-form-item class="pef-field--name" :label="t('inventory.productNameCol')">
              <el-input v-model="form.name" class="listing-field-fullwidth" type="text" clearable>
                <!-- 框选识别商品名称：在商品图上框住标题文字 -->
                <template #append>
                  <el-button @click="openRegionRecognize('name')">{{ t('inventory.nameRegionBtn') }}</el-button>
                </template>
              </el-input>
            </el-form-item>
            <el-form-item class="pef-field--cat" :label="t('inventory.gameCategory')" prop="category_id">
              <div class="product-field-inline">
                <template v-if="!categoryCreateMode">
                  <!-- 与表格内联编辑同一个控件：弹层里摊开的二级 cascader-panel（公司 → 游戏），
                       而不是需要逐级点开的 el-cascader 输入框。清空走「未分类」节点 -->
                  <el-popover
                    :visible="formCategoryPickerVisible"
                    trigger="click"
                    placement="bottom-start"
                    width="auto"
                    popper-class="inline-edit-popover inline-edit-popover--cascader"
                    @update:visible="(v) => { formCategoryPickerVisible = v }"
                  >
                    <template #reference>
                      <div class="product-field-inline__main pef-picker-trigger">
                        <span
                          class="pef-picker-trigger__text"
                          :class="{ 'pef-picker-trigger__text--ph': !formCategoryLabel }"
                        >{{ formCategoryLabel || t('inventory.pleaseSelectCategory') }}</span>
                        <el-icon class="pef-picker-trigger__arrow"><ArrowDown /></el-icon>
                      </div>
                    </template>
                    <el-cascader-panel
                      :model-value="formCategoryPath"
                      :options="categoryCascaderOptionsWithNone"
                      :props="categoryCascaderProps"
                      @change="pickFormCategoryFromPath"
                    />
                  </el-popover>
                  <el-button type="primary" plain @click="startCreateCategory">{{ t('inventory.newCategory') }}</el-button>
                </template>
                <template v-else>
                  <!-- 新建分类同样是两级：一级=所属公司（可直接输入新公司），二级=分类名。
                       只填名字建出来的分类没有公司，在级联里会掉成一级叶子，和别的游戏分不到一起 -->
                  <el-select
                    v-model="newCategoryCompany"
                    filterable
                    allow-create
                    default-first-option
                    clearable
                    class="product-field-inline__company"
                    :placeholder="t('inventory.newCategoryCompanyPlaceholder')"
                  >
                    <el-option v-for="c in categoryCompanyOptions" :key="c" :label="c" :value="c" />
                  </el-select>
                  <el-input
                    v-model="newCategoryName"
                    clearable
                    class="product-field-inline__main"
                    @keyup.enter="confirmCreateCategory"
                  />
                  <el-button type="primary" @click="confirmCreateCategory">{{ t('common.confirm') }}</el-button>
                  <el-button @click="cancelCreateCategory">{{ t('common.cancel') }}</el-button>
                </template>
              </div>
            </el-form-item>
          </div>
          <!-- 第二行：两个下拉 + 两个数字 + 货架。都给定宽/上限，短字段不跟着栏宽拉长 -->
          <div class="pef-inline-row">
            <el-form-item class="pef-field--type" :label="t('inventory.productType')" prop="product_type_id">
              <el-select
                v-model="form.product_type_id"
                :placeholder="t('inventory.pleaseSelectProductType')"
                style="width: 100%"
              >
                <!-- 取代 clearable 的叉号：商品类型非必填，留一个显式的「未设置」 -->
                <el-option :label="t('inventory.notSet')" :value="null" />
                <el-option
                  v-for="opt in productTypeCascaderOptions"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                >
                  <span>{{ opt.label }}</span>
                  <el-tag v-if="opt.mercariReady === false" size="small" type="info" class="pt-platform-flag">
                    {{ t('inventory.mercariUnmapped') }}
                  </el-tag>
                  <el-tag v-if="opt.yahooReady === false" size="small" type="info" class="pt-platform-flag">
                    {{ t('inventory.yahooUnmapped') }}
                  </el-tag>
                </el-option>
              </el-select>
            </el-form-item>
            <el-form-item class="pef-field--owner" :label="t('inventory.productOwner')" prop="owner_user_id">
              <el-select
                v-model="form.owner_user_id"
                :placeholder="t('inventory.pleaseSelectOwner')"
                style="width: 100%"
              >
                <el-option
                  v-for="u in formOwnerUserOptions"
                  :key="u.id"
                  :label="u.display_name || u.username"
                  :value="u.id"
                />
              </el-select>
            </el-form-item>
            <el-form-item class="pef-field--series" :label="t('inventory.series')">
              <!-- 即时保存（useInventorySeries.onFormSeriesChange）；可直接输入新名字新建系列 -->
              <el-select
                :model-value="form.series_ids || []"
                :placeholder="form.id ? t('inventory.seriesNone') : t('inventory.seriesSaveFirst')"
                :disabled="archive || !form.id"
                multiple
                filterable
                allow-create
                default-first-option
                clearable
                style="width: 100%"
                @change="onFormSeriesChange"
              >
                <el-option v-for="s in seriesOptions" :key="s.id" :label="s.name" :value="s.id" />
              </el-select>
            </el-form-item>
            <el-form-item class="pef-field--price" :label="t('inventory.unitPrice')" prop="price">
              <el-input
                v-model="priceEdit"
                class="product-price-input"
                inputmode="numeric"
                @blur="applyPriceEditToForm"
              />
            </el-form-item>
            <!-- 已建档的普通商品：总数 = Σ批次数量，只读，改数量去下方「批次」页。
                 新建商品时这里填的是首个批次的数量；组合商品（套数）不分批，照旧可改。 -->
            <el-form-item
              v-if="batchesEnabled"
              class="pef-field--qty"
              :label="t('inventory.totalQuantity')"
            >
              <el-tooltip :content="t('inventory.totalQuantityReadonlyTip')" placement="top">
                <el-input
                  :model-value="String(form.quantity ?? 0)"
                  class="product-qty-input"
                  readonly
                  @click="openAddBatch"
                />
              </el-tooltip>
            </el-form-item>
            <el-form-item
              v-else
              class="pef-field--qty"
              :label="form.id ? t('inventory.stockQuantity') : t('inventory.firstBatchQuantity')"
              prop="quantity"
            >
              <el-input
                v-model="quantityEdit"
                class="product-qty-input"
                inputmode="numeric"
                @blur="applyQuantityEditToForm"
              />
            </el-form-item>
            <!-- 组合商品过去不显示这一栏（旧三栏布局挤不下），可组合商品建档时是能带
                 warehouse_id 的，藏起来就变成「建得进、看不到、改不了」。现在字段会自动
                 换行，没有再藏的理由。
                 紧跟在库存数量右边，并显示「仓库-货架名-货架号」完整路径：只显示末级的
                 货架号（"01"、"A-3"）在多个仓库里会重复，光看选中值分不出是哪个仓库的。 -->
            <!-- 已建档的普通商品各批次各自选仓位（「批次」页），这里只在新建（首批仓位）
                 与组合商品时出现 -->
            <el-form-item
              v-if="!batchesEnabled"
              class="pef-field--shelf"
              :label="form.id ? t('inventory.belongingShelf') : t('inventory.firstBatchShelf')"
              prop="warehouse_id"
            >
              <!-- 同上：不用叉号，改用带「默认仓库」节点的选项表回到未分配货位 -->
              <el-cascader
                v-model="warehouseCascaderPath"
                :options="warehouseCascaderOptionsWithDefault"
                :props="warehouseCascaderProps"
                separator="-"
                :placeholder="t('inventory.warehouseShelfArrowPlaceholder')"
                class="pef-shelf-cascader"
                popper-class="product-type-cascader-popper"
                @change="handleWarehouseCascaderChange"
              />
            </el-form-item>
            <!-- 四个只读计数接在货架右边，放不下时整组换到下一行。
                 配色与列表页同名列一一对应：
                 在售=中性，待出>0=警告，组合>0=信息，可上=超卖红/有货绿/无货灰 -->
            <div class="pef-stats">
              <div class="pef-stat">
                <span class="pef-stat__v">{{ Number(form.on_sale_quantity || 0) }}</span>
                <span class="pef-stat__k">{{ t('inventory.onSaleQuantity') }}</span>
              </div>
              <div
                class="pef-stat"
                :class="Number(form.pending_outbound_qty || 0) > 0 ? 'pef-stat--warning' : 'pef-stat--muted'"
              >
                <span class="pef-stat__v">{{ Number(form.pending_outbound_qty || 0) }}</span>
                <span class="pef-stat__k">{{ t('inventory.pendingOutboundQuantity') }}</span>
              </div>
              <div
                class="pef-stat"
                :class="Number(form.combined_quantity || 0) > 0 ? 'pef-stat--info' : 'pef-stat--muted'"
              >
                <span class="pef-stat__v">{{ Number(form.combined_quantity || 0) }}</span>
                <span class="pef-stat__k">{{ t('inventory.combinedQuantityLabel') }}</span>
              </div>
              <div
                class="pef-stat"
                :class="isInventoryOverListed(form)
                  ? 'pef-stat--danger'
                  : (listableQuantity(form) > 0 ? 'pef-stat--success' : 'pef-stat--muted')"
              >
                <span class="pef-stat__v">{{ listableQuantity(form) }}</span>
                <span class="pef-stat__k">{{ t('inventory.listableQuantityLabel') }}</span>
              </div>
            </div>
          </div>
        </section>

        <!-- ===== 模块切换：出品设置（默认）/ 关联商品ID =====
             关联 ID 过去是基础信息里的一行，有没有关联决定了整张表单的高度，
             两种商品打开长得完全不一样。挪进独立标签页后表单骨架恒定。 -->
        <section class="pef-section pef-section--tabs">
        <el-tabs v-model="editActiveTab" class="pef-tabs">
        <el-tab-pane name="listing">
          <template #label>{{ t('inventory.sectionListingSettings') }}</template>

          <!-- 出品信息等区块过去整段 v-if="form.id"，而新建商品的 id 要等实时保存建档
               （条码 + 至少一张图 + 合法单价齐了才触发）才回填，于是「商品入库」点开只有半张表单，
               传完图才突然长出下半截。这里不再按 id 隐藏，新建时同样是完整表单。 -->

          <!-- 出品文案（左）与出品参数（右）并排：参数那栏的行数决定行高，
               说明输入框再撑满剩余高度，两栏底边齐平 -->
        <div class="pef-row2">
        <section class="pef-subcard pef-subcard--copy">
          <!-- AI 按钮压在「出品标题」的标签行右端：字段自带标签，
               再多一行小标题只是重复，还白占一行高度 -->
          <el-form-item class="pef-copy-title">
            <template #label>
              <div class="pef-label-row">
                <span>{{ t('inventory.listingTitle') }}</span>
                <!-- AI 生成出品标题 / 出品说明（DeepSeek，日语；以商品名为主题） -->
                <el-button
                  type="primary"
                  plain
                  size="small"
                  :loading="aiGenerating"
                  @click="aiGenerateListing"
                >
                  <el-icon v-if="!aiGenerating"><MagicStick /></el-icon>
                  {{ t('inventory.aiGenerate') }}
                </el-button>
              </div>
            </template>
            <!-- 输入时按关联词表（其他功能 → 标题关联词）下拉候选，选中即替换光标前的词 -->
            <ListingTitleInput
              v-model="form.listing_title"
              class="listing-field-fullwidth"
              :maxlength="40"
              show-word-limit
              clearable
            />
          </el-form-item>
          <el-form-item class="pef-copy-body" :label="t('inventory.productDescription')">
            <el-input
              v-model="form.listing_body"
              class="listing-field-fullwidth"
              type="textarea"
              :rows="6"
              :maxlength="900"
              show-word-limit
              clearable
            />
          </el-form-item>
        </section>

        <section class="pef-subcard">
          <div class="pef-section__head">
            <span class="pef-section__title">{{ t('inventory.sectionListingFields') }}</span>
          </div>
          <div class="pef-grid">
            <el-form-item v-if="Number(form.is_combined || 0) !== 1 && form.product_barcode" :label="t('inventory.variant')">
                <el-select
                  v-model="form.variant_no"
                  :placeholder="t('inventory.variantNone')"
                  clearable
                  :value-on-clear="null"
                  style="width: 100%"
                >
                  <el-option v-for="v in variantOptions" :key="v.value" :label="v.label" :value="v.value" />
                </el-select>
              </el-form-item>
            <el-form-item v-if="Number(form.is_combined || 0) !== 1" :label="t('inventory.grade')">
                <el-select
                  v-model="form.grade"
                  :placeholder="t('inventory.gradeUnset')"
                  clearable
                  style="width: 100%"
                  @change="onGradeChange"
                >
                  <el-option v-for="g in gradeOptions" :key="g.value" :label="g.label" :value="g.value" />
                </el-select>
              </el-form-item>
            <el-form-item :label="t('dialogs.singleListing.productStatus')">
                <el-select
                  v-model="form.listing_status"
                  :placeholder="t('dialogs.singleListing.productStatusPlaceholder')"
                  style="width: 100%"
                  @change="persistListingField('listing_status')"
                >
                  <el-option v-for="s in listingStatusOptions" :key="s.value" :label="s.label" :value="s.value" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('dialogs.singleListing.listingAccount')">
                <el-select
                  v-model="form.mercari_account_id"
                  :placeholder="t('dialogs.singleListing.listingAccountPlaceholder')"
                  style="width: 100%"
                  :loading="mercariAccountsLoading"
                  @change="persistListingField('mercari_account_id')"
                >
                  <!-- 选中态也要带平台色块，所以 label 插槽和选项插槽渲染同一段结构；
                       :label 仅作纯文本兜底（筛选/无插槽场景） -->
                  <template #label="{ label }">
                    <span class="listing-account-opt">
                      <el-tag
                        v-if="currentListingAccount"
                        size="small"
                        effect="dark"
                        :type="accountPlatformTagType(currentListingAccount)"
                      >{{ accountPlatformName(currentListingAccount) }}</el-tag>
                      <template v-if="currentListingAccount">
                        <span class="listing-account-onsale" :class="{ 'is-full': accountListingFull(currentListingAccount) }">{{ accountOnSaleText(currentListingAccount) }}</span>
                        <span class="listing-account-name">{{ accountDisplayName(currentListingAccount) }}</span>
                      </template>
                      <template v-else>{{ label }}</template>
                    </span>
                  </template>
                  <el-option
                    v-for="a in mercariAccountOptions"
                    :key="a.id"
                    :label="mercariAccountOptionLabel(a)"
                    :value="a.id"
                  >
                    <span class="listing-account-opt">
                      <el-tag size="small" effect="dark" :type="accountPlatformTagType(a)">{{ accountPlatformName(a) }}</el-tag>
                      <span class="listing-account-onsale" :class="{ 'is-full': accountListingFull(a) }">{{ accountOnSaleText(a) }}</span>
                      <span class="listing-account-name">{{ accountDisplayName(a) }}</span>
                    </span>
                  </el-option>
                </el-select>
              </el-form-item>
              <el-form-item :label="t('dialogs.singleListing.shippingPayer')">
                <el-select v-model="form.shipping_payer" :placeholder="t('dialogs.singleListing.shippingPayerPlaceholder')" style="width: 100%" @change="persistListingField('shipping_payer')">
                  <el-option v-for="s in shippingPayerOptions" :key="s.value" :label="s.label" :value="s.value" />
                </el-select>
              </el-form-item>
              <el-form-item v-if="!isYahooAuctionListing" :label="t('dialogs.singleListing.shippingMethod')">
                <el-select v-model="form.shipping_method" :placeholder="t('dialogs.singleListing.shippingMethodPlaceholder')" style="width: 100%" @change="persistListingField('shipping_method')">
                  <el-option v-for="s in shippingMethodOptions" :key="s.value" :label="s.label" :value="s.value" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('dialogs.singleListing.shippingFrom')">
                <el-cascader
                  v-model="shippingFromCascaderPath"
                  :options="shippingFromCascaderOptions"
                  :props="shippingFromCascaderProps"
                  :show-all-levels="false"
                  :placeholder="t('dialogs.singleListing.shippingFromPlaceholder')"
                  style="width: 100%"
                  popper-class="product-type-cascader-popper shipping-from-cascader-popper"
                  @change="handleShippingFromChange"
                />
              </el-form-item>
              <el-form-item :label="t('dialogs.singleListing.shippingDays')">
                <el-select v-model="form.shipping_days" :placeholder="t('dialogs.singleListing.shippingDaysPlaceholder')" style="width: 100%" @change="persistListingField('shipping_days')">
                  <el-option v-for="s in shippingDaysOptions" :key="s.value" :label="s.label" :value="s.value" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('dialogs.singleListing.saleType')">
                <el-select
                  v-model="form.sale_type"
                  :placeholder="t('dialogs.singleListing.saleTypePlaceholder')"
                  style="width: 100%"
                  @change="onListingSaleTypeChange"
                >
                  <el-option v-for="s in saleTypeOptions" :key="s.value" :label="s.label" :value="s.value" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('inventory.listingMethod')">
                <el-select v-model="form.auto_listing_watermark" style="width: 100%">
                  <el-option :label="t('inventory.watermarkListing')" :value="1" />
                  <el-option :label="t('inventory.originalListing')" :value="0" />
                </el-select>
              </el-form-item>
              <el-form-item v-if="form.sale_type === 'auction' && listingPlatform !== 'yahoo'" :label="t('dialogs.singleListing.auctionDuration')">
                <el-select v-model="form.auction_duration" :placeholder="t('dialogs.singleListing.auctionDurationPlaceholder')" style="width: 100%" @change="persistListingField('auction_duration')">
                  <el-option :label="t('dialogs.singleListing.auctionDurationNormal')" value="normal" />
                  <el-option :label="t('dialogs.singleListing.auctionDuration3Hours')" value="3hours" />
                </el-select>
              </el-form-item>
              <!-- 雅虎账号 + 拍卖 = ヤフオク!：这几项只随本次出品提交，不存库存 -->
              <YahooAuctionFields v-if="isYahooAuctionListing" v-model="yahooAuction" />
              <el-form-item class="pef-cell--switch" :label="t('inventory.autoListing')">
                <el-tooltip
                  :disabled="canEnableAutoListing"
                  :content="autoListingDisabledReason"
                  placement="top"
                >
                  <span>
                    <el-switch
                      v-model="form.auto_listing_enabled"
                      :active-value="1"
                      :inactive-value="0"
                      :disabled="archive || !canEnableAutoListing"
                    />
                  </span>
                </el-tooltip>
              </el-form-item>
          </div>
          <!-- 表单没有保存按钮：所有字段输入即实时保存（见 script.js 的 runFormAutosave），
               操作按钮统一收在出品参数下方 -->
          <!-- 操作按钮不跟着「只读表单」变灰：它们各有自己的功能权限（嵌一层只管 disabled 的 el-form） -->
          <el-form :disabled="archive" class="pef-actions-scope" @submit.prevent>
          <div class="pef-actions">
            <!-- size=default：这几个是弹窗的主操作，不跟着 el-form 的 size=small 缩水 -->
            <!-- 新增批次：新到的货记成本商品的一个批次（原「复制」会再开一个管理番号） -->
            <el-button
              v-if="batchesEnabled && $can('inventory:batch')"
              type="primary"
              plain
              size="default"
              @click="openAddBatch"
            >{{ t('inventory.addBatch') }}</el-button>
            <!-- 删除：假删除（is_delete=1），管理员可在数据库恢复 -->
            <el-button
              v-if="form.id && !archive && $can('inventory:delete')"
              type="danger"
              plain
              size="default"
              :loading="inventoryDeleting"
              @click="deleteCurrentInventory"
            >{{ t('inventory.deleteInventory') }}</el-button>
            <!-- 出品已改为提交任务队列：不受全局同步锁阻挡；可上架为 0 时仍禁用（后端亦会二次把关） -->
            <el-tooltip
              v-if="form.id && $can('inventory:listing')"
              :disabled="!currentEditRowIsAlert"
              :content="currentEditRowAlertReason"
              placement="top"
            >
              <!-- 一个出品按钮：煤炉 / 雅虎由「出品账号」所属平台决定，未选账号不可出品 -->
              <span
                class="listing-submit-buttons"
                :title="listingPlatform ? '' : t('inventory.listSubmitNeedAccount')"
              >
                <el-popconfirm
                  title=""
                  hide-icon
                  popper-class="listing-confirm-popper"
                  :confirm-button-text="t('common.confirm')"
                  :cancel-button-text="t('common.cancel')"
                  @confirm="submitListingToPlatform(listingPlatform, Number(form.auto_listing_watermark) === 1)"
                >
                  <template #reference>
                    <el-button
                      type="success"
                      size="default"
                      :loading="listingSubmitting"
                      :disabled="archive || inventorySaveBlockedByImageUpload || listableQuantity(form) <= 0 || currentEditRowIsAlert || !listingPlatformReady"
                    >{{ listingPlatform === 'yahoo' ? t('inventory.listSubmitYahoo') : listingPlatform === 'mercari' ? t('inventory.listSubmitMercari') : t('inventory.listSubmit') }}</el-button>
                  </template>
                </el-popconfirm>
                <!-- 专用出品：给某位买家单独挂一条（○○様専用），填买家名、价格与数量，标题「○○様専用」与首图自动生成，原标题进说明第一行 -->
                <el-button
                  type="success"
                  plain
                  size="default"
                  :loading="listingSubmitting"
                  :disabled="archive || inventorySaveBlockedByImageUpload || listableQuantity(form) <= 0 || currentEditRowIsAlert || !listingPlatformReady"
                  @click="openDedicatedListing"
                >{{ t('inventory.dedicatedListing') }}</el-button>
              </span>
            </el-tooltip>
          </div>
          </el-form>
        </section>
        </div>
        </el-tab-pane>

        <el-tab-pane v-if="Number(form.is_combined || 0) !== 1" name="batches">
          <template #label>
            {{ t('inventory.batches') }}
            <span v-if="batchRows.length" class="pef-tab-count">{{ batchRows.length }}</span>
          </template>
          <div class="pef-batches">
            <!-- 新建：商品还没建档（实时保存在条码+图片+单价齐了才建），批次表无处挂，
                 先填首个批次的批次号/到货时间/备注，数量与仓位用上方两栏 -->
            <template v-if="!batchesEnabled">
              <div class="pef-batch-hint">{{ t('inventory.firstBatchHint') }}</div>
              <div class="pef-batch-first">
                <el-form-item :label="t('inventory.arrivedAt')">
                  <el-date-picker
                    v-model="form.batch_arrived_at"
                    type="datetime"
                    value-format="YYYY-MM-DD HH:mm:ss"
                    :placeholder="t('inventory.arrivedAtNowPlaceholder')"
                  />
                </el-form-item>
                <el-form-item :label="t('inventory.batchRemark')" class="pef-batch-first__remark">
                  <el-input v-model="form.batch_remark" clearable />
                </el-form-item>
              </div>
            </template>
            <template v-else>
              <!-- 批次操作各按功能权限显示，不跟着「只读表单」变灰 -->
              <el-form :disabled="archive" size="small" class="pef-actions-scope" @submit.prevent>
              <div v-if="!archive && batchRows.length > 1 && $can('inventory:batch')" class="pef-batch-summary">
                <!-- 合并：勾选同一所有人的批次，并入其中最早的那个；货架不同时弹窗选归入哪个货架 -->
                <el-popconfirm
                  v-if="!archive && batchRows.length > 1"
                  :title="t('inventory.batchMergeConfirm', { count: batchSelection.length })"
                  :disabled="batchSelection.length < 2 || batchMergeShelves.length > 1"
                  @confirm="mergeSelectedBatches"
                >
                  <template #reference>
                    <el-button
                      size="small"
                      class="pef-batch-merge"
                      :disabled="batchSelection.length < 2"
                      :loading="batchMerging"
                      @click="onMergeBatchesClick"
                    >{{ t('inventory.batchMerge', { count: batchSelection.length }) }}</el-button>
                  </template>
                </el-popconfirm>
                <!-- 一键合并：同一货架 + 同一所有人的在岸批次各归成一批，不用逐个勾选 -->
                <el-popconfirm
                  v-if="!archive && autoMergeGroups.length"
                  :title="t('inventory.batchAutoMergeConfirm', { groups: autoMergeGroups.length, count: autoMergeGroups.reduce((n, g) => n + g.length, 0) })"
                  @confirm="autoMergeBatches"
                >
                  <template #reference>
                    <el-button
                      size="small"
                      type="primary"
                      plain
                      class="pef-batch-merge-auto"
                      :loading="batchMerging"
                    >{{ t('inventory.batchAutoMerge') }}</el-button>
                  </template>
                </el-popconfirm>
              </div>
              <el-table
                v-loading="batchLoading"
                :data="batchRows"
                size="small"
                class="pef-batch-table"
                row-key="id"
                :empty-text="t('inventory.noBatches')"
                @selection-change="onBatchSelectionChange"
              >
                <el-table-column
                  v-if="!archive && batchRows.length > 1 && $can('inventory:batch')"
                  type="selection"
                  width="40"
                  align="center"
                  :selectable="batchSelectable"
                />
                <!-- 批次号由系统按商品自动编号 1、2、3… -->
                <el-table-column :label="t('inventory.batchNo')" width="64" align="center">
                  <template #default="{ row }">
                    <span class="pef-batch-no">#{{ row.batch_no || '-' }}</span>
                  </template>
                </el-table-column>
                <!-- 批次时间 / 货架 / 数量建批后都不可改，只有备注可改 -->
                <el-table-column :label="t('inventory.arrivedAt')" min-width="150">
                  <template #default="{ row }">
                    <span class="pef-batch-time">{{ row.arrived_at || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('inventory.belongingShelf')" min-width="150">
                  <template #default="{ row }">
                    <!-- 在途批次由快递单管理：不在任何货架上 -->
                    <el-tag v-if="row.stage === 'transit'" type="warning" size="small" effect="light">
                      {{ t('inventory.batchInTransit', { no: row.shipment_tracking_no || ('#' + row.shipment_id) }) }}
                    </el-tag>
                    <span v-else class="pef-batch-shelf-text" :class="{ 'cell-muted': !row.warehouse_name }">
                      {{ row.warehouse_name || t('inventory.defaultWarehouse') }}
                    </span>
                  </template>
                </el-table-column>
                <!-- 已添加批次的数量不可手改，只随售出/出库按先进先出自动扣减 -->
                <el-table-column :label="t('inventory.batchQuantity')" width="72" align="center">
                  <template #default="{ row }">
                    <span class="pef-batch-qty-text" :class="{ 'is-empty': !Number(row.quantity) }">{{ Number(row.quantity || 0) }}</span>
                  </template>
                </el-table-column>
                <!-- 并回过别人的货的商品才有：每批货各属于谁（空 = 随商品归属） -->
                <el-table-column
                  v-if="batchRows.some((b) => b.owner_user_id)"
                  :label="t('inventory.batchOwner')"
                  width="100"
                  align="center"
                >
                  <template #default="{ row }">
                    <span :class="{ 'cell-muted': !row.owner_user_id }">
                      {{ row.owner_name || (row.owner_user_id ? '#' + row.owner_user_id : t('inventory.batchOwnerFollow')) }}
                    </span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('inventory.batchRemark')" min-width="140">
                  <template #default="{ row }">
                    <span v-if="row.stage === 'transit'" class="cell-muted">{{ row.remark || '-' }}</span>
                    <el-input
                      v-else
                      v-model="row.remark"
                      size="small"
                      :disabled="!$can('inventory:batch')"
                      @change="(v) => saveBatchField(row, 'remark', v)"
                    />
                  </template>
                </el-table-column>
                <el-table-column width="104" align="center">
                  <template #default="{ row }">
                    <el-button
                      v-if="!archive && row.stage !== 'transit' && $can('inventory:stock_out')"
                      link
                      type="primary"
                      size="small"
                      :disabled="!Number(row.quantity)"
                      @click="openStockOut(row)"
                    >{{ t('inventory.batchStockOut') }}</el-button>
                    <el-popconfirm
                      v-if="row.stage !== 'transit' && $can('inventory:batch')"
                      :title="t('inventory.batchDeleteConfirm', { qty: Number(row.quantity || 0) })"
                      @confirm="removeBatch(row)"
                    >
                      <template #reference>
                        <el-button link type="danger" size="small">{{ t('inventory.batchDelete') }}</el-button>
                      </template>
                    </el-popconfirm>
                  </template>
                </el-table-column>
              </el-table>
              <!-- 合并不同货架的批次：选合并后归入哪个货架（只能是所选批次之一的货架） -->
              <el-dialog
                v-model="mergeShelfVisible"
                :title="t('inventory.batchMergeShelfTitle', { count: batchSelection.length })"
                width="400px"
                append-to-body
              >
                <p class="cell-muted">{{ t('inventory.batchMergeShelfHint') }}</p>
                <el-radio-group v-model="mergeShelfKey" style="display: flex; flex-direction: column; align-items: flex-start; gap: 8px">
                  <el-radio v-for="s in batchMergeShelves" :key="s.key" :value="s.key">
                    {{ s.name || t('inventory.defaultWarehouse') }}
                    <span class="cell-muted">（{{ t('inventory.batchMergeShelfQty', { qty: s.quantity }) }}）</span>
                  </el-radio>
                </el-radio-group>
                <template #footer>
                  <el-button @click="mergeShelfVisible = false">{{ t('common.cancel') }}</el-button>
                  <el-button
                    type="primary"
                    :disabled="mergeShelfKey == null"
                    :loading="batchMerging"
                    @click="mergeSelectedBatches"
                  >{{ t('inventory.batchMerge', { count: batchSelection.length }) }}</el-button>
                </template>
              </el-dialog>
              <!-- 手动出库：从选中批次扣减（不走先进先出），总数同步减少 -->
              <el-dialog
                v-model="stockOutVisible"
                :title="t('inventory.batchStockOutTitle', { no: stockOutForm.batch?.batch_no || '-' })"
                width="380px"
                append-to-body
              >
                <el-form label-width="80px" @submit.prevent>
                  <el-form-item :label="t('inventory.batchStockOutAvailable')">
                    <span>{{ Number(stockOutForm.batch?.quantity || 0) }}</span>
                    <span v-if="stockOutForm.batch?.warehouse_name" class="cell-muted">（{{ stockOutForm.batch.warehouse_name }}）</span>
                  </el-form-item>
                  <el-form-item :label="t('inventory.batchStockOutQty')" required>
                    <el-input-number
                      v-model="stockOutForm.quantity"
                      :min="1"
                      :max="Math.max(1, Number(stockOutForm.batch?.quantity || 0))"
                      :step="1"
                      step-strictly
                    />
                  </el-form-item>
                  <el-form-item :label="t('inventory.batchRemark')">
                    <el-input
                      v-model="stockOutForm.remark"
                      type="textarea"
                      :rows="2"
                      maxlength="200"
                    />
                  </el-form-item>
                </el-form>
                <template #footer>
                  <el-button @click="stockOutVisible = false">{{ t('common.cancel') }}</el-button>
                  <el-button type="primary" :loading="stockOutSaving" @click="submitStockOut">
                    {{ t('inventory.batchStockOut') }}
                  </el-button>
                </template>
              </el-dialog>
              <!-- 新增一行：批次号自动编号，到货时间默认此刻，数量下拉选（建好后不可改）。
                   扫码枪扫货架码 = 货架切到该货架；货架 / 数量下拉带 data-scanner-capture，焦点停在上面时扫码也收 -->
              <div v-if="$can('inventory:batch')" class="pef-batch-add">
                <el-date-picker
                  v-model="newBatch.arrived_at"
                  type="datetime"
                  size="small"
                  value-format="YYYY-MM-DD HH:mm:ss"
                  :clearable="false"
                  class="pef-batch-date"
                />
                <el-cascader
                  :model-value="warehousePathOf(newBatch.warehouse_id)"
                  :options="warehouseCascaderOptionsWithDefault"
                  :props="warehouseCascaderProps"
                  separator="-"
                  size="small"
                  class="pef-batch-shelf"
                  popper-class="product-type-cascader-popper"
                  data-scanner-capture
                  @change="(p) => { newBatch.warehouse_id = warehouseIdOfPath(p) }"
                />
                <el-select
                  v-model="newBatch.quantity"
                  size="small"
                  :placeholder="t('inventory.batchQuantity')"
                  class="pef-batch-qty"
                  data-scanner-capture
                >
                  <el-option v-for="n in GUN_QTY_OPTIONS" :key="n" :label="n" :value="n" />
                </el-select>
                <el-input v-model="newBatch.remark" size="small" class="pef-batch-add__remark" />
                <el-button type="primary" size="small" :loading="batchSaving" @click="addBatch">
                  {{ t('inventory.addBatch') }}
                </el-button>
              </div>
              </el-form>
            </template>
          </div>
        </el-tab-pane>

        <el-tab-pane name="linked">
          <template #label>
            {{ t('inventory.linkedItems') }}
            <span
              v-if="linkedListings.length + linkedSold.length + linkedManualOutbounds.length"
              class="pef-tab-count"
            >{{ linkedListings.length + linkedSold.length + linkedManualOutbounds.length }}</span>
          </template>
          <!-- 只读：在售来自 on_sale_items（按 mercari_item_id 的 ID 列表匹配），
               已出售来自出库明细认下的订单。两边都是外链卡片，点开直达平台商品页；
               手动出库来自批次页「出库」按钮写下的记录 -->
          <div v-loading="linkedItemsLoading" class="pef-linked">
            <template v-if="linkedListings.length">
              <div class="pef-linked__title">
                {{ t('inventory.linkedOnSale') }}
                <span class="pef-tab-count">{{ linkedListings.length }}</span>
              </div>
              <div class="pef-linked-grid">
                <component
                  v-for="it in linkedListings"
                  :is="marketItemUrl(it.item_id, it.platform) ? 'a' : 'div'"
                  :key="`ls-${it.item_id}`"
                  class="pef-lcard"
                  :class="{ 'pef-lcard--dim': Number(it.is_delete || 0) === 1 }"
                  :href="marketItemUrl(it.item_id, it.platform) || undefined"
                  :target="marketItemUrl(it.item_id, it.platform) ? '_blank' : undefined"
                  :rel="marketItemUrl(it.item_id, it.platform) ? 'noopener' : undefined"
                >
                  <div class="pef-lcard__thumb">
                    <img v-if="it.thumbnail" v-seq-src="mercariImageUrl(it.thumbnail)" referrerpolicy="no-referrer" />
                    <span v-else class="pef-lcard__noimg">{{ t('inventory.noImage') }}</span>
                  </div>
                  <div class="pef-lcard__body">
                    <div class="pef-lcard__top">
                      <el-tag
                        v-if="marketPlatformOf(it.item_id, it.platform)"
                        size="small"
                        effect="dark"
                        :type="marketPlatformOf(it.item_id, it.platform) === 'yahoo' ? 'warning' : 'danger'"
                      >{{ marketPlatformOf(it.item_id, it.platform) === 'yahoo' ? t('inventory.platformNameYahoo') : t('inventory.platformNameMercari') }}</el-tag>
                      <el-tag v-if="Number(it.is_delete || 0) === 1" size="small" type="info">
                        {{ t('inventory.linkedDelisted') }}
                      </el-tag>
                      <span class="pef-lcard__price" v-if="Number(it.price || 0) > 0">¥{{ Number(it.price || 0) }}</span>
                    </div>
                    <div class="pef-lcard__name">{{ it.name || t('inventory.linkedNotSynced') }}</div>
                    <div class="pef-lcard__meta">
                      <span class="pef-lcard__id">{{ it.item_id }}</span>
                      <span v-if="Number(it.item_pv || 0)">PV {{ Number(it.item_pv || 0) }}</span>
                      <span v-if="Number(it.num_likes || 0)">♡ {{ Number(it.num_likes || 0) }}</span>
                    </div>
                  </div>
                </component>
              </div>
            </template>

            <template v-if="linkedSold.length">
              <div class="pef-linked__title">
                {{ t('inventory.linkedSold') }}
                <span class="pef-tab-count">{{ linkedSold.length }}</span>
              </div>
              <div class="pef-linked-grid">
                <component
                  v-for="o in linkedSold"
                  :is="marketItemUrl(o.order_no, o.platform) ? 'a' : 'div'"
                  :key="`so-${o.order_no}`"
                  class="pef-lcard"
                  :href="marketItemUrl(o.order_no, o.platform) || undefined"
                  :target="marketItemUrl(o.order_no, o.platform) ? '_blank' : undefined"
                  :rel="marketItemUrl(o.order_no, o.platform) ? 'noopener' : undefined"
                >
                  <div class="pef-lcard__thumb">
                    <img v-if="o.thumbnail" v-seq-src="mercariImageUrl(o.thumbnail)" referrerpolicy="no-referrer" />
                    <span v-else class="pef-lcard__noimg">{{ t('inventory.noImage') }}</span>
                  </div>
                  <div class="pef-lcard__body">
                    <div class="pef-lcard__top">
                      <el-tag
                        size="small"
                        effect="dark"
                        :type="marketPlatformOf(o.order_no, o.platform) === 'yahoo' ? 'warning' : 'danger'"
                      >{{ marketPlatformOf(o.order_no, o.platform) === 'yahoo' ? t('inventory.platformNameYahoo') : t('inventory.platformNameMercari') }}</el-tag>
                      <el-tag
                        v-if="linkedOrderStatusMap[o.status]"
                        size="small"
                        :type="linkedOrderStatusMap[o.status].tag"
                      >{{ linkedOrderStatusMap[o.status].label }}</el-tag>
                      <span class="pef-lcard__price">¥{{ Number(o.amount || 0) }}</span>
                    </div>
                    <div class="pef-lcard__name">{{ o.remark || o.order_no }}</div>
                    <div class="pef-lcard__meta">
                      <span class="pef-lcard__id">{{ o.order_no }}</span>
                      <span v-if="o.quantity">×{{ o.quantity }}</span>
                      <span v-if="o.order_date">{{ String(o.order_date).slice(0, 10) }}</span>
                      <span v-if="o.customer_name">{{ o.customer_name }}</span>
                    </div>
                  </div>
                </component>
              </div>
            </template>

            <template v-if="linkedManualOutbounds.length">
              <div class="pef-linked__title">
                {{ t('inventory.linkedManualOutbound') }}
                <span class="pef-tab-count">{{ linkedManualOutbounds.length }}</span>
              </div>
              <el-table :data="linkedManualOutbounds" size="small" class="pef-batch-table">
                <el-table-column :label="t('inventory.linkedManualOutboundTime')" width="160">
                  <template #default="{ row }">{{ row.created_at || '-' }}</template>
                </el-table-column>
                <el-table-column :label="t('inventory.batchNo')" width="64" align="center">
                  <template #default="{ row }">#{{ row.batch_no || '-' }}</template>
                </el-table-column>
                <el-table-column :label="t('inventory.belongingShelf')" min-width="110">
                  <template #default="{ row }">
                    <span :class="{ 'cell-muted': !row.warehouse_name }">{{ row.warehouse_name || t('inventory.defaultWarehouse') }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('inventory.batchQuantity')" width="64" align="center">
                  <template #default="{ row }">−{{ Number(row.quantity || 0) }}</template>
                </el-table-column>
                <el-table-column :label="t('inventory.batchRemark')" min-width="140">
                  <template #default="{ row }">
                    <span :class="{ 'cell-muted': !row.remark }">{{ row.remark || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('inventory.linkedManualOutboundOperator')" width="96">
                  <template #default="{ row }">{{ row.operator || '-' }}</template>
                </el-table-column>
              </el-table>
            </template>

            <div
              v-if="!linkedItemsLoading && !linkedListings.length && !linkedSold.length && !linkedManualOutbounds.length"
              class="pef-linked-empty"
            >{{ t('inventory.noLinkedItems') }}</div>
          </div>
        </el-tab-pane>
        </el-tabs>
        </section>
        </div>
        <aside
          class="product-edit-dialog-layout__aside product-edit-dialog-layout__aside--images"
          :class="{ 'product-edit-dialog-layout__aside--file-drop-hover': inventoryImagesPanelDropHover }"
          @dragover.prevent="onInventoryImagesPanelDragOver($event)"
          @dragleave="onInventoryImagesPanelDragLeave($event)"
          @drop.prevent="onInventoryImagesPanelDrop($event)"
        >
          <div class="inventory-images-aside-block">
            <div class="inventory-images-aside-header">
              <span class="inventory-images-aside-header__label">{{ t('inventory.productImages') }}</span>
              <el-button
                v-if="showCombinedEditDetail"
                type="primary"
                plain
                size="small"
                :loading="combinedEditDetailLoading"
                @click="openCombinedLinkImageDialog"
              >
                {{ t('inventory.linkImage') }}
              </el-button>
              <el-button
                v-if="form.images.length < MAX_INVENTORY_IMAGES"
                plain
                size="small"
                @click="triggerInventoryImageFilePick(-1, 'pick')"
              >
                {{ t('common.upload') }}
              </el-button>
              <!-- 框选识别条码：自动识别没认出来（条码太小 / 模糊 / 图里有多个条码）时手动框一下。
                   新建（商品入库）时也一直显示，没图时点了提示先上传 -->
              <el-button
                v-if="Number(form.is_combined || 0) !== 1"
                plain
                size="small"
                @click="openRegionRecognize('barcode')"
              >{{ t('inventory.barcodeRegionBtn') }}</el-button>
              <span v-if="form.images.length >= MAX_INVENTORY_IMAGES" class="img-count-hint">{{ t('inventory.reachedLimit') }}</span>
              <span class="inventory-images-aside-header__count">{{ form.images.length }} / {{ MAX_INVENTORY_IMAGES }}</span>
            </div>
            <el-form-item
              prop="image_front"
              label=""
              class="inventory-images-form-item inventory-images-form-item--combined inventory-images-form-item--combined-grid inventory-images-form-item--no-label"
            >
              <div class="inventory-images-grid inventory-images-grid--combined">
                <div
                  v-for="(imgUrl, imgIdx) in form.images"
                  :key="`inv-img-${imgIdx}-${imgUrl || ''}`"
                  class="inventory-image-cell inventory-image-cell--compact"
                  :class="{
                    'inventory-image-cell--draggable': form.images.length > 1 && !!imgUrl,
                    'inventory-image-cell--drag-active': inventoryImageDragFrom === imgIdx,
                    'inventory-image-cell--drop-hover':
                      inventoryImageDropHoverIndex === imgIdx &&
                      inventoryImageDragFrom >= 0 &&
                      inventoryImageDragFrom !== imgIdx
                  }"
                  :draggable="!archive && form.images.length > 1 && !!imgUrl"
                  :title="t('inventory.dragToReorder')"
                  @dragstart="onInventoryImageDragStart(imgIdx, $event)"
                  @dragend="onInventoryImageDragEnd"
                  @dragover.prevent="onInventoryImageDragOver(imgIdx, $event)"
                  @dragleave="onInventoryImageDragLeave(imgIdx, $event)"
                  @drop.prevent="onInventoryImageDrop(imgIdx)"
                >
                  <div class="inventory-image-cell__frame inventory-image-cell__frame--badge">
                    <span class="inventory-image-cell__badge">{{ imgIdx === 0 ? t('inventory.primaryImage') : t('inventory.imageN', { n: imgIdx + 1 }) }}</span>
                    <div
                      class="image-upload-area inventory-form-image-area"
                      :class="{ 'inventory-form-image-area--empty': !imgUrl }"
                      @click="!imgUrl && openProductImageSource(imgIdx)"
                    >
                      <el-image
                        v-if="imgUrl"
                        class="inventory-form-preview-img"
                        :src="inventoryFormImageSrcByIndex(imgIdx)"
                        :preview-src-list="inventoryFormImagePreviewList()"
                        :initial-index="imgIdx"
                        :hide-on-click-modal="true"
                        :preview-teleported="true"
                        :z-index="5000"
                        fit="cover"
                        referrerpolicy="no-referrer"
                      />
                      <div v-else class="upload-placeholder">
                        <el-icon size="32" color="#4a5a72"><Camera /></el-icon>
                      </div>
                    </div>
                    <button
                      type="button"
                      class="inventory-image-cell__remove"
                      :title="t('inventory.remove')"
                      @click.stop="removeInventoryFormImageAt(imgIdx)"
                    >
                      <el-icon :size="14"><Delete /></el-icon>
                    </button>
                  </div>
                  <div
                    v-if="inventoryFormImmediateImageUpload && noBarcodeImgUpload[imgIdx]?.uploading"
                    class="nb-inventory-upload-progress"
                  >
                    <el-progress :percentage="noBarcodeImgUpload[imgIdx].percent" :stroke-width="10" />
                  </div>
                  <div class="img-actions img-actions--inline">
                    <el-button
                      v-if="imgUrl"
                      size="small"
                      type="primary"
                      text
                      @click.stop="replaceInventoryFormImageAt(imgIdx)"
                    >
                      {{ t('inventory.replace') }}
                    </el-button>
                    <el-button
                      v-if="imgUrl"
                      size="small"
                      type="primary"
                      text
                      :loading="inventoryImageRotatingIndex === imgIdx"
                      :disabled="inventoryImageRotatingIndex >= 0 || !!noBarcodeImgUpload[imgIdx]?.uploading"
                      @click.stop="rotateInventoryFormImageAt(imgIdx)"
                    >
                      {{ t('inventory.rotate') }}
                    </el-button>
                  </div>
                </div>
                <div
                  v-if="form.images.length < MAX_INVENTORY_IMAGES"
                  class="inventory-image-cell inventory-image-cell--add inventory-image-cell--compact"
                >
                  <div
                    class="image-upload-area inventory-form-image-area inventory-form-image-area--empty inventory-image-cell__add-placeholder"
                    @click="openProductImageSource(-1)"
                  >
                    <div class="upload-placeholder">
                      <el-icon size="32" color="#4a5a72"><Camera /></el-icon>
                      <span class="img-add-hint">{{ t('inventory.canAddMore', { n: MAX_INVENTORY_IMAGES - form.images.length }) }}</span>
                    </div>
                  </div>
                  <div
                    v-if="inventoryFormImmediateImageUpload && noBarcodeImgUpload[form.images.length]?.uploading"
                    class="nb-inventory-upload-progress"
                  >
                    <el-progress :percentage="noBarcodeImgUpload[form.images.length].percent" :stroke-width="10" />
                  </div>
                </div>
              </div>
              <input
                ref="fileInputInventoryPick"
                type="file"
                accept="image/*"
                style="display: none"
                @change="handleInventoryImageFileChange"
              />
              <input
                ref="fileInputInventoryCapture"
                type="file"
                accept="image/*"
                :capture="isIOS ? 'environment' : undefined"
                style="display: none"
                @change="handleInventoryImageFileChange"
              />
            </el-form-item>
          </div>
        </aside>
        <aside
          v-if="showCombinedEditDetail"
          class="product-edit-dialog-layout__aside product-edit-dialog-layout__aside--combined"
          v-loading="combinedEditDetailLoading"
        >
          <div class="combined-edit-aside-inner">
          <div class="combined-edit-aside-title">{{ t('inventory.combinedComponentsDetail') }}</div>
          <div class="combined-edit-aside-list">
            <div
              v-for="row in combinedEditDetailRows"
              :key="row.inventory_id"
              class="combined-edit-aside-item"
            >
              <div class="combined-edit-aside-item__thumb">
                <el-image
                  v-if="inventoryRowPrimaryImage(row)"
                  class="combined-edit-aside-item__img"
                  :src="thumbUrl(inventoryRowPrimaryImage(row))"
                  :preview-src-list="combinedAsideImagePreviewList(row)"
                  :hide-on-click-modal="true"
                  :preview-teleported="true"
                  :z-index="4000"
                  fit="cover"
                  referrerpolicy="no-referrer"
                >
                  <template #error>
                    <span class="combined-edit-aside-item__img-fallback">-</span>
                  </template>
                </el-image>
                <div v-else class="combined-edit-aside-item__img-placeholder">{{ t('inventory.noImage') }}</div>
              </div>
              <div class="combined-edit-aside-item__body">
                <div class="combined-edit-aside-item__title-row">
                  <div class="combined-edit-aside-item__title">
                    {{ t('inventory.mgmtPrefix') }} {{ row.inventory_id }} · {{ row.name || '—' }}
                  </div>
                  <div class="combined-edit-aside-item__actions">
                    <el-button
                      v-if="!row.loadError"
                      class="combined-edit-aside-item__jump"
                      size="small"
                      type="primary"
                      link
                      @click="openCombinedComponentEdit(row)"
                    >{{ t('inventory.viewComponentProduct') }}</el-button>
                    <el-button
                      class="combined-edit-aside-item__remove"
                      size="small"
                      type="danger"
                      link
                      :disabled="archive || combinedComponentRemoving || combinedEditDetailRows.length <= 1"
                      @click="removeCombinedComponentRow(row)"
                    >{{ t('inventory.removeCombinedComponent') }}</el-button>
                  </div>
                </div>
                <div class="combined-edit-aside-item__meta">
                  <span>{{ t('inventory.perSet') }} <strong>{{ row.per_combo_quantity }}</strong></span>
                  <span v-if="row.loadError" class="combined-edit-aside-item__err">{{ row.loadError }}</span>
                  <span v-else>{{ t('inventory.stockColumn') }} <strong>{{ row.current_quantity ?? '—' }}</strong></span>
                </div>

                <div
                  v-if="!row.loadError && inventoryRowImages(row).length > 1"
                  class="combined-edit-aside-item__thumb-strip"
                >
                  <el-image
                    v-for="(imgUrl, imgIdx) in inventoryRowImages(row).slice(1)"
                    :key="`${row.inventory_id}-aside-${imgIdx}`"
                    class="combined-edit-aside-item__img-mini"
                    :src="thumbUrl(imgUrl, 64)"
                    :preview-src-list="combinedAsideImagePreviewList(row)"
                    :initial-index="imgIdx + 1"
                    :hide-on-click-modal="true"
                    :preview-teleported="true"
                    :z-index="4000"
                    fit="cover"
                    referrerpolicy="no-referrer"
                  />
                </div>
              </div>
            </div>
            <div v-if="!combinedEditDetailLoading && combinedEditDetailRows.length === 0" class="combined-edit-aside-empty">
              {{ t('inventory.noCombinedItemsParsed') }}
            </div>
          </div>
          </div>
        </aside>
        <aside
          v-if="showUsedInCombos"
          class="product-edit-dialog-layout__aside product-edit-dialog-layout__aside--combined"
          v-loading="usedInCombosLoading"
        >
          <div class="combined-edit-aside-inner">
          <div class="combined-edit-aside-title">{{ t('inventory.usedInCombosTitle') }}</div>
          <div class="combined-edit-aside-list">
            <div
              v-for="row in usedInCombosRows"
              :key="row.combined_id"
              class="combined-edit-aside-item"
            >
              <div class="combined-edit-aside-item__thumb">
                <el-image
                  v-if="inventoryRowPrimaryImage(row)"
                  class="combined-edit-aside-item__img"
                  :src="thumbUrl(inventoryRowPrimaryImage(row))"
                  :preview-src-list="combinedAsideImagePreviewList(row)"
                  :hide-on-click-modal="true"
                  :preview-teleported="true"
                  :z-index="4000"
                  fit="cover"
                  referrerpolicy="no-referrer"
                >
                  <template #error>
                    <span class="combined-edit-aside-item__img-fallback">-</span>
                  </template>
                </el-image>
                <div v-else class="combined-edit-aside-item__img-placeholder">{{ t('inventory.noImage') }}</div>
              </div>
              <div class="combined-edit-aside-item__body">
                <div class="combined-edit-aside-item__title-row">
                  <div class="combined-edit-aside-item__title">
                    {{ t('inventory.mgmtPrefix') }} {{ row.combined_id }} · {{ row.name || '—' }}
                  </div>
                  <el-button
                    class="combined-edit-aside-item__jump"
                    size="small"
                    type="primary"
                    link
                    @click="openUsedInComboEdit(row)"
                  >{{ t('inventory.viewCombinedProduct') }}</el-button>
                </div>
                <div class="combined-edit-aside-item__meta">
                  <span>{{ t('inventory.perSet') }} <strong>{{ row.per_combo_quantity }}</strong></span>
                  <span>{{ t('inventory.combinedSetsLabel') }} <strong>{{ row.combo_quantity }}</strong></span>
                  <span>{{ t('inventory.combinedReservedLabel') }} <strong>{{ row.reserved_quantity }}</strong></span>
                </div>
              </div>
            </div>
          </div>
          </div>
        </aside>
      </div>
      </el-form>
    </el-dialog>

    <el-dialog
      v-model="combinedLinkImageDialogVisible"
      :title="t('inventory.linkImage')"
      :width="isMobile ? '94vw' : '560px'"
      append-to-body
      destroy-on-close
      class="combined-link-image-dialog"
    >
      <p class="combined-link-image-dialog__hint">
        {{ t('inventory.linkImageHint') }}
      </p>
      <div v-loading="combinedEditDetailLoading" class="combined-link-image-dialog__body">
        <template v-if="combinedEditDetailRows.length">
          <div
            v-for="row in combinedEditDetailRows"
            :key="`link-${row.inventory_id}`"
            class="combined-link-image-dialog__group"
          >
            <div class="combined-link-image-dialog__group-title">
              {{ t('inventory.mgmtPrefix') }} {{ row.inventory_id }} · {{ row.name || '—' }}
            </div>
            <div
              v-if="!row.loadError && inventoryRowImages(row).length"
              class="combined-edit-aside-item__pick-grid"
            >
              <div
                v-for="(imgUrl, imgIdx) in inventoryRowImages(row)"
                :key="`${row.inventory_id}-dlg-pick-${imgIdx}`"
                class="combined-edit-aside-item__pick-cell"
                :class="{ 'combined-edit-aside-item__pick-cell--selected': isImageInCombinedForm(imgUrl) }"
                role="button"
                tabindex="0"
                @click="pickComponentImageForCombinedForm(imgUrl)"
                @keyup.enter="pickComponentImageForCombinedForm(imgUrl)"
              >
                <el-image
                  class="combined-edit-aside-item__pick-img"
                  :src="thumbUrl(imgUrl, 96)"
                  :preview-src-list="[]"
                  fit="cover"
                  referrerpolicy="no-referrer"
                />
                <span
                  v-if="isImageInCombinedForm(imgUrl)"
                  class="combined-edit-aside-item__pick-badge"
                >{{ t('inventory.alreadySelected') }}</span>
              </div>
            </div>
            <div v-else-if="row.loadError" class="combined-link-image-dialog__empty">
              {{ row.loadError }}
            </div>
            <div v-else class="combined-link-image-dialog__empty">{{ t('inventory.mgmtNoImage') }}</div>
          </div>
        </template>
        <div v-else-if="!combinedEditDetailLoading" class="combined-link-image-dialog__empty">
          {{ t('inventory.noComponentsRetry') }}
        </div>
      </div>
      <template #footer>
        <el-button type="primary" @click="combinedLinkImageDialogVisible = false">{{ t('inventory.done') }}</el-button>
      </template>
    </el-dialog>

    <!-- 桌面端正/背面：getUserMedia 预览；先「拍照」预览，再「确认拍照」才写入表单 -->
    <el-dialog
      v-model="productImgCameraVisible"
      :title="productImgCameraTitle"
      :width="isMobile ? '94vw' : '560px'"
      class="scan-dialog"
      destroy-on-close
      @closed="onProductImgCameraClosed"
    >
      <div class="scan-box">
        <div v-if="inventoryCameraDevices.length > 0" class="camera-device-row">
          <span class="camera-device-label">{{ t('inventory.camera') }}</span>
          <el-select
            v-model="productImgCameraSelectId"
            :placeholder="t('inventory.selectCamera')"
            class="camera-device-select"
            :disabled="Boolean(productImgPreviewUrl) || productImgCapturing"
            @change="onProductImgCameraDeviceChanged"
          >
            <el-option
              v-for="d in inventoryCameraDevices"
              :key="d.deviceId"
              :label="d.label"
              :value="d.deviceId"
            />
          </el-select>
        </div>
        <video
          v-show="!productImgPreviewUrl"
          ref="productImgVideoRef"
          class="scan-video"
          autoplay
          playsinline
          muted
        />
        <img
          v-show="productImgPreviewUrl"
          :src="productImgPreviewUrl || undefined"
          class="scan-video product-img-preview-still"
          :alt="t('inventory.preview')"
        />
        <div class="scan-tip">
          {{
            productImgPreviewUrl
              ? t('inventory.confirmShotTip')
              : t('inventory.shotPreviewTip')
          }}
        </div>
        <div v-if="nbCameraUploading" class="nb-inventory-upload-progress nb-inventory-upload-progress--camera">
          <el-progress :percentage="nbCameraUploadPercent" :stroke-width="10" />
          <div class="nb-inventory-upload-hint">{{ t('inventory.uploadingImage') }}</div>
        </div>
      </div>
      <template #footer>
        <template v-if="!productImgPreviewUrl">
          <el-button @click="productImgCameraVisible = false">{{ t('common.cancel') }}</el-button>
          <el-button type="primary" :loading="productImgCapturing" @click="takeProductImgDraft">{{ t('inventory.takePhoto') }}</el-button>
        </template>
        <template v-else>
          <el-button @click="retakeProductImg" :disabled="nbCameraUploading">{{ t('inventory.retakePhoto') }}</el-button>
          <el-button type="primary" :loading="productImgCapturing" @click="applyProductImgConfirm">{{ t('inventory.confirmPhoto') }}</el-button>
        </template>
      </template>
    </el-dialog>

    <el-dialog
      v-model="combinedProductDialogVisible"
      :title="t('inventory.combinedProduct')"
      :width="isMobile ? '94vw' : '720px'"
      class="product-dialog combined-product-dialog"
      destroy-on-close
    >
      <el-form :model="combinedProductForm" label-width="112px" class="combined-product-form">
        <el-form-item :label="t('inventory.productNameCol')" required>
          <el-input v-model="combinedProductForm.name" clearable />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item :label="t('inventory.combinedQuantity')" required>
              <el-input
                v-model="combinedProductForm.quantity"
                inputmode="numeric"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item :label="t('inventory.unitPrice')">
              <el-input v-model="combinedProductForm.price" inputmode="numeric" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="t('inventory.combinedComponents')" required>
          <div class="combined-product-items">
            <div v-for="item in combinedProductRows" :key="item.id" class="combined-product-item">
              <div class="combined-product-item__thumb">
                <el-image
                  v-if="inventoryRowPrimaryImage(item)"
                  class="combined-product-item__img"
                  :src="thumbUrl(inventoryRowPrimaryImage(item))"
                  :preview-src-list="inventoryRowImages(item).length ? inventoryRowImages(item) : [inventoryRowPrimaryImage(item)]"
                  :hide-on-click-modal="true"
                  :preview-teleported="true"
                  :z-index="4000"
                  fit="cover"
                  referrerpolicy="no-referrer"
                >
                  <template #error>
                    <span class="combined-product-item__thumb-fallback">-</span>
                  </template>
                </el-image>
                <div v-else class="combined-product-item__thumb-placeholder">
                  <span>{{ t('inventory.noFrontImage') }}</span>
                </div>
              </div>
              <div class="combined-product-item__main">
                <div class="combined-product-item__name">
                  {{ t('inventory.mgmtPrefix') }} {{ item.id }} · {{ item.name || '-' }}
                </div>
                <div class="combined-product-item__meta">
                  {{ t('inventory.currentStockUsePerSet', { qty: Number(item.quantity || 0) }) }}
                </div>
              </div>
              <el-input
                v-model="item.combine_quantity"
                class="combined-product-item__qty"
                inputmode="numeric"
                @blur="normalizeCombinedProductItemQty(item)"
              />
            </div>
          </div>
        </el-form-item>
        <el-form-item :label="t('common.remark')">
          <el-input
            v-model="combinedProductForm.description"
            type="textarea"
            :rows="3"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="combinedProductDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="combinedProductSubmitting" @click="submitCombinedProduct">
          {{ t('inventory.createCombinedProduct') }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 加入系列：可多选已有系列，或直接输入新名字新建；只加入、不移出（useInventorySeries.js） -->
    <el-dialog
      v-model="seriesDialogVisible"
      :title="t('inventory.seriesAdd')"
      :width="isMobile ? '94vw' : '480px'"
      destroy-on-close
    >
      <el-form label-position="top" class="series-dialog-form" @submit.prevent>
        <el-form-item :label="t('inventory.seriesDialogLabel')">
          <el-select
            v-model="seriesDialogValue"
            class="series-dialog-select"
            :placeholder="t('inventory.seriesPickOrCreate')"
            multiple
            filterable
            allow-create
            default-first-option
            clearable
          >
            <el-option v-for="s in seriesOptions" :key="s.id" :label="s.name" :value="s.id">
              <span class="series-option">
                <span>{{ s.name }} <span class="cell-muted">({{ s.item_count }})</span></span>
                <el-button link type="danger" size="small" @click.stop="deleteSeries(s)">{{ t('inventory.seriesDelete') }}</el-button>
              </span>
            </el-option>
          </el-select>
          <div class="cell-muted series-dialog-hint">{{ t('inventory.seriesDialogHint', { count: listingPickIds.size }) }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="seriesDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="seriesSubmitting" @click="submitSeriesDialog">
          {{ t('common.confirm') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="batchWarehouseDialogVisible"
      :title="t('inventory.batchChangeWarehouse')"
      :width="isMobile ? '94vw' : '480px'"
      destroy-on-close
    >
      <p class="cell-muted">{{ t('inventory.batchWarehouseHint', { count: listingPickIds.size }) }}</p>
      <el-cascader
        v-model="batchWarehousePath"
        :options="warehouseCascaderOptionsWithDefault"
        :props="warehouseCascaderProps"
        separator="-"
        :placeholder="t('inventory.warehouseShelfArrowPlaceholder')"
        popper-class="product-type-cascader-popper"
        style="width: 100%"
      />
      <template #footer>
        <el-button @click="batchWarehouseDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="batchWarehouseSubmitting" @click="submitBatchWarehouse">
          {{ t('common.confirm') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="noCodeInboundVisible"
      :title="t('inventory.noCodeInbound')"
      :width="isMobile ? '94vw' : '480px'"
      destroy-on-close
    >
      <!-- data-scanner-capture：焦点在货架选择框里时扫码枪扫货架码也交给 onScannerCode -->
      <el-form
        data-scanner-capture
        class="no-code-inbound-form"
        :label-position="isMobile ? 'top' : 'right'"
        label-width="auto"
        @submit.prevent
      >
        <el-form-item :label="t('inventory.belongingShelf')">
          <el-cascader
            v-model="noCodeInboundPath"
            :options="warehouseCascaderOptions"
            :props="warehouseCascaderProps"
            separator="-"
            :placeholder="t('inventory.warehouseShelfArrowPlaceholder')"
            popper-class="product-type-cascader-popper"
            class="no-code-inbound-form__control"
          />
        </el-form-item>
        <!-- 入库数量：只能下拉选 1–100，不可输入；扫货架码后自动展开，选定即开始拍照 -->
        <el-form-item :label="t('inventory.noCodeInboundQty')">
          <el-select
            ref="noCodeInboundQtyRef"
            v-model="noCodeInboundQty"
            :filterable="false"
            :placeholder="t('inventory.noCodeInboundPickQty')"
            automatic-dropdown
            class="no-code-inbound-form__control"
            @change="onNoCodeInboundQtyChange"
          >
            <el-option v-for="n in NO_CODE_INBOUND_QTY_OPTIONS" :key="n" :label="String(n)" :value="n" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="noCodeInboundVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="confirmNoCodeInbound">{{ t('inventory.noCodeInboundStart') }}</el-button>
      </template>
    </el-dialog>

    <!-- 专用出品：填买家名、价格与数量，其余跟随主商品（见 script.js openDedicatedListing） -->
    <el-dialog
      v-model="dedicatedDialogVisible"
      :title="t('inventory.dedicatedListing')"
      :width="isMobile ? '94vw' : '480px'"
      append-to-body
      destroy-on-close
      class="product-dialog"
    >
      <!-- 单独包一层：`.product-dialog .el-dialog__body` 是 display:flex -->
      <div class="dedicated-dialog-body">
        <div class="dedicated-source">
          <div class="dedicated-source__main">
            <div class="dedicated-source__id">{{ t('inventory.mgmtPrefix') }} {{ form.id ?? '-' }}</div>
            <div class="dedicated-source__name">{{ form.listing_title || form.name || '-' }}</div>
          </div>
        </div>
        <el-form :model="dedicatedForm" label-position="top" class="dedicated-product-form" @submit.prevent>
          <div class="dedicated-form-row">
            <el-form-item :label="t('inventory.dedicatedBuyerName')" required>
              <el-input
                v-model="dedicatedForm.buyer_name"
                maxlength="20"
                clearable
              />
            </el-form-item>
            <el-form-item :label="t('inventory.dedicatedPrice')" required>
              <el-input-number v-model="dedicatedForm.price" :min="1" :step="100" :controls="false" />
            </el-form-item>
          </div>
          <el-form-item :label="t('inventory.dedicatedQuantity', { max: dedicatedMaxQty })" required>
            <el-input-number v-model="dedicatedForm.quantity" :min="1" :max="Math.max(1, dedicatedMaxQty)" :step="1" step-strictly />
          </el-form-item>
          <el-form-item :label="t('inventory.dedicatedTitle')">
            <el-input :model-value="dedicatedTitlePreview" readonly />
          </el-form-item>
          <el-form-item :label="t('inventory.dedicatedDescLine')">
            <el-input :model-value="dedicatedDescLinePreview" readonly />
          </el-form-item>
          <div class="dedicated-hint">{{ t('inventory.dedicatedHint', { name: String(dedicatedForm.buyer_name || '').trim() || '○○' }) }}</div>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="dedicatedDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button
          type="success"
          :disabled="!dedicatedCanSubmit"
          @click="submitDedicatedListing"
        >{{ t('inventory.dedicatedConfirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="scanVisible"
      :title="t('inventory.cameraScanBarcode')"
      :width="isMobile ? '94vw' : '640px'"
      class="scan-dialog"
      @closed="stopScan"
    >
      <div class="scan-box">
        <video ref="videoRef" class="scan-video" autoplay playsinline muted />
        <div class="scan-tip">
          <span v-if="scanning" class="scanning-hint">{{ t('inventory.recognizing') }}</span>
          <span v-else>{{ t('inventory.barcodeCenterTip') }}</span>
        </div>
      </div>
      <template #footer>
        <el-button @click="scanVisible = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>

    <!-- 拍照扫码降级方案（iOS Safari / 非安全上下文）-->
    <input
      ref="cameraInputRef"
      type="file"
      accept="image/*"
      :capture="canPickImageWithCamera ? 'environment' : undefined"
      style="display:none"
      @change="handleCameraCapture"
    />

    <!-- 入库成功：全屏大图 1 秒后缩小消失（pointer-events: none，不挡扫码与点击） -->
    <Teleport to="body">
      <Transition name="inbound-flash">
        <div v-if="inboundFlash" :key="inboundFlash.key" class="inbound-flash">
          <div class="inbound-flash-card">
            <img v-if="inboundFlash.image" :src="inboundFlash.image" class="inbound-flash-img" />
            <img v-if="inboundFlash.shelfImage" :src="inboundFlash.shelfImage" class="inbound-flash-img inbound-flash-shelf" />
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- ===== 连续扫码对话框 ===== -->
    <el-dialog
      v-model="contScanVisible"
      :width="isMobile ? '94vw' : '580px'"
      class="scan-dialog"
      @opened="contState === 'gun-waiting' && focusContGunInput()"
      @closed="stopContScan"
    >
      <!-- 标题处只显示当前扫到的条码图（数字肉眼不好辨认，对着实物条码看图形更快）；还没扫到时显示标题文字。
           深色主题下用浅色线条 + 透明底的版本 -->
      <template #header="{ titleId, titleClass }">
        <div class="cont-dialog-header">
          <img
            v-if="contHeaderBarcode && barcodeImageUrl(contHeaderBarcode, { dark: true })"
            :id="titleId"
            :src="barcodeImageUrl(contHeaderBarcode, { dark: true })"
            :alt="contHeaderBarcode"
            class="cont-header-barcode"
          />
          <span v-else :id="titleId" :class="titleClass">{{ t('inventory.barcodeInbound') }}</span>
          <!-- 扫到的商品名放在条码右边，点它打开该商品 -->
          <a
            v-if="contHeaderName"
            class="cont-header-name"
            role="button"
            tabindex="0"
            :title="t('inventory.scannerViewItem', { code: contInventory?.mgmt_code || contInventory?.id })"
            @click="openContInventoryDetail"
            @keydown.enter.prevent="openContInventoryDetail"
          >{{ contHeaderName }}</a>
        </div>
      </template>
      <!-- 扫码枪：等扫码（键盘输入，见 useBarcodeScanner）；输入框也可手动输入条码回车 -->
      <div v-if="contState === 'gun-waiting'" class="gun-waiting-box" data-scanner-capture>
        <!-- 上一件扫码枪入库的结果：左商品图、右货架号贴纸 -->
        <div v-if="contGunLast" class="gun-result">
          <div class="gun-result-imgs">
            <!-- 点商品图打开该商品详情表单 -->
            <img v-if="contGunLast.image" :src="contGunLast.image" class="gun-result-img gun-result-link" @click="openGunLastDetail" />
            <div v-else class="gun-result-img cont-pick-img--empty gun-result-link" @click="openGunLastDetail"><el-icon size="32"><Picture /></el-icon></div>
            <img v-if="contGunLast.shelfImage" :src="contGunLast.shelfImage" class="gun-result-img gun-result-shelf" />
          </div>
          <span class="gun-last-ok">
            {{ t(contGunLast.classified ? 'inventory.scannerClassifiedOk' : 'inventory.scannerInboundOk', { n: contGunLast.quantity, qty: contGunLast.newQuantity }) }}
          </span>
          <span class="product-meta-name">{{ contGunLast.name }}</span>
          <span class="cont-pick-sub">{{ contGunLast.place }}</span>
        </div>
        <!-- 点摄像机图标改用摄像头扫码 -->
        <el-tooltip :content="t('inventory.scannerUseCamera')" placement="top">
          <button type="button" class="gun-camera-btn" :aria-label="t('inventory.scannerUseCamera')" @click="openContScan">
            <el-icon size="40"><VideoCamera /></el-icon>
          </button>
        </el-tooltip>
        <el-input
          ref="contGunInputRef"
          v-model="contGunInput"
          clearable
          @keydown.enter.prevent="submitContGunInput"
        />
      </div>

      <!-- 一个条码对应多件商品：选要入库的那一件 -->
      <div v-if="contState === 'pick'" class="cont-result">
        <p class="gun-waiting-tip">{{ t(contCandidates.length > 1 ? 'inventory.scannerPickItem' : 'inventory.scannerPickItemMulti') }}</p>
        <div class="cont-pick-list">
          <div
            v-for="c in contCandidates"
            :key="c.id"
            class="cont-pick-item"
            role="button"
            tabindex="0"
            @click="pickContCandidate(c.id)"
          >
            <img v-if="c.image" :src="c.image" class="cont-pick-img" />
            <div v-else class="cont-pick-img cont-pick-img--empty"><el-icon><Picture /></el-icon></div>
            <div class="cont-pick-meta">
              <span class="product-meta-name">{{ c.name || t('inventory.unnamed') }}</span>
              <span class="cont-pick-sub">{{ c.mgmt_code || c.id }} · {{ c.barcode_code || c.product_barcode }} · {{ c.owner_user_name || '-' }}</span>
            </div>
          </div>
          <!-- 一码多货：同一条码下来了一款新图案，另建商品并重新拍照 -->
          <div
            v-if="contMultiMode"
            class="cont-pick-item cont-pick-item--new"
            role="button"
            tabindex="0"
            @click="openNewVariantFromScan"
          >
            <div class="cont-pick-img cont-pick-img--empty"><el-icon><Plus /></el-icon></div>
            <div class="cont-pick-meta">
              <span class="product-meta-name">{{ t('inventory.scannerNewVariant') }}</span>
              <span class="cont-pick-sub">{{ t('inventory.scannerNewVariantSub', { code: `${contFamily?.code || contBarcode}-${contFamily?.next_variant || 1}` }) }}</span>
            </div>
          </div>
        </div>
        <div class="cont-actions">
          <el-button @click="resumeContScan">{{ t('inventory.continueScan') }}</el-button>
        </div>
      </div>

      <!-- 选了「新款式」：先扫货架码定位置，再打开建档表单拍照 -->
      <div v-if="contState === 'variant-shelf' && contNewVariant" class="cont-result">
        <div class="barcode-tag">
          <el-icon><Tickets /></el-icon>
          <span>{{ contNewVariant.code }}-{{ contNewVariant.variant }}</span>
        </div>
        <p class="gun-need-shelf">{{ t('inventory.scannerNewVariantShelfHint', { code: `${contNewVariant.code}-${contNewVariant.variant}` }) }}</p>
        <div class="cont-actions">
          <el-button @click="resumeContScan">{{ t('inventory.continueScan') }}</el-button>
          <el-button v-if="contScanMode !== 'gun'" type="primary" plain @click="createNewVariantFromScan()">
            {{ t('inventory.scannerNewVariantSkipShelf') }}
          </el-button>
        </div>
      </div>

      <!-- 扫码中：显示摄像头（多摄像头时可选设备，选择会记住到本机） -->
      <div v-show="contState === 'scanning'" class="scan-box">
        <div v-if="inventoryCameraDevices.length > 0" class="camera-device-row">
          <span class="camera-device-label">{{ t('inventory.camera') }}</span>
          <el-select
            v-model="inventoryCameraSelectId"
            :placeholder="t('inventory.selectCamera')"
            class="camera-device-select"
            @change="onContCameraDeviceChanged"
          >
            <el-option
              v-for="d in inventoryCameraDevices"
              :key="d.deviceId"
              :label="d.label"
              :value="d.deviceId"
            />
          </el-select>
        </div>
        <video ref="contVideoRef" class="scan-video" autoplay playsinline muted />
        <div class="scan-tip">
          <span v-if="contScanning" class="scanning-hint">{{ t('inventory.recognizing') }}</span>
          <span v-else>{{ t('inventory.alignBarcodeToCamera') }}</span>
        </div>
      </div>

      <!-- iOS / HTTP 降级：拍照按钮 -->
      <div v-if="contState === 'ios-fallback'" class="ios-fallback-box">
        <el-icon size="50" color="#4a5a72"><Camera /></el-icon>
        <p style="color:#8e9bb3;margin:12px 0">{{ t('inventory.cannotPreviewCameraInPage') }}</p>
        <p v-if="contScanNeedsHttpsHint" class="cont-https-hint">
          {{ t('inventory.httpNotLocalhostHint') }}
        </p>
        <p style="color:#8e9bb3;margin:12px 0">
          {{ canPickImageWithCamera ? t('inventory.alsoTakeOrPickPhoto') : t('inventory.alsoUploadBarcodeImg') }}
        </p>
        <el-button type="primary" @click="triggerContCapture">{{ formImageUploadTip }}</el-button>
      </div>

      <!-- 找到商品（须同时有 contInventory，避免二次入库时 contState 仍为 found 但 product 已清空导致渲染报错、弹窗空白） -->
      <div v-if="contState === 'found' && contInventory" class="cont-result" data-scanner-capture>
        <div class="product-images-row">
          <template v-if="inventoryRowImages(contInventory).length">
            <div
              v-for="(u, ci) in inventoryRowImages(contInventory)"
              :key="`cont-img-${ci}`"
              class="result-img-wrap"
            >
              <span class="img-side-label">{{ ci === 0 ? t('inventory.primaryImage') : t('inventory.imageShortN', { n: ci + 1 }) }}</span>
              <el-image
                :src="u"
                :preview-src-list="inventoryRowImages(contInventory)"
                :initial-index="ci"
                :preview-teleported="true"
                :hide-on-click-modal="true"
                fit="cover"
                class="result-img gun-result-link"
              />
            </div>
          </template>
          <div v-else class="no-image-placeholder">
            <el-icon size="40" color="#4a5a72"><Picture /></el-icon>
            <p>{{ t('inventory.noImageYet') }}</p>
          </div>
        </div>
        <div class="product-meta">
          <el-tag v-if="contShelves.length <= 1" size="small" effect="plain">{{ t('inventory.warehouseLabel', { name: contInventory.warehouse_name || t('inventory.notSet') }) }}</el-tag>
          <el-tag v-for="s in (contShelves.length > 1 ? contShelves : [])" :key="s.warehouseId ?? 0" size="small" effect="plain">
            {{ s.name }} × {{ s.quantity }}
          </el-tag>
        </div>
        <div class="cont-quantity-row">
          <span class="cont-quantity-label">{{ t('inventory.thisTimeQuantity') }}</span>
          <el-input-number v-model="contQuantity" :min="1" :max="9999" :step="1" controls-position="right" />
        </div>
        <div class="cont-actions">
          <el-button @click="resumeContScan">{{ t('inventory.continueScan') }}</el-button>
          <el-button type="primary" size="large" :loading="contConfirming" @click="confirmContAction">
            {{ t('inventory.confirmInbound') }} +{{ contQuantity }}
          </el-button>
        </div>
      </div>

      <!-- 未找到商品 -->
      <div v-if="contState === 'notfound'" class="cont-result">
        <div class="notfound-box">
          <el-icon size="44" color="#e6a23c"><Warning /></el-icon>
          <p>{{ t('inventory.barcodeNotRegistered') }}</p>
          <p v-if="contScanMode === 'gun'" class="gun-waiting-tip">{{ t('inventory.scannerNotFoundScanShelf') }}</p>
        </div>
        <div class="cont-actions">
          <el-button @click="resumeContScan">{{ t('inventory.continueScan') }}</el-button>
          <el-button type="primary" @click="openAddFromScan()">{{ t('inventory.addNewItem') }}</el-button>
        </div>
      </div>

      <!-- 扫码枪：选好数量，等扫货架码入库到该货架（默认仓库里的商品同时归类） -->
      <div v-if="contState === 'need-warehouse' && contInventory" class="cont-result" data-scanner-capture>
        <!-- 左右分栏：左 1/3 商品图（可点开放大），右 2/3 所属货架的列表卡片 -->
        <div class="gun-split">
          <el-image
            v-if="inventoryRowImages(contInventory)[0]"
            :src="inventoryRowImages(contInventory)[0]"
            :preview-src-list="inventoryRowImages(contInventory)"
            :preview-teleported="true"
            :hide-on-click-modal="true"
            fit="cover"
            class="gun-split-img gun-result-link"
          />
          <div v-else class="gun-split-img cont-pick-img--empty"><el-icon size="28"><Picture /></el-icon></div>
          <!-- 一个货架一张（先进先出顺序）。层级：第一行仓库，第二行货架名 › 货架号（货架号最醒目）；默认仓库没有货架 -->
          <div class="gun-shelf-cards">
            <div v-for="s in contShelfCards" :key="s.key" class="gun-shelf-card">
              <div class="gun-shelf-card-meta">
                <span class="gun-shelf-card-store"><el-icon><Box /></el-icon>{{ s.store }}</span>
                <span v-if="s.no" class="gun-shelf-card-path">
                  <template v-if="s.shelfName"><span class="gun-shelf-card-name">{{ s.shelfName }}</span><span class="gun-shelf-card-sep">›</span></template>
                  <span class="gun-shelf-card-no">{{ s.no }}</span>
                </span>
                <span v-else class="gun-shelf-card-path gun-shelf-card-none">—</span>
              </div>
              <span class="gun-shelf-card-qty">× {{ s.quantity }}</span>
            </div>
          </div>
        </div>
        <div class="gun-split-foot">
          <div class="cont-quantity-row">
            <span class="cont-quantity-label">{{ t('inventory.thisTimeQuantity') }}</span>
            <el-select v-model="contQuantity" :disabled="contConfirming" style="width: 100px">
              <el-option v-for="n in GUN_QTY_OPTIONS" :key="n" :label="n" :value="n" />
            </el-select>
          </div>
          <el-button :disabled="contConfirming" @click="resumeContScan">{{ t('inventory.continueScan') }}</el-button>
        </div>
        <p v-if="!contMoveExisting" class="gun-need-shelf">{{ t('inventory.scannerPickShelfHint', { n: contQuantity }) }}</p>
      </div>

      <template #footer>
        <!-- data-scanner-capture：刚点过开关时焦点在开关的 checkbox 上，扫码也要交给 onScannerCode，
             否则扫码被忽略、扫码枪的回车还会把开关切回去 -->
        <div class="cont-footer" data-scanner-capture>
          <el-tooltip :content="t('inventory.scannerMultiModeTip')" placement="top">
            <el-switch
              v-model="contMultiMode"
              :active-text="t('inventory.scannerMultiMode')"
              @change="onContMultiModeChange"
            />
          </el-tooltip>
          <el-button @click="contScanVisible = false">{{ t('common.close') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- ===== 条码搜索：扫码枪 / 拍照 / 手动输入，拿到条码后填进关键词搜索 ===== -->
    <el-dialog
      v-model="barcodeSearchVisible"
      :title="t('inventory.barcodeSearch')"
      :width="isMobile ? '94vw' : '440px'"
      @opened="focusBarcodeSearchInput"
    >
      <!-- data-scanner-capture：扫码枪扫进这个输入框时交给 onScannerCode，不会和手输的字符混在一起 -->
      <div data-scanner-capture>
        <p class="gun-waiting-tip">{{ t('inventory.barcodeSearchHint') }}</p>
        <el-input
          ref="barcodeSearchInputRef"
          v-model="barcodeSearchInput"
          clearable
          @keydown.enter.prevent="applyBarcodeSearch(barcodeSearchInput)"
        >
          <template #append>
            <el-button :loading="barcodeSearchDecoding" @click="triggerBarcodeSearchCapture">
              <el-icon><Camera /></el-icon>
            </el-button>
          </template>
        </el-input>
      </div>
      <template #footer>
        <el-button @click="barcodeSearchVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="applyBarcodeSearch(barcodeSearchInput)">{{ t('common.search') }}</el-button>
      </template>
    </el-dialog>
    <input
      ref="barcodeSearchCaptureRef"
      type="file"
      accept="image/*"
      :capture="canPickImageWithCamera ? 'environment' : undefined"
      style="display:none"
      @change="handleBarcodeSearchCapture"
    />

    <!-- 双 input 轮换：iOS 上同一 file 连续拍照/选图时 change 可能不触发，换节点可稳定再次唤起 -->
    <input
      ref="contCameraRefA"
      type="file"
      accept="image/*"
      :capture="canPickImageWithCamera ? 'environment' : undefined"
      style="display:none"
      @change="handleContCapture"
    />
    <input
      ref="contCameraRefB"
      type="file"
      accept="image/*"
      :capture="canPickImageWithCamera ? 'environment' : undefined"
      style="display:none"
      @change="handleContCapture"
    />
    <RegionRecognizeDialog
      v-model="barcodeRegionVisible"
      :mode="regionMode"
      :images="form.images.filter(Boolean)"
      :current-id="form.id"
      :owner-user-id="form.owner_user_id"
      :current-barcode="form.product_barcode || ''"
      :current-name="form.name || ''"
      @apply="applyRegionBarcode"
      @apply-name="applyRegionName"
    />
    <BarcodeDuplicatePrompt
      v-model="dupPrompt.visible"
      :family="dupPrompt.family"
      :default-target-id="dupPrompt.defaultTargetId"
      @multi="(code) => onDupPromptChoose('multi', code)"
      @jump="(id) => onDupPromptChoose('jump', id)"
      @grade="(id) => onDupPromptChoose('grade', id)"
      @cancel="onDupPromptChoose('cancel')"
    />
    <!-- ===== OCR 框选弹窗 ===== -->
    <el-dialog
      v-model="ocrVisible"
      :title="t('inventory.ocrDialogTitle')"
      :width="isMobile ? '96vw' : '700px'"
      class="ocr-dialog"
      destroy-on-close
      @opened="initOcrCanvas"
    >
      <div v-if="ocrTabImages.length > 1" class="ocr-img-tabs">
        <el-button
          v-for="(src, oidx) in ocrTabImages"
          :key="`ocr-tab-${oidx}`"
          :type="ocrImageIndex === oidx ? 'primary' : 'default'"
          size="small"
          @click="switchOcrImage(oidx)"
          :disabled="!src"
        >
          {{ t('inventory.imageShortN', { n: oidx + 1 }) }}
        </el-button>
      </div>
      <p class="ocr-hint">{{ t('inventory.ocrHint') }}</p>
      <div class="ocr-canvas-wrap" ref="ocrWrapRef">
        <canvas
          ref="ocrCanvasRef"
          class="ocr-canvas"
          @mousedown.prevent="ocrDragStart"
          @mousemove.prevent="ocrDragMove"
          @mouseup.prevent="ocrDragEnd"
          @mouseleave.prevent="ocrDragEnd"
          @touchstart.prevent="ocrDragStart"
          @touchmove.prevent="ocrDragMove"
          @touchend.prevent="ocrDragEnd"
        />
      </div>
      <div v-if="ocrLoading" class="ocr-loading">
        <span class="scanning-hint">{{ t('inventory.recognizingWait') }}</span>
      </div>
      <template #footer>
        <el-button @click="ocrVisible = false">{{ t('common.cancel') }}</el-button>
      </template>
    </el-dialog>

    <!-- ===== 图片搜索弹窗 ===== -->
    <el-dialog
      v-model="imageSearchVisible"
      :title="t('inventory.imageSearch')"
      :width="isMobile ? '92vw' : '420px'"
    >
      <div
        class="image-search-dropzone"
        v-loading="imageSearchLoading"
        :element-loading-text="t('inventory.imageSearchSearching')"
        @click="fileInputImageSearch?.click()"
        @dragover.prevent
        @drop.prevent="onImageSearchDrop"
      >
        <div class="image-search-dropzone-main">{{ t('inventory.imageSearchDropHint') }}</div>
        <div class="image-search-dropzone-sub">{{ t('inventory.imageSearchPasteHint') }}</div>
      </div>
      <input
        ref="fileInputImageSearch"
        type="file"
        accept="image/*"
        style="display:none"
        @change="onImageSearchFileChange"
      />
      <div
        v-if="imageSearchIndexStatus?.state === 'indexing'"
        class="image-search-index-tip"
      >{{ t('inventory.imageSearchIndexing', { done: imageSearchIndexStatus.done, total: imageSearchIndexStatus.total }) }}</div>
      <div
        v-else-if="imageSearchIndexStatus?.state === 'error'"
        class="image-search-index-tip image-search-index-tip--error"
      >{{ imageSearchIndexStatus.message }}</div>
    </el-dialog>

  </div>
</template>

<script src="./script.js"></script>
<style scoped src="./style.css"></style>
<!-- 全局样式：覆盖 App.vue 默认值、teleport 到 body 的 popper / overlay 等 -->
<style src="./style.global.css"></style>
