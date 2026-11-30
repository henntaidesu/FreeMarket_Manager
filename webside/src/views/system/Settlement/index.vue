<template>
  <div class="settlement-page">
    <el-card shadow="never" class="search-card">
      <div class="search-row">
        <div class="search-left-group">
          <div class="search-field">
            <span class="search-label">{{ t('system.settlementRecordPeriod') }}</span>
            <el-date-picker
              v-model="dateRange"
              type="daterange"
              :range-separator="t('common.to')"
              :start-placeholder="t('common.startDate')"
              :end-placeholder="t('common.endDate')"
              :disabled-date="disabledDate"
              value-format="x"
            />
          </div>
          <div class="search-field">
            <span class="search-label">{{ t('system.settlementFeeRate') }}</span>
            <el-input-number
              v-model="feeRate"
              :min="0"
              :max="100"
              :precision="0"
              :step="1"
              :controls="false"
            />
            <span class="search-suffix">%</span>
          </div>
          <!-- 汇率是换算参数，不是统计结果，所以放在筛选栏里 -->
          <div class="search-field">
            <span class="search-label">{{ t('system.settlementRateCny') }}</span>
            <el-input-number
              v-model="rateInput"
              :min="0"
              :precision="4"
              :step="0.1"
              :controls="false"
            />
            <span class="search-suffix">{{ t('system.settlementCnyUnit') }}</span>
            <el-button
              size="small"
              type="primary"
              link
              :loading="rateLoading"
              :title="t('system.settlementRateRefresh')"
              @click="loadExchangeRate(true)"
            >{{ t('system.settlementRateRefresh') }}</el-button>
          </div>
        </div>
        <div class="search-actions">
          <el-button v-if="$can('system/settlement:save')" type="success" :loading="saving" :disabled="!loaded || !tableRows.length" @click="saveSettlement">{{ t('system.settlementSave') }}</el-button>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="stats-card">
      <div class="stat-grid">
        <!-- 各项均为参与分账的归属人合计，与下方卡片对得上 -->
        <div class="stat-card" style="border-top-color: #409eff">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(totals.sum_amount) }}</div>
            <div class="stat-label">{{ t('system.settlementAmount') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #909399">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(totals.sum_service_fee) }}</div>
            <div class="stat-label">{{ t('system.settlementServiceFee') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #909399">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(totals.sum_shipping_fee) }}</div>
            <div class="stat-label">{{ t('system.settlementShippingFee') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #909399">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(totals.packaging) }}</div>
            <div class="stat-label">{{ t('system.settlementPackaging') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #909399">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(consumableTotalJpy) }}</div>
            <div class="stat-label">{{ t('system.settlementConsumableTable') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #909399">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(pendingTotalJpy) }}</div>
            <div class="stat-label">{{ t('system.settlementPendingTable') }}</div>
          </div>
        </div>
        <!-- 净利润 = 销售额 − 手续费 − 运费 − 包材 − 结算固定费 − 待结算物品（即各人应结之和） -->
        <div class="stat-card" style="border-top-color: #409eff">
          <div class="stat-info">
            <div class="stat-value" :class="{ 'is-warning': totals.final_amount < 0 }">JP¥{{ formatYen(totals.final_amount) }}</div>
            <div class="stat-label">{{ t('system.settlementNetProfit') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #e6a23c">
          <div class="stat-info">
            <div class="stat-value">JP¥{{ formatYen(totals.settlement_fee) }}</div>
            <div class="stat-label">{{ t('system.settlementSettleFee', { rate: feeRate }) }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #67c23a">
          <div class="stat-info">
            <div class="stat-value is-primary">JP¥{{ formatYen(totals.payout_amount) }}</div>
            <div class="stat-label">{{ t('system.settlementPayoutTotal') }}</div>
          </div>
        </div>
        <div class="stat-card" style="border-top-color: #67c23a">
          <div class="stat-info">
            <div class="stat-value is-primary">{{ hasRate ? `CN¥${formatCny(totals.payout_amount_cny)}` : '-' }}</div>
            <div class="stat-label">{{ t('system.settlementPayoutTotal') }}({{ t('system.settlementCnyUnit') }})</div>
          </div>
        </div>
      </div>
    </el-card>

    <div class="cost-grid">
      <el-card shadow="never" class="cost-card">
        <div class="panel-head">
          <span class="panel-title">{{ t('system.settlementConsumableTable') }}</span>
        </div>
        <div v-if="$can('system/settlement:fixed_fee')" class="pending-form">
          <el-input
            v-model="fixedForm.name"
            size="small"
            class="pending-name"
            @keyup.enter="addFixedFee"
          />
          <el-input-number
            v-model="fixedForm.quantity"
            :min="0"
            :precision="0"
            :controls="false"
            size="small"
            class="pending-num"
          />
          <el-input-number
            v-model="fixedForm.unit_price"
            :min="0"
            :precision="fixedForm.currency === 'CNY' ? 2 : 0"
            :controls="false"
            size="small"
            class="pending-num"
          />
          <el-select
            v-model="fixedForm.currency"
            size="small"
            class="pending-currency"
            @change="onCurrencyChange(fixedForm)"
          >
            <el-option :label="t('system.settlementRateJpyUnit')" value="JPY" />
            <el-option :label="t('system.settlementCnyUnit')" value="CNY" />
          </el-select>
          <el-button type="primary" size="small" :loading="fixedAdding" @click="addFixedFee">
            {{ t('system.settlementRowAdd') }}
          </el-button>
        </div>
        <el-table :data="fixedFees" size="small" class="cost-table">
          <el-table-column :label="t('system.settlementConsumableName')" min-width="130">
            <template #default="{ row }">{{ row.name }}</template>
          </el-table-column>
          <el-table-column :label="t('common.quantity')" width="92" align="right">
            <template #default="{ row }"><span class="num">{{ row.quantity }}</span></template>
          </el-table-column>
          <el-table-column :label="t('system.settlementUnitPrice')" width="108" align="right">
            <template #default="{ row }"><span class="num">{{ row.unit_price }}</span></template>
          </el-table-column>
          <el-table-column :label="t('system.settlementCurrency')" width="104">
            <template #default="{ row }">{{ currencyLabel(row.currency) }}</template>
          </el-table-column>
          <el-table-column :label="t('system.settlementSubtotal')" min-width="170" align="right">
            <template #default="{ row }"><span class="num">{{ rowSubtotalText(row) }}</span></template>
          </el-table-column>
          <el-table-column :label="t('common.actions')" width="60" align="center">
            <template #default="{ row }">
              <el-button v-if="$can('system/settlement:fixed_fee')" size="small" type="danger" link @click="removeFixedFee(row)">{{ t('common.delete') }}</el-button>
            </template>
          </el-table-column>
          <template #empty>{{ t('system.settlementFixedFeeEmpty') }}</template>
        </el-table>
        <div class="panel-foot" v-if="fixedFees.length">
          <span>{{ t('system.settlementConsumableTotalLabel') }}</span>
          <strong>JP¥{{ formatYen(consumableTotalJpy) }}</strong>
        </div>
      </el-card>

      <el-card shadow="never" class="cost-card">
        <div class="panel-head">
          <span class="panel-title">{{ t('system.settlementPendingTable') }}</span>
        </div>
        <div class="pending-form">
          <el-input
            v-model="pendingForm.name"
            size="small"
            class="pending-name"
            @keyup.enter="addPendingItem"
          />
          <el-input-number
            v-model="pendingForm.quantity"
            :min="0"
            :precision="0"
            :controls="false"
            size="small"
            class="pending-num"
          />
          <el-input-number
            v-model="pendingForm.unit_price"
            :min="0"
            :precision="pendingForm.currency === 'CNY' ? 2 : 0"
            :controls="false"
            size="small"
            class="pending-num"
          />
          <el-select
            v-model="pendingForm.currency"
            size="small"
            class="pending-currency"
            @change="onCurrencyChange(pendingForm)"
          >
            <el-option :label="t('system.settlementRateJpyUnit')" value="JPY" />
            <el-option :label="t('system.settlementCnyUnit')" value="CNY" />
          </el-select>
          <el-button v-if="$can('system/settlement:pending')" type="primary" size="small" :loading="pendingAdding" @click="addPendingItem">
            {{ t('system.settlementPendingAdd') }}
          </el-button>
        </div>
        <el-table :data="pendingItems" size="small" class="cost-table">
          <el-table-column :label="t('system.settlementPendingName')" min-width="130">
            <template #default="{ row }">{{ row.name }}</template>
          </el-table-column>
          <el-table-column :label="t('common.quantity')" width="92" align="right">
            <template #default="{ row }"><span class="num">{{ row.quantity }}</span></template>
          </el-table-column>
          <el-table-column :label="t('system.settlementUnitPrice')" width="108" align="right">
            <template #default="{ row }"><span class="num">{{ row.unit_price }}</span></template>
          </el-table-column>
          <el-table-column :label="t('system.settlementCurrency')" width="104">
            <template #default="{ row }">{{ currencyLabel(row.currency) }}</template>
          </el-table-column>
          <el-table-column :label="t('system.settlementSubtotal')" min-width="170" align="right">
            <template #default="{ row }"><span class="num">{{ rowSubtotalText(row) }}</span></template>
          </el-table-column>
          <el-table-column :label="t('common.actions')" width="60" align="center">
            <template #default="{ row }">
              <el-button v-if="$can('system/settlement:pending')" size="small" type="danger" link @click="removePendingItem(row)">{{ t('common.delete') }}</el-button>
            </template>
          </el-table-column>
          <template #empty>{{ t('system.settlementPendingEmpty') }}</template>
        </el-table>
        <div class="panel-foot" v-if="pendingItems.length">
          <span>{{ t('system.settlementPendingTotalLabel') }}</span>
          <strong>JP¥{{ formatYen(pendingTotalJpy) }}</strong>
        </div>
      </el-card>
    </div>

    <div class="section-head">
      <span class="section-title">{{ t('system.settlementDetailOwners') }}</span>
    </div>
    <div v-loading="loading" class="settlement-cards">
      <el-card
        v-for="row in tableRows"
        :key="row.owner_user_id"
        shadow="hover"
        class="owner-card"
      >
        <div class="owner-card-head">
          <span class="owner-name">{{ row.owner_name }}</span>
          <span class="owner-orders">{{ row.order_count }} {{ t('system.settlementOrdersUnit') }}</span>
        </div>
        <div class="owner-card-body">
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementAmount') }}</span>
            <span class="stat-val">JP¥{{ formatYen(row.sum_amount) }}</span>
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementServiceFee') }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.sum_service_fee) }}</span>
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementShippingFee') }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.sum_shipping_fee) }}</span>
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementPackaging') }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.packaging) }}</span>
          </div>
          <div class="stat-line net-line">
            <span class="stat-label">{{ t('system.settlementNetIncome') }}</span>
            <span class="stat-val" :class="{ warn: Number(row.net_income) < 0 }">JP¥{{ formatYen(row.net_income) }}</span>
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementConsumableShare') }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.consumable_share) }}</span>
          </div>
          <div class="stat-line ratio-line">
            <span class="stat-label">{{ t('system.settlementShareRatio') }}</span>
            <el-input-number
              v-model="ratioMap[row.owner_user_id]"
              :min="0"
              :precision="2"
              :controls="false"
              size="small"
              class="ratio-input"
            />
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementPendingShare') }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.equipment_share) }}</span>
          </div>
          <div class="stat-line net-line">
            <span class="stat-label">{{ t('system.settlementFinalAmount') }}</span>
            <span class="stat-val" :class="{ warn: Number(row.final_amount) < 0 }">JP¥{{ formatYen(row.final_amount) }}</span>
          </div>
          <div class="stat-line">
            <span class="stat-label">{{ t('system.settlementSettleFee', { rate: feeRate }) }}</span>
            <span class="stat-val minus">-JP¥{{ formatYen(row.settlement_fee) }}</span>
          </div>
        </div>
        <div class="owner-card-foot">
          <span class="foot-label">{{ t('system.settlementPayout') }}</span>
          <div class="foot-amounts">
            <span class="foot-val" :class="{ warn: Number(row.payout_amount) < 0 }">JP¥{{ formatYen(row.payout_amount) }}</span>
            <span class="foot-val-cny" v-if="hasRate" :class="{ warn: Number(row.payout_amount_cny) < 0 }">
              ≈ CN¥{{ formatCny(row.payout_amount_cny) }}
            </span>
          </div>
        </div>
      </el-card>

      <el-empty
        v-if="!tableRows.length"
        class="cards-empty"
        :description="loaded ? t('system.settlementNoData') : t('system.settlementSelectDate')"
      />
    </div>

    <el-card shadow="never" class="records-card" v-if="records.length">
      <div class="panel-head">
        <span class="panel-title">{{ t('system.settlementRecords') }}</span>
      </div>
      <el-table :data="records" size="small" stripe>
        <el-table-column :label="t('system.settlementRecordPeriod')" min-width="200">
          <template #default="{ row }"><span class="num">{{ formatDate(row.start_date) }} ~ {{ formatDate(row.end_date) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('system.settlementNetIncome')" width="140" align="right">
          <template #default="{ row }"><span class="num">JP¥{{ formatYen(row.overall_net_income) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('system.settlementTotalFinal')" width="140" align="right">
          <template #default="{ row }"><span class="num strong">JP¥{{ formatYen(row.final_total) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('system.settlementResettleDelta')" width="130" align="right">
          <template #default="{ row }">
            <span v-if="row.resettle" class="num" :class="deltaClass(row.resettle.diff.final_total_delta)">
              {{ formatSignedYen(row.resettle.diff.final_total_delta) }}
            </span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('system.settlementRecordOperator')" width="120">
          <template #default="{ row }">{{ row.operator || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('system.settlementRecordTime')" width="180">
          <template #default="{ row }"><span class="num">{{ row.created_at || '-' }}</span></template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="90" align="center">
          <template #default="{ row }">
            <el-button size="small" type="primary" link @click="openDetail(row)">{{ t('system.settlementDetail') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="detailVisible"
      :title="t('system.settlementDetailTitle')"
      width="94%"
      top="4vh"
      destroy-on-close
      class="settlement-detail-dialog"
    >
      <template v-if="detailRecord">
        <div class="detail-meta">
          <span class="detail-meta-item">
            <span class="detail-meta-label">{{ t('system.settlementRecordPeriod') }}</span>
            <span class="num">{{ formatDate(detailRecord.start_date) }} ~ {{ formatDate(detailRecord.end_date) }}</span>
          </span>
          <span class="detail-meta-item">
            <span class="detail-meta-label">{{ t('system.settlementRate') }}</span>
            <span class="num">{{ detailRecord.exchange_rate ? `${t('system.settlementRateCny')} ${formatRate100(detailRecord.exchange_rate)} ${t('system.settlementCnyUnit')}` : '-' }}</span>
          </span>
          <span class="detail-meta-item">
            <span class="detail-meta-label">{{ t('system.settlementRecordOperator') }}</span>
            {{ detailRecord.operator || '-' }}
          </span>
          <span class="detail-meta-item">
            <span class="detail-meta-label">{{ t('system.settlementRecordTime') }}</span>
            <span class="num">{{ detailRecord.created_at || '-' }}</span>
          </span>
        </div>

        <div class="stat-strip detail-strip">
          <div class="stat-tile">
            <div class="stat-tile-label">{{ t('system.settlementOverallNet') }}</div>
            <div class="stat-tile-value">JP¥{{ formatYen(detailRecord.overall_net_income) }}</div>
          </div>
          <div class="stat-tile">
            <div class="stat-tile-label">{{ t('system.settlementPackaging') }}</div>
            <div class="stat-tile-value">JP¥{{ formatYen(detailRecord.overall_packaging) }}</div>
          </div>
          <div class="stat-tile">
            <div class="stat-tile-label">{{ t('system.settlementConsumableTotalLabel') }}</div>
            <div class="stat-tile-value">JP¥{{ formatYen(detailRecord.consumable_total) }}</div>
          </div>
          <div class="stat-tile">
            <div class="stat-tile-label">{{ t('system.settlementPendingTotalLabel') }}</div>
            <div class="stat-tile-value">JP¥{{ formatYen(detailRecord.equipment_total) }}</div>
          </div>
          <div class="stat-tile">
            <div class="stat-tile-label">{{ t('system.settlementTotalFinal') }}</div>
            <div class="stat-tile-value">JP¥{{ formatYen(detailRecord.final_total) }}</div>
            <div class="stat-tile-sub muted">{{ t('system.settlementSettleFee', { rate: detailFeePercent }) }} -JP¥{{ formatYen(detailPayout.fee) }}</div>
          </div>
          <div class="stat-tile is-primary">
            <div class="stat-tile-label">{{ t('system.settlementPayoutTotal') }}</div>
            <div class="stat-tile-value strong">JP¥{{ formatYen(detailPayout.payout) }}</div>
            <div class="stat-tile-sub" v-if="detailPayout.cny != null">≈ CN¥{{ formatCny(detailPayout.cny) }}</div>
          </div>
          <template v-if="detailRecord.resettle">
            <div class="stat-tile is-primary">
              <div class="stat-tile-label">{{ t('system.settlementResettleTotal') }}</div>
              <div class="stat-tile-value strong">JP¥{{ formatYen(detailRecord.resettle.final_total) }}</div>
            </div>
            <div class="stat-tile">
              <div class="stat-tile-label">{{ t('system.settlementResettleDelta') }}</div>
              <div class="stat-tile-value" :class="deltaClass(detailRecord.resettle.diff.final_total_delta)">
                {{ formatSignedYen(detailRecord.resettle.diff.final_total_delta) }}
              </div>
              <div class="stat-tile-sub" v-if="detailRecord.resettle.diff.final_total_delta_cny != null">
                ≈ {{ formatSignedCny(detailRecord.resettle.diff.final_total_delta_cny) }}
              </div>
            </div>
          </template>
        </div>

        <template v-if="detailRecord.resettle">
          <div class="detail-section-title">{{ t('system.settlementResettleCompare') }}</div>
          <div class="detail-meta resettle-meta">
            <span class="detail-meta-item">
              <span class="detail-meta-label">{{ t('system.settlementResettleAt') }}</span>
              <span class="num">{{ detailRecord.resettle.at || '-' }}</span>
            </span>
            <span class="detail-meta-item">
              <span class="detail-meta-label">{{ t('system.settlementRecordOperator') }}</span>
              {{ detailRecord.resettle.operator || '-' }}
            </span>
          </div>
          <div class="diff-summary" :class="deltaClass(detailRecord.resettle.diff.final_total_delta)">
            {{ resettleSummaryText }}
          </div>
          <el-table :data="detailRecord.resettle.diff.rows || []" size="small" stripe border class="detail-table">
            <el-table-column :label="t('system.settlementOwner')" prop="owner_name" min-width="90" />
            <el-table-column :label="t('system.settlementOrderCount')" align="center">
              <el-table-column :label="t('system.settlementResettleBefore')" prop="order_count_before" width="66" align="center" />
              <el-table-column :label="t('system.settlementResettleAfter')" prop="order_count_after" width="66" align="center" />
            </el-table-column>
            <el-table-column :label="t('system.settlementNetIncome')" align="center">
              <el-table-column :label="t('system.settlementResettleBefore')" min-width="94" align="right">
                <template #default="{ row }"><span class="num">JP¥{{ formatYen(row.net_income_before) }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementResettleAfter')" min-width="94" align="right">
                <template #default="{ row }"><span class="num net">JP¥{{ formatYen(row.net_income_after) }}</span></template>
              </el-table-column>
            </el-table-column>
            <el-table-column :label="t('system.settlementFinalAmount')" align="center">
              <el-table-column :label="t('system.settlementResettleBefore')" min-width="94" align="right">
                <template #default="{ row }"><span class="num">JP¥{{ formatYen(row.final_amount_before) }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementResettleAfter')" min-width="94" align="right">
                <template #default="{ row }"><span class="num final">JP¥{{ formatYen(row.final_amount_after) }}</span></template>
              </el-table-column>
            </el-table-column>
            <el-table-column :label="t('system.settlementResettleDelta')" align="center">
              <el-table-column :label="t('system.settlementRateJpyUnit')" min-width="100" align="right">
                <template #default="{ row }">
                  <span class="num delta-val" :class="deltaClass(row.delta)">{{ formatSignedYen(row.delta) }}</span>
                </template>
              </el-table-column>
              <el-table-column :label="t('system.settlementCnyUnit')" min-width="100" align="right">
                <template #default="{ row }">
                  <span class="num delta-val" :class="deltaClass(row.delta)" v-if="row.delta_cny != null">
                    {{ formatSignedCny(row.delta_cny) }}
                  </span>
                  <span v-else>-</span>
                </template>
              </el-table-column>
            </el-table-column>
          </el-table>

          <template v-if="resettleOrderRows.length">
            <div class="detail-section-title">{{ t('system.settlementDiffOrders') }}</div>
            <el-table :data="resettleOrderRows" size="small" stripe border class="detail-table">
              <el-table-column :label="t('system.settlementDiffOrderNo')" prop="order_no" min-width="150" />
              <el-table-column :label="t('system.settlementDiffKind')" width="96" align="center">
                <template #default="{ row }">
                  <el-tag size="small" effect="plain" :type="orderKindTagType(row.kind)">
                    {{ orderKindLabel(row.kind) }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column :label="t('system.settlementOwner')" prop="owner_name" min-width="90" />
              <el-table-column :label="t('system.settlementNetIncome')" align="center">
                <el-table-column :label="t('system.settlementResettleBefore')" min-width="94" align="right">
                  <template #default="{ row }">
                    <span class="num" v-if="row.kind !== 'added'">JP¥{{ formatYen(row.net_income_before) }}</span>
                    <span class="muted" v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('system.settlementResettleAfter')" min-width="94" align="right">
                  <template #default="{ row }">
                    <span class="num net" v-if="row.kind !== 'removed'">JP¥{{ formatYen(row.net_income_after) }}</span>
                    <span class="muted" v-else>-</span>
                  </template>
                </el-table-column>
              </el-table-column>
              <el-table-column :label="t('system.settlementResettleDelta')" min-width="104" align="right">
                <template #default="{ row }">
                  <span class="num delta-val" :class="deltaClass(row.delta)">{{ formatSignedYen(row.delta) }}</span>
                </template>
              </el-table-column>
            </el-table>
          </template>
        </template>

        <div class="detail-section-title">
          {{ t('system.settlementDetailOwners') }}
          <span v-if="detailRecord.resettle" class="title-note">（{{ t('system.settlementResettleBefore') }}）</span>
        </div>
        <el-table :data="detailRecord.rows || []" size="small" stripe border class="detail-table">
          <el-table-column :label="t('system.settlementOwner')" prop="owner_name" min-width="76" />
          <el-table-column :label="t('system.settlementOrderCount')" prop="order_count" width="48" align="center" />
          <el-table-column :label="t('system.settlementGroupIncome')" align="center">
            <el-table-column :label="t('system.settlementAmount')" min-width="92" align="right">
              <template #default="{ row }"><span class="num">JP¥{{ formatYen(row.sum_amount) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementServiceFee')" min-width="82" align="right">
              <template #default="{ row }"><span class="num minus">-JP¥{{ formatYen(row.sum_service_fee) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementShippingFee')" min-width="78" align="right">
              <template #default="{ row }"><span class="num minus">-JP¥{{ formatYen(row.sum_shipping_fee) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementPackaging')" min-width="78" align="right">
              <template #default="{ row }"><span class="num minus">-JP¥{{ formatYen(row.packaging) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementNetIncome')" min-width="90" align="right">
              <template #default="{ row }"><span class="num net">JP¥{{ formatYen(row.net_income) }}</span></template>
            </el-table-column>
          </el-table-column>
          <el-table-column :label="t('system.settlementGroupShare')" align="center">
            <el-table-column :label="t('system.settlementConsumableShare')" min-width="82" align="right">
              <template #default="{ row }"><span class="num minus">-JP¥{{ formatYen(row.consumable_share) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementShareRatio')" width="52" align="center">
              <template #default="{ row }"><span class="num">{{ row.equipment_ratio ?? '-' }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementPendingShare')" min-width="82" align="right">
              <template #default="{ row }"><span class="num minus">-JP¥{{ formatYen(row.equipment_share) }}</span></template>
            </el-table-column>
          </el-table-column>
          <el-table-column :label="t('system.settlementGroupPayout')" align="center">
            <el-table-column :label="t('system.settlementFinalAmount')" min-width="90" align="right">
              <template #default="{ row }"><span class="num">JP¥{{ formatYen(row.final_amount) }}</span></template>
            </el-table-column>
            <el-table-column :label="t('system.settlementSettleFee', { rate: detailFeePercent })" min-width="86" align="right">
              <template #default="{ row }">
                <span class="num minus">-JP¥{{ formatYen(detailPayoutOf(row).fee) }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('system.settlementPayout')" min-width="90" align="right">
              <template #default="{ row }">
                <span class="num final">JP¥{{ formatYen(detailPayoutOf(row).payout) }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('system.settlementCnyUnit')" min-width="90" align="right">
              <template #default="{ row }">
                <span class="num final-cny" v-if="detailPayoutOf(row).cny != null">
                  CN¥{{ formatCny(detailPayoutOf(row).cny) }}
                </span>
                <span v-else>-</span>
              </template>
            </el-table-column>
          </el-table-column>
        </el-table>

        <div class="detail-two-col">
          <div class="detail-col">
            <div class="detail-section-title">{{ t('system.settlementConsumableTable') }}</div>
            <el-table :data="detailRecord.consumables || []" size="small" border>
              <el-table-column :label="t('system.settlementConsumableName')" min-width="120">
                <template #default="{ row }">{{ displayName(row) }}</template>
              </el-table-column>
              <el-table-column :label="t('common.quantity')" width="80" align="right">
                <template #default="{ row }"><span class="num">{{ row.quantity }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementUnitPrice')" width="96" align="right">
                <template #default="{ row }"><span class="num">{{ row.unit_price }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementCurrency')" width="90">
                <template #default="{ row }">{{ currencyLabel(row.currency) }}</template>
              </el-table-column>
            </el-table>
          </div>
          <div class="detail-col">
            <div class="detail-section-title">{{ t('system.settlementPendingTable') }}</div>
            <el-table :data="detailRecord.equipments || []" size="small" border>
              <el-table-column :label="t('system.settlementPendingName')" min-width="120">
                <template #default="{ row }">{{ row.name || '-' }}</template>
              </el-table-column>
              <el-table-column :label="t('common.quantity')" width="80" align="right">
                <template #default="{ row }"><span class="num">{{ row.quantity }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementUnitPrice')" width="96" align="right">
                <template #default="{ row }"><span class="num">{{ row.unit_price }}</span></template>
              </el-table-column>
              <el-table-column :label="t('system.settlementCurrency')" width="90">
                <template #default="{ row }">{{ currencyLabel(row.currency) }}</template>
              </el-table-column>
              <template #empty>{{ t('system.settlementPendingEmpty') }}</template>
            </el-table>
          </div>
        </div>
      </template>
      <template #footer>
        <div class="detail-footer">
          <span class="detail-footer-tip">{{ t('system.settlementResettleHint') }}</span>
          <el-button v-if="$can('system/settlement:resettle')" type="primary" :loading="resettling" @click="resettleRecord">
            {{ t('system.settlementResettle') }}
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script src="./script.js"></script>
<style scoped src="./style.css"></style>
<style src="./style.global.css"></style>
