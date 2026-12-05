<template>
  <div class="dmap" :class="{ 'is-mobile': isMobile }">
    <div class="dmap-main">
      <div class="dmap-bar">
        <span class="dmap-crumb" :class="{ link: !!pref }" @click="pref && backToCountry()">
          {{ t('dashboard.geo.country') }}
        </span>
        <template v-if="pref">
          <span class="dmap-sep">/</span>
          <span class="dmap-crumb">{{ pref.name }}</span>
        </template>
        <span class="dmap-spacer"></span>
        <el-button size="small" text @click="resetZoom">{{ t('dashboard.geo.resetZoom') }}</el-button>
      </div>
      <div ref="host" v-loading="mapLoading" class="dmap-host" :style="{ height: mapHeight }"></div>
      <div class="dmap-source">{{ t('dashboard.geo.source') }}</div>
    </div>

    <div class="dmap-side">
      <div class="dmap-rank-title">
        {{ pref ? t('dashboard.geo.topMunicipalities', { pref: pref.name }) : t('dashboard.geo.topOffices') }}
      </div>
      <div v-if="!sideRows.length" class="dmap-empty">{{ t('dashboard.noData') }}</div>
      <div v-for="(r, i) in sideRows" :key="r.key" class="dmap-rank-row">
        <span class="dmap-rank-no">{{ i + 1 }}</span>
        <span class="dmap-rank-name">{{ r.name }}</span>
        <span class="dmap-rank-pref">{{ r.sub }}</span>
        <span class="dmap-rank-count">{{ formatValue(r.count) }}</span>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 购入热点地图：都道府县 / 市区町村着色 + 派送局气泡（气泡大小 = 订单数），可滚轮缩放 / 拖动。
 *
 * - 全国视图：放大到 DETAIL_ZOOM 以上自动换成全国市区町村边界（muni-all），缩小回去换回县界；
 *   两张图用同一个 boundingCoords，切换时 center / zoom 原样带过去，位置不跳。
 * - 点击某县下钻到该县市区町村图（muni-<县代码>）。
 * 边界数据存在库表 geo_boundaries，经 /dashboard/geo-boundary/{key} 读取，用到时才加载。
 * 全国图里沖縄本岛被平移到日本海做插图（+3.5°, +10.2°），沖縄的局气泡在全国图里也同样平移。
 * 市区町村按行政代码（N03_007）对应后端 municipality_code。
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts/core'
import { MapChart, ScatterChart } from 'echarts/charts'
import { GeoComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { dashboardApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { INK, SERIES, formatInt, tooltipStyle } from './chartTheme.js'

echarts.use([MapChart, ScatterChart, GeoComponent, TooltipComponent, VisualMapComponent, CanvasRenderer])

const props = defineProps({
  geo: { type: Object, default: null },
  /** 区域数值的显示格式（地区分析页切换指标时传入；默认整数千分位） */
  formatValue: { type: Function, default: formatInt },
  /** 色标是否从 0 起（计数 / 金额是；平均送达天数这类看相对快慢的指标传 false，从最小值起） */
  zeroBased: { type: Boolean, default: true },
})

/** 下钻 / 返回 / 点选市区町村时通知外层当前焦点：{} = 全国；{ prefecture } ；{ prefecture, municipality_code, municipality } */
const emit = defineEmits(['focus'])

const { t } = useI18n()
const isMobile = useIsMobile()
const mapHeight = computed(() => (isMobile.value ? '340px' : '460px'))

const host = ref(null)
const chart = shallowRef(null)
const mapLoading = ref(false)
/** 当前下钻的县：null = 全国；否则 { code, name } */
const pref = ref(null)
/** 全国视图是否已放大到市区町村边界 */
const detail = ref(false)
/** 已注册的地图：key → { names: 区域键→显示名, codes: 显示名→县代码 } */
const registered = new Map()
let observer = null
let renderSeq = 0

const COUNTRY_MAP = 'jp'
const COUNTRY_DETAIL_MAP = 'muni-all'
const DETAIL_ZOOM = 2.5
/** 全国两张图共用的经纬度范围（含奄美与日本海里的沖縄插图），保证切换时投影一致 */
const COUNTRY_BOUNDS = [[128.5, 46.0], [146.2, 26.5]]
const OKINAWA_SHIFT = [3.5, 10.2]
const EMPTY_AREA = '#1a2438'
const BUBBLE = SERIES[3]

/** 注册一张地图并记下显示名。区域键：县级图 = 县名；市区町村图 = 行政代码（同名町村会跨县重复）。 */
async function ensureMap(key) {
  if (registered.has(key)) return registered.get(key)
  const json = await dashboardApi.geoBoundary(key)
  const byCode = key.startsWith('muni-') && key !== COUNTRY_DETAIL_MAP
  const names = {}
  const codes = {}
  for (const f of json.features || []) {
    const p = f.properties || {}
    if (byCode) f.properties = { ...p, name: p.code }
    names[f.properties.name] = p.label || p.name
    codes[p.name] = p.code
  }
  echarts.registerMap(key, json)
  const reg = { names, codes }
  registered.set(key, reg)
  return reg
}

const prefRows = computed(() => props.geo?.prefectures || [])
const muniRows = computed(() => props.geo?.municipalities || [])
const officePoints = computed(() => props.geo?.office_points || [])

const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

function regionTooltip(p, labels) {
  const d = p.data
  const title = esc(labels[p.name] || p.name)
  if (!d || d.value == null) return title
  const offices = (d.offices || [])
    .map((o) => `<div style="display:flex;justify-content:space-between;gap:12px"><span>${esc(o.office || '—')}</span><span>${formatInt(o.count)}</span></div>`)
    .join('')
  return `<div style="font-weight:600;margin-bottom:4px">${title} · ${esc(props.formatValue(d.value))}</div>${offices}`
}

function officeTooltip(p) {
  const o = p.data?.office || {}
  return (
    `<div style="font-weight:600;margin-bottom:4px">${esc(o.name || o.office_code)} · ${formatInt(o.count)}</div>` +
    `<div>${esc(o.prefecture)} ${esc(o.municipality)}</div>` +
    `<div style="color:${INK.muted}">${esc(o.address)}</div>`
  )
}

function bubbleData(shiftOkinawa) {
  const pts = officePoints.value
  const max = Math.max(1, ...pts.map((o) => o.count))
  return pts.map((o) => {
    let lng = o.lng
    let lat = o.lat
    if (shiftOkinawa && o.prefecture === '沖縄県') {
      lng += OKINAWA_SHIFT[0]
      lat += OKINAWA_SHIFT[1]
    }
    // 面积按订单数线性 → 直径按平方根
    const size = 5 + 19 * Math.sqrt(o.count / max)
    return { name: o.office_code, value: [lng, lat, o.count], symbolSize: size, office: o }
  })
}

function buildOption({ mapKey, items, labels, country, view }) {
  const vals = items.map((d) => d.value).filter((v) => v != null)
  const max = Math.max(...vals, 0) || 1
  const min = Math.min(...vals, max)
  return {
    tooltip: {
      ...tooltipStyle,
      trigger: 'item',
      formatter: (p) => (p.seriesType === 'scatter' ? officeTooltip(p) : regionTooltip(p, labels)),
    },
    visualMap: {
      type: 'continuous',
      seriesIndex: 0,
      min: props.zeroBased ? 0 : min,
      max,
      formatter: (v) => props.formatValue(v),
      left: 8,
      bottom: 8,
      itemWidth: 10,
      itemHeight: isMobile.value ? 80 : 120,
      calculable: false,
      textStyle: { color: INK.secondary, fontSize: 11 },
      inRange: { color: ['#20406b', SERIES[0], '#a9d0ff'] },
    },
    geo: {
      map: mapKey,
      roam: true,
      scaleLimit: { min: 0.8, max: 80 },
      selectedMode: false,
      ...(country ? { boundingCoords: COUNTRY_BOUNDS } : {}),
      ...(view?.center ? { center: view.center } : {}),
      ...(view?.zoom ? { zoom: view.zoom } : {}),
      itemStyle: { areaColor: EMPTY_AREA, borderColor: '#33405c', borderWidth: country && mapKey === COUNTRY_DETAIL_MAP ? 0.3 : 0.6 },
      emphasis: {
        label: { show: false },
        itemStyle: { areaColor: '#2f5f99', borderColor: '#e6edf7', borderWidth: 1 },
      },
      tooltip: { show: false },
    },
    series: [
      { type: 'map', geoIndex: 0, data: items },
      {
        type: 'scatter',
        coordinateSystem: 'geo',
        data: bubbleData(country),
        itemStyle: { color: BUBBLE, opacity: 0.85, borderColor: '#0f1830', borderWidth: 1 },
        emphasis: { scale: 1.3, itemStyle: { borderColor: '#e6edf7' } },
        zlevel: 1,
      },
    ],
  }
}

/** 当前 geo 的 center / zoom（用户拖动 / 缩放过才有） */
function currentView() {
  const g = chart.value?.getOption()?.geo?.[0]
  return g ? { center: g.center, zoom: g.zoom } : null
}

async function render(view = null) {
  if (!chart.value) return
  const seq = ++renderSeq
  mapLoading.value = true
  try {
    let opts
    if (!pref.value) {
      const mapKey = detail.value ? COUNTRY_DETAIL_MAP : COUNTRY_MAP
      const reg = await ensureMap(mapKey)
      const items = detail.value
        ? muniRows.value.map((m) => ({ name: m.code, value: m.count, offices: m.offices }))
        : prefRows.value.map((p) => ({ name: p.prefecture, value: p.count, offices: p.offices }))
      opts = { mapKey, items, labels: reg.names, country: true, view }
    } else {
      const mapKey = `muni-${pref.value.code}`
      const reg = await ensureMap(mapKey)
      const items = muniRows.value
        .filter((m) => m.prefecture === pref.value.name)
        .map((m) => ({ name: m.code, value: m.count, offices: m.offices }))
      opts = { mapKey, items, labels: reg.names, country: false, view }
    }
    if (seq !== renderSeq || !chart.value) return // 加载期间又切换过，丢弃过时的这次
    chart.value.setOption(buildOption(opts), true)
  } catch (e) {
    console.error('[DeliveryMap] 地图数据加载失败', e)
  } finally {
    if (seq === renderSeq) mapLoading.value = false
  }
}

/** 全国视图按缩放级别在县界 / 市区町村边界之间切换 */
function onRoam() {
  if (pref.value) return
  const view = currentView()
  const zoomedIn = (view?.zoom || 1) >= DETAIL_ZOOM
  if (zoomedIn !== detail.value) {
    detail.value = zoomedIn
    render(view)
  }
}

async function onClick(params) {
  if (params.seriesType === 'scatter') return
  if (pref.value) {
    const name = registered.get(`muni-${pref.value.code}`)?.names?.[params.name]
    if (name) emit('focus', { prefecture: pref.value.name, municipality_code: params.name, municipality: name })
    return
  }
  // 县界图点的是县；市区町村图点的是行政代码，前两位就是县代码
  let code = registered.get(COUNTRY_MAP)?.codes?.[params.name]
  if (!code && detail.value && /^\d{5}$/.test(params.name || '')) code = params.name.slice(0, 2)
  if (!code) return
  const name = Object.entries(registered.get(COUNTRY_MAP)?.codes || {}).find(([, c]) => c === code)?.[0]
  pref.value = { code, name: name || code }
  emit('focus', { prefecture: pref.value.name })
  await render()
}

function backToCountry() {
  emit('focus', {})
  pref.value = null
  detail.value = false
  render()
}

function resetZoom() {
  if (!pref.value) detail.value = false
  render()
}

const sideRows = computed(() => {
  if (pref.value) {
    return muniRows.value
      .filter((m) => m.prefecture === pref.value.name)
      .slice(0, 12)
      .map((m) => ({ key: m.code, name: m.name, sub: m.offices?.[0]?.office || '', count: m.count }))
  }
  return (props.geo?.top_offices || []).map((o) => ({
    key: `${o.office}@${o.prefecture}`,
    name: o.office || '—',
    sub: o.prefecture,
    count: o.count,
  }))
})

onMounted(() => {
  chart.value = echarts.init(host.value, null, { renderer: 'canvas' })
  chart.value.on('click', onClick)
  chart.value.on('georoam', onRoam)
  observer = new ResizeObserver(() => chart.value && chart.value.resize())
  observer.observe(host.value)
  render()
})

watch(() => props.geo, () => render(currentView()))

onBeforeUnmount(() => {
  if (observer) observer.disconnect()
  if (chart.value) chart.value.dispose()
  chart.value = null
})
</script>

<style scoped>
.dmap {
  display: grid;
  grid-template-columns: minmax(0, 7fr) minmax(0, 3fr);
  gap: 20px;
  align-items: start;
}
.dmap.is-mobile {
  grid-template-columns: minmax(0, 1fr);
}
.dmap-main {
  min-width: 0;
}
.dmap-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #e6edf7;
  min-height: 28px;
}
.dmap-crumb.link {
  color: #3987e5;
  cursor: pointer;
}
.dmap-sep {
  color: #7f8da6;
}
.dmap-spacer {
  flex: 1;
}
.dmap-host {
  width: 100%;
}
.dmap-source {
  font-size: 11px;
  color: #7f8da6;
  text-align: right;
}
.dmap-side {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.dmap-rank-title {
  font-size: 13px;
  color: #9ba8bf;
  margin-bottom: 2px;
}
.dmap-empty {
  font-size: 12px;
  color: #7f8da6;
}
.dmap-rank-row {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) auto auto;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  color: #e6edf7;
}
.dmap-rank-no {
  color: #7f8da6;
  font-variant-numeric: tabular-nums;
}
.dmap-rank-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dmap-rank-pref {
  color: #9ba8bf;
  font-size: 12px;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dmap-rank-count {
  font-variant-numeric: tabular-nums;
  text-align: right;
  min-width: 28px;
}
</style>
