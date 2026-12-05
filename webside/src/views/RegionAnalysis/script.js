import { computed, defineComponent, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { authApi, regionAnalysisApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { useMercariAccountStore } from '@/stores/mercariAccount.js'
import {
  localYmdToDayEndTs,
  localYmdToDayStartTs,
  rollingLocalDayRangeTs,
} from '@/utils/orderStatsTime.js'
import EChart from '../Dashboard/EChart.vue'
import DeliveryMap from '../Dashboard/DeliveryMap.vue'
import { SERIES, formatInt } from '../Dashboard/chartTheme.js'
import {
  buildHistogramOption,
  buildMonthlyOption,
  buildRegionSeriesOption,
  buildTypesOption,
} from './charts.js'

/** 区间预设；0 = 全部（起点由后端取全库最早的购入时间）。配送履历只能查到约 100 天，默认 90 天 */
const RANGE_PRESETS = [30, 90, 180, 365, 0]

/** 地图着色指标：key = 后端地区行上的字段 */
const METRICS = ['orders', 'amount', 'avg_price', 'net_income', 'avg_days']
const METRIC_LABEL = {
  orders: 'map.orders',
  amount: 'map.amount',
  avg_price: 'map.avgPrice',
  net_income: 'map.netIncome',
  avg_days: 'map.avgDays',
}

export default defineComponent({
  components: { EChart, DeliveryMap },
  setup() {
    const { t } = useI18n()
    const tr = (k, p) => t(`regionAnalysis.${k}`, p)
    const isMobile = useIsMobile()
    const accountStore = useMercariAccountStore()

    const days = ref(90)
    const customRange = ref(null)
    const filters = ref({ platform: '', seller_id: '', owner_user_id: '' })
    const focus = ref({})
    const metric = ref('orders')
    const deliveryTab = ref('slowest')
    const trendTab = ref('growth')

    const loading = ref(false)
    const loaded = ref(false)
    const data = ref(null)
    const owners = ref([])
    let seq = 0

    // ── 取数 ────────────────────────────────────────────────────────────────
    function rangeParams() {
      if (customRange.value?.length === 2) {
        return {
          start_ts: localYmdToDayStartTs(customRange.value[0]),
          end_ts: localYmdToDayEndTs(customRange.value[1]),
        }
      }
      if (days.value === 0) return { end_ts: rollingLocalDayRangeTs(1).end_ts, all_time: true }
      return rollingLocalDayRangeTs(days.value)
    }

    async function load() {
      const my = ++seq
      loading.value = true
      try {
        const f = filters.value
        const params = {
          ...rangeParams(),
          tz_offset_min: -new Date().getTimezoneOffset(),
          ...(f.platform ? { platform: f.platform } : {}),
          ...(f.seller_id ? { seller_id: f.seller_id } : {}),
          ...(f.owner_user_id ? { owner_user_id: f.owner_user_id } : {}),
          ...(focus.value.prefecture ? { prefecture: focus.value.prefecture } : {}),
          ...(focus.value.municipality_code ? { municipality_code: focus.value.municipality_code } : {}),
        }
        const res = await regionAnalysisApi.summary(params)
        if (my !== seq) return // 连点筛选时丢弃过时的响应
        data.value = res
        loaded.value = true
      } finally {
        if (my === seq) loading.value = false
      }
    }

    function selectRange(d) {
      customRange.value = null
      days.value = d
      load()
    }

    function onCustomRange(v) {
      if (v?.length === 2) days.value = null
      else if (days.value == null) days.value = 90
      load()
    }

    function onFocus(f) {
      focus.value = f || {}
      load()
    }

    function clearMunicipality() {
      focus.value = { prefecture: focus.value.prefecture }
      load()
    }

    // ── 选项 ────────────────────────────────────────────────────────────────
    const accountOptions = computed(() => {
      const m = new Map()
      for (const a of accountStore.accounts || []) {
        const plat = String(a?.platform || 'mercari')
        if (filters.value.platform && plat !== filters.value.platform) continue
        const sid = String(a?.seller_id ?? '').trim()
        if (sid) m.set(sid, { value: sid, label: a.account_name || sid })
      }
      return [...m.values()]
    })

    function onPlatformChange() {
      if (filters.value.seller_id && !accountOptions.value.some((o) => o.value === filters.value.seller_id)) {
        filters.value.seller_id = ''
      }
      load()
    }

    // ── 展示辅助 ────────────────────────────────────────────────────────────
    const money = (v) => `¥${formatInt(v)}`
    const dayText = (v) => (v == null ? '—' : tr('days', { n: Number(v).toFixed(2) }))
    const pct = (v) => `${(Number(v || 0) * 100).toFixed(1)}%`
    const liftText = (v) => (v == null ? '—' : `×${Number(v).toFixed(2)}`)
    const metricFormat = computed(() => {
      if (metric.value === 'avg_days') return (v) => (v == null ? '—' : Number(v).toFixed(2))
      if (metric.value === 'orders') return formatInt
      return money
    })

    function delta(cur, prev, upIsGood) {
      if (cur == null || prev == null) return { text: '—', dir: 'flat', good: null }
      const c = Number(cur)
      const p = Number(prev)
      if (!p) return { text: p === c ? '—' : tr('noPrev'), dir: 'flat', good: null }
      const v = ((c - p) / Math.abs(p)) * 100
      const dir = v > 0.05 ? 'up' : v < -0.05 ? 'down' : 'flat'
      return { text: `${v > 0 ? '+' : ''}${v.toFixed(1)}%`, dir, good: dir === 'flat' ? null : (dir === 'up') === upIsGood }
    }

    const focusLabel = computed(() => {
      const f = focus.value
      return [tr('country'), f.prefecture, f.municipality].filter(Boolean)
    })

    const coverageText = computed(() => {
      const c = data.value?.coverage
      return c ? tr('coverage', { resolved: formatInt(c.resolved), total: formatInt(c.with_tracking), pending: formatInt(c.pending) }) : ''
    })

    const kpiCards = computed(() => {
      const cur = data.value?.totals
      if (!cur) return []
      const prev = data.value?.previous_totals || null
      const d = (k, good = true) => (prev ? delta(cur[k], prev[k], good) : null)
      return [
        { key: 'orders', label: tr('kpi.orders'), value: formatInt(cur.orders), delta: d('orders'), primary: true },
        { key: 'amount', label: tr('kpi.amount'), value: money(cur.amount), delta: d('amount') },
        { key: 'avg_price', label: tr('kpi.avgPrice'), value: money(cur.avg_price), delta: d('avg_price') },
        { key: 'net_income', label: tr('kpi.netIncome'), value: money(cur.net_income), delta: d('net_income') },
        {
          key: 'avg_days',
          label: tr('kpi.avgDays'),
          value: dayText(cur.avg_days),
          delta: d('avg_days', false),
          foot: cur.median_days == null ? '' : tr('kpi.median', { v: dayText(cur.median_days) }),
        },
        {
          key: 'regions',
          label: tr('kpi.regions'),
          value: formatInt(focus.value.prefecture ? cur.municipality_count : cur.prefecture_count),
          delta: null,
          foot: tr('kpi.regionsFoot', {
            pref: cur.prefecture_count, muni: cur.municipality_count, office: cur.office_count,
          }),
        },
      ]
    })

    /** 喂给地图组件的数据：按所选指标把 count 换成该指标的值（组件按 count 着色 / 排行） */
    const mapGeo = computed(() => {
      const d = data.value
      if (!d) return null
      const k = metric.value
      const withVal = (x) => ({ ...x, count: x[k] ?? null })
      const byVal = (a, b) => (b.count ?? -Infinity) - (a.count ?? -Infinity)
      return {
        prefectures: d.regions.prefectures.map(withVal),
        municipalities: d.regions.municipalities.map(withVal).sort(byVal),
        office_points: d.office_points.map((o) => ({ ...o, count: o.orders })),
        top_offices: d.office_points
          .map((o) => ({ office: o.name, prefecture: o.prefecture, count: o[k] ?? null }))
          .filter((o) => o.count != null)
          .sort(byVal)
          .slice(0, 10),
      }
    })

    // ── 图表 ────────────────────────────────────────────────────────────────
    const delivery = computed(() => data.value?.delivery || { methods: [], histogram: [], slowest: [], fastest: [] })
    const products = computed(() => data.value?.products || { items: [], types: [] })
    const trend = computed(() => data.value?.trend || { months: [], series: [], growth: [], decline: [] })

    const histogramOption = computed(() =>
      buildHistogramOption(
        delivery.value.histogram,
        (b) => (b.edge == null ? tr('delivery.bucketOver', { n: 5 }) : tr('delivery.bucket', { n: b.edge })),
        tr('delivery.orders'),
      ),
    )
    const typesOption = computed(() =>
      buildTypesOption(
        products.value.types.map((x) => ({ ...x, label: x.name || tr('products.untyped') })),
        { qty: tr('products.qty'), share: tr('products.share'), lift: tr('products.lift') },
      ),
    )
    const monthlyOption = computed(() =>
      buildMonthlyOption(trend.value.months, {
        orders: tr('kpi.orders'), amount: tr('kpi.amount'), avgDays: tr('kpi.avgDays'),
      }),
    )
    const regionSeriesOption = computed(() => buildRegionSeriesOption(trend.value.months, trend.value.series))

    const chartHeight = computed(() => (isMobile.value ? '200px' : '240px'))

    function thumb(src) {
      const s = String(src || '').trim()
      if (!s.startsWith('/imges/')) return s
      return `/mercariV2/src/use_web/inventory/image-thumb?path=${encodeURIComponent(s)}&size=120`
    }

    onMounted(async () => {
      load()
      accountStore.ensureLoaded().catch(() => {})
      try {
        const users = await authApi.listUserOptions()
        owners.value = Array.isArray(users) ? users : []
      } catch {
        owners.value = []
      }
    })

    return {
      t, tr, isMobile, RANGE_PRESETS, METRICS, METRIC_LABEL, SERIES,
      days, customRange, filters, focus, metric, deliveryTab, trendTab,
      loading, loaded, data, owners, accountOptions,
      load, selectRange, onCustomRange, onFocus, clearMunicipality, onPlatformChange,
      money, dayText, pct, liftText, formatInt, metricFormat,
      focusLabel, coverageText, kpiCards, mapGeo,
      delivery, products, trend,
      histogramOption, typesOption, monthlyOption, regionSeriesOption, chartHeight, thumb,
    }
  },
})
