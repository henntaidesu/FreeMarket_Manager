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
        <span class="dmap-rank-count">{{ formatInt(r.count) }}</span>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 购入热点地图：全国按都道府县着色，点击某县下钻到该县的市区町村（政令市到区），可滚轮缩放 / 拖动。
 *
 * 边界数据存在库表 geo_boundaries，经 /dashboard/geo-boundary/{key} 读取：
 * 'jp' = 47 都道府县（沖縄本岛移到日本海做插图），'muni-<县代码>' = 该县市区町村，
 * 用到时才加载。市区町村按行政代码（N03_007）对应后端 municipality_code。
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts/core'
import { MapChart } from 'echarts/charts'
import { TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { dashboardApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { INK, SERIES, formatInt, tooltipStyle } from './chartTheme.js'

echarts.use([MapChart, TooltipComponent, VisualMapComponent, CanvasRenderer])

const props = defineProps({
  geo: { type: Object, default: null },
})

const { t } = useI18n()
const isMobile = useIsMobile()
const mapHeight = computed(() => (isMobile.value ? '340px' : '460px'))

const host = ref(null)
const chart = shallowRef(null)
const mapLoading = ref(false)
/** 当前下钻的县：null = 全国；否则 { code, name } */
const pref = ref(null)
/** 已注册的地图：key → { names: 区域键→显示名, codes: 显示名→代码 } */
const registered = new Map()
let observer = null

const COUNTRY_MAP = 'jp'
const EMPTY_AREA = '#1a2438'

/** 注册一张地图并记下 名称 / 代码 对照。byCode：市区町村按行政代码匹配（同名町村会跨县重复）。 */
async function ensureMap(key, byCode) {
  if (registered.has(key)) return registered.get(key)
  const json = await dashboardApi.geoBoundary(key)
  const names = {}
  const codes = {}
  for (const f of json.features || []) {
    const p = f.properties || {}
    names[byCode ? p.code : p.name] = p.name
    codes[p.name] = p.code
    if (byCode) f.properties = { ...p, name: p.code }
  }
  echarts.registerMap(key, json)
  const reg = { names, codes }
  registered.set(key, reg)
  return reg
}

const prefRows = computed(() => props.geo?.prefectures || [])
const muniRows = computed(() => props.geo?.municipalities || [])

function buildOption(mapKey, items, labels) {
  const max = Math.max(1, ...items.map((d) => d.value))
  return {
    tooltip: {
      ...tooltipStyle,
      trigger: 'item',
      formatter: (p) => {
        const d = p.data
        const title = labels[p.name] || p.name
        if (!d || !d.value) return `${title}<br/>0`
        const offices = (d.offices || [])
          .map((o) => `<div style="display:flex;justify-content:space-between;gap:12px"><span>${o.office || '—'}</span><span>${formatInt(o.count)}</span></div>`)
          .join('')
        return `<div style="font-weight:600;margin-bottom:4px">${title} · ${formatInt(d.value)}</div>${offices}`
      },
    },
    visualMap: {
      type: 'continuous',
      min: 0,
      max,
      left: 8,
      bottom: 8,
      itemWidth: 10,
      itemHeight: isMobile.value ? 80 : 120,
      calculable: false,
      textStyle: { color: INK.secondary, fontSize: 11 },
      inRange: { color: ['#20406b', SERIES[0], '#a9d0ff'] },
    },
    series: [
      {
        type: 'map',
        map: mapKey,
        roam: true,
        scaleLimit: { min: 0.8, max: 40 },
        selectedMode: false,
        data: items,
        itemStyle: { areaColor: EMPTY_AREA, borderColor: '#33405c', borderWidth: 0.6 },
        emphasis: {
          label: { show: false },
          itemStyle: { areaColor: '#c98500', borderColor: '#e6edf7', borderWidth: 1 },
        },
      },
    ],
  }
}

async function render() {
  if (!chart.value) return
  mapLoading.value = true
  try {
    if (!pref.value) {
      const reg = await ensureMap(COUNTRY_MAP, false)
      const items = prefRows.value.map((p) => ({ name: p.prefecture, value: p.count, offices: p.offices }))
      chart.value.setOption(buildOption(COUNTRY_MAP, items, reg.names), true)
    } else {
      const key = `muni-${pref.value.code}`
      const reg = await ensureMap(key, true)
      const items = muniRows.value
        .filter((m) => m.prefecture === pref.value.name)
        .map((m) => ({ name: m.code, value: m.count, offices: m.offices }))
      chart.value.setOption(buildOption(key, items, reg.names), true)
    }
  } catch (e) {
    console.error('[DeliveryMap] 地图数据加载失败', e)
  } finally {
    mapLoading.value = false
  }
}

async function onClick(params) {
  if (pref.value || params.componentType !== 'series') return
  const reg = registered.get(COUNTRY_MAP)
  const code = reg?.codes?.[params.name]
  if (!code) return
  pref.value = { code, name: params.name }
  await render()
}

function backToCountry() {
  pref.value = null
  render()
}

function resetZoom() {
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
  observer = new ResizeObserver(() => chart.value && chart.value.resize())
  observer.observe(host.value)
  render()
})

watch(() => props.geo, render)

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
