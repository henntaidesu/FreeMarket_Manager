<template>
  <div class="dashboard region-analysis">
    <!-- 筛选：整页共用 -->
    <div class="dash-toolbar">
      <div class="dash-actions">
        <el-radio-group :model-value="days" size="small" @change="selectRange">
          <el-radio-button v-for="d in RANGE_PRESETS" :key="d" :label="d">
            {{ d === 0 ? tr('allTime') : tr('lastNDays', { n: d }) }}
          </el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-model="customRange"
          type="daterange"
          size="small"
          value-format="YYYY-MM-DD"
          class="ra-date"
          @change="onCustomRange"
        />
        <el-select v-model="filters.platform" size="small" class="ra-select" @change="onPlatformChange">
          <el-option :label="tr('allPlatforms')" value="" />
          <el-option :label="tr('mercari')" value="mercari" />
          <el-option :label="tr('yahoo')" value="yahoo" />
        </el-select>
        <el-select v-model="filters.seller_id" size="small" filterable class="ra-select" @change="load">
          <el-option :label="tr('allAccounts')" value="" />
          <el-option v-for="a in accountOptions" :key="a.value" :label="a.label" :value="a.value" />
        </el-select>
        <el-select v-model="filters.owner_user_id" size="small" filterable class="ra-select" @change="load">
          <el-option :label="tr('allOwners')" value="" />
          <el-option v-for="u in owners" :key="u.id" :label="u.display_name || u.username" :value="u.id" />
        </el-select>
        <el-button size="small" :loading="loading" @click="load">
          <el-icon><Refresh /></el-icon>
        </el-button>
      </div>
      <div class="ra-focus">
        <template v-for="(name, i) in focusLabel" :key="i">
          <span v-if="i" class="ra-focus-sep">/</span>
          <span class="ra-focus-name" :class="{ current: i === focusLabel.length - 1 }">{{ name }}</span>
        </template>
        <el-button v-if="focus.municipality_code" size="small" text @click="clearMunicipality">
          <el-icon><Close /></el-icon>
        </el-button>
      </div>
    </div>

    <div class="dash-body" :class="{ 'is-refreshing': loading && loaded }" v-loading="loading && !loaded">
      <!-- 焦点地区指标 -->
      <div class="kpi-row">
        <div v-for="c in kpiCards" :key="c.key" class="kpi-tile ra-kpi" :class="{ 'is-primary': c.primary }">
          <div class="kpi-label">{{ c.label }}</div>
          <div class="kpi-value">{{ c.value }}</div>
          <div v-if="c.delta" class="kpi-meta">
            <span class="kpi-delta" :class="c.delta.good === null ? 'flat' : c.delta.good ? 'good' : 'bad'">
              <template v-if="c.delta.dir === 'up'">▲</template>
              <template v-else-if="c.delta.dir === 'down'">▼</template>
              {{ c.delta.text }}
            </span>
            <span class="kpi-vs">{{ tr('vsPrev') }}</span>
          </div>
          <div v-if="c.foot" class="kpi-foot">{{ c.foot }}</div>
        </div>
      </div>

      <!-- 地图 -->
      <el-card class="dash-card" shadow="never">
        <template #header>
          <div class="card-header">
            <span class="card-title">
              <el-icon :color="SERIES[0]"><Location /></el-icon>
              {{ tr('map.title') }}
              <span class="card-note">{{ coverageText }}</span>
            </span>
            <el-radio-group v-model="metric" size="small">
              <el-radio-button v-for="m in METRICS" :key="m" :label="m">{{ tr(METRIC_LABEL[m]) }}</el-radio-button>
            </el-radio-group>
          </div>
        </template>
        <DeliveryMap
          :geo="mapGeo"
          :format-value="metricFormat"
          :zero-based="metric !== 'avg_days'"
          @focus="onFocus"
        />
      </el-card>

      <div class="dash-grid grid-6-6">
        <!-- 配送时效 -->
        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[2]"><Van /></el-icon>
                {{ tr('delivery.title') }}
              </span>
            </div>
          </template>
          <el-table :data="delivery.methods" size="small" class="num-table">
            <el-table-column prop="method" :label="tr('delivery.method')" min-width="130" show-overflow-tooltip />
            <el-table-column :label="tr('delivery.orders')" width="80" align="right">
              <template #default="{ row }">{{ formatInt(row.orders) }}</template>
            </el-table-column>
            <el-table-column :label="tr('delivery.avg')" width="90" align="right">
              <template #default="{ row }">{{ dayText(row.avg_days) }}</template>
            </el-table-column>
            <el-table-column :label="tr('delivery.p50')" width="90" align="right">
              <template #default="{ row }">{{ dayText(row.p50) }}</template>
            </el-table-column>
            <el-table-column :label="tr('delivery.p90')" width="90" align="right">
              <template #default="{ row }">{{ dayText(row.p90) }}</template>
            </el-table-column>
          </el-table>
          <div class="ra-sub-title">{{ tr('delivery.histogram') }}</div>
          <EChart :option="histogramOption" :height="chartHeight" />
          <el-tabs v-model="deliveryTab" class="ra-tabs">
            <el-tab-pane :label="tr('delivery.slowest')" name="slowest" />
            <el-tab-pane :label="tr('delivery.fastest')" name="fastest" />
          </el-tabs>
          <div v-if="!delivery[deliveryTab].length" class="ra-empty">{{ tr('noData') }}</div>
          <div v-for="(r, i) in delivery[deliveryTab]" :key="r.key" class="ra-rank-row">
            <span class="ra-rank-no">{{ i + 1 }}</span>
            <span class="ra-rank-name">{{ r.name }}</span>
            <span class="ra-rank-sub">{{ formatInt(r.orders) }}</span>
            <span class="ra-rank-val">{{ dayText(r.avg_days) }}</span>
          </div>
        </el-card>

        <!-- 商品偏好 -->
        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[3]"><Goods /></el-icon>
                {{ tr('products.title') }}
              </span>
            </div>
          </template>
          <div class="ra-sub-title">{{ tr('products.types') }}</div>
          <div v-if="!products.types.length" class="ra-empty">{{ tr('noData') }}</div>
          <EChart
            v-else
            :option="typesOption"
            :height="`${Math.max(120, products.types.length * 28)}px`"
          />
          <div class="ra-sub-title">{{ tr('products.items') }}</div>
          <el-table :data="products.items" size="small" class="num-table" max-height="420">
            <el-table-column :label="tr('products.name')" min-width="200">
              <template #default="{ row }">
                <div class="ra-item">
                  <el-image v-if="row.image" :src="thumb(row.image)" fit="cover" class="ra-item-img" lazy />
                  <span class="ra-item-name">{{ row.name || `#${row.inventory_id}` }}</span>
                  <el-tag v-if="row.archived" size="small" type="info">{{ tr('products.archived') }}</el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column :label="tr('products.qty')" width="70" align="right">
              <template #default="{ row }">{{ formatInt(row.qty) }}</template>
            </el-table-column>
            <el-table-column :label="tr('products.share')" width="72" align="right">
              <template #default="{ row }">{{ pct(row.share) }}</template>
            </el-table-column>
            <el-table-column v-if="focus.prefecture" :label="tr('products.lift')" width="80" align="right">
              <template #default="{ row }">
                <span :class="{ 'ra-lift-high': row.lift >= 1.5 }">{{ liftText(row.lift) }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </div>

      <!-- 趋势 -->
      <el-card class="dash-card" shadow="never">
        <template #header>
          <div class="card-header">
            <span class="card-title">
              <el-icon :color="SERIES[1]"><TrendCharts /></el-icon>
              {{ tr('trend.title') }}
              <span v-if="trend.new_regions" class="card-note">{{ tr('trend.newRegions', { n: trend.new_regions }) }}</span>
            </span>
          </div>
        </template>
        <div class="dash-grid grid-6-6 ra-inner-grid">
          <div>
            <div class="ra-sub-title">{{ tr('trend.monthly') }}</div>
            <EChart :option="monthlyOption" :height="chartHeight" />
          </div>
          <div>
            <div class="ra-sub-title">{{ tr('trend.topRegions') }}</div>
            <EChart :option="regionSeriesOption" :height="chartHeight" />
          </div>
        </div>
        <el-tabs v-model="trendTab" class="ra-tabs">
          <el-tab-pane :label="tr('trend.growth')" name="growth" />
          <el-tab-pane :label="tr('trend.decline')" name="decline" />
        </el-tabs>
        <el-table :data="trend[trendTab]" size="small" class="num-table">
          <el-table-column prop="name" :label="tr('trend.region')" min-width="140" show-overflow-tooltip />
          <el-table-column :label="tr('trend.current')" width="90" align="right">
            <template #default="{ row }">{{ formatInt(row.current) }}</template>
          </el-table-column>
          <el-table-column :label="tr('trend.previous')" width="90" align="right">
            <template #default="{ row }">{{ formatInt(row.previous) }}</template>
          </el-table-column>
          <el-table-column :label="tr('trend.delta')" width="90" align="right">
            <template #default="{ row }">
              <span :class="row.delta > 0 ? 'ra-up' : 'ra-down'">{{ row.delta > 0 ? '+' : '' }}{{ formatInt(row.delta) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>
  </div>
</template>

<script src="./script.js"></script>
<style scoped src="../Dashboard/style.css"></style>
<style scoped src="./style.css"></style>
