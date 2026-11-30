import { defineComponent, computed, onMounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/utils/notify'
import { useI18n } from 'vue-i18n'
import { settlementApi } from '@/api/index.js'

/** 按权重用最大余数法把 total（日元整数、非负）分摊到各行；无正权重则不分摊。 */
function distribute(total, weights) {
  const n = weights.length
  const alloc = new Array(n).fill(0)
  const t = Math.max(0, Math.round(Number(total) || 0))
  if (n === 0 || t <= 0) return alloc
  const sumW = weights.reduce((a, b) => a + b, 0)
  if (sumW <= 0) return alloc
  const floors = []
  const fracs = []
  for (const w of weights) {
    const raw = t * (w / sumW)
    const f = Math.floor(raw)
    floors.push(f)
    fracs.push(raw - f)
  }
  for (let i = 0; i < n; i++) alloc[i] = floors[i]
  let remain = t - floors.reduce((a, b) => a + b, 0)
  const idxs = [...Array(n).keys()].sort((a, b) => fracs[b] - fracs[a])
  for (let k = 0; k < remain && k < n; k++) alloc[idxs[k]] += 1
  return alloc
}

/** 明细行的原币金额（数量 × 单价）。 */
function rowRawAmount(row) {
  return (Number(row.quantity) || 0) * (Number(row.unit_price) || 0)
}

/** 明细行折算日元；CNY 行没有汇率就按 0 计（页面另有「需汇率」提示）。 */
function rowJpyAt(row, rate) {
  const amount = rowRawAmount(row)
  if (row.currency === 'CNY') return rate > 0 ? amount * rate : 0
  return amount
}

/** 一张明细表的日元合计（先逐行折算再整体取整，与页面口径一致）。 */
function tableTotalJpyAt(list, rate) {
  return Math.round((list || []).reduce((a, r) => a + rowJpyAt(r, rate), 0))
}

/** 结算手续费率（%）默认值：费率可调之前一律按应结的 10% 收，旧记录也按它推算。 */
const DEFAULT_FEE_PERCENT = 10

/** 结算记录当时用的手续费率（%）；费率可调之前保存的记录没有这个字段，即默认值。 */
function recordFeePercent(rec) {
  const v = rec?.detail?.settlement_fee_rate
  return v != null && Number.isFinite(Number(v)) ? Number(v) : DEFAULT_FEE_PERCENT
}

/**
 * 一行的结算手续费 / 实付金额 / 实付人民币。
 *
 * 新结算把这三个值随行落库（记的是结算当时的费率），旧记录里没有，就地按该记录的
 * 费率从应结金额推算——否则本功能上线前的结算记录详情会是一片空白。
 */
function payoutOf(row, rateValue, feePercent = DEFAULT_FEE_PERCENT) {
  const finalJpy = Number(row?.final_amount) || 0
  const fee = row?.settlement_fee != null
    ? Number(row.settlement_fee)
    : Math.round(finalJpy * (Number(feePercent) || 0) / 100)
  const payout = row?.payout_amount != null ? Number(row.payout_amount) : finalJpy - fee
  let cny = row?.payout_amount_cny
  if (cny == null) {
    const r = Math.max(0, Number(rateValue) || 0)
    cny = r > 0 ? payout / r : null
  }
  return { fee, payout, cny }
}

/**
 * 分账计算：结算固定费按净收益分摊、待结算物品按各人比例分摊，
 * 最终应结 = 净收益 − 固定费分摊 − 待结算物品分摊，实付 = 应结 − 结算手续费（应结 × 费率）。
 * 固定费落库沿用旧「耗材」的字段名（consumable_*），旧记录才不会丢。
 *
 * 首次结算与「重新结算」共用这一份实现——两边各写一遍，最大余数法的尾数必然对不齐。
 */
function buildSettlementRows({ rows, consumableTotal, pendingTotal, ratioOf, rate, feePercent }) {
  const feeRatio = Math.max(0, Number(feePercent) || 0) / 100
  const src = rows || []

  const netWeights = src.map((r) => Math.max(Number(r.net_income) || 0, 0))
  const consumableShares = distribute(consumableTotal, netWeights)

  let ratioWeights = src.map((r) => Math.max(0, Number(ratioOf(r)) || 0))
  // 未填任何比例时平均分摊，避免这笔钱无处可摊
  if (ratioWeights.reduce((a, b) => a + b, 0) <= 0) ratioWeights = src.map(() => 1)
  const pendingShares = distribute(pendingTotal, ratioWeights)

  return src.map((r, i) => {
    const finalJpy = (Number(r.net_income) || 0) - consumableShares[i] - pendingShares[i]
    const fee = Math.round(finalJpy * feeRatio)
    const payout = finalJpy - fee
    return {
      ...r,
      consumable_share: consumableShares[i],
      // 落库仍用 equipment_share/equipment_ratio：待结算物品由「设备/材料」合并而来，
      // 沿用旧字段名才不会丢掉已有结算记录里的设备快照
      equipment_share: pendingShares[i],
      final_amount: finalJpy,
      final_amount_cny: rate > 0 ? finalJpy / rate : null,
      settlement_fee: fee,
      payout_amount: payout,
      payout_amount_cny: rate > 0 ? payout / rate : null,
    }
  })
}

/** 落库用的行结构；结算与重新结算必须同构，差额才对得上。 */
function serializeRows(list, ratioOf) {
  return (list || []).map((r) => ({
    owner_user_id: r.owner_user_id,
    owner_name: r.owner_name,
    order_count: r.order_count,
    sum_amount: r.sum_amount,
    sum_service_fee: r.sum_service_fee,
    sum_shipping_fee: r.sum_shipping_fee,
    packaging: r.packaging,
    net_income: r.net_income,
    consumable_share: r.consumable_share,
    equipment_ratio: ratioOf(r) ?? null,
    equipment_share: r.equipment_share,
    final_amount: r.final_amount,
    final_amount_cny: r.final_amount_cny,
    settlement_fee: r.settlement_fee,
    payout_amount: r.payout_amount,
    payout_amount_cny: r.payout_amount_cny,
  }))
}

export default defineComponent({
  setup() {
    const { t } = useI18n()

    const loading = ref(false)
    const loaded = ref(false)
    const dateRange = ref([])

    // 结算固定费：登记一次长期生效，每次结算全部带入、按净收益分摊；保存结算只存快照，不消耗
    const fixedFees = ref([])
    const fixedForm = ref({ name: '', quantity: 1, unit_price: 0, currency: 'JPY' })
    const fixedAdding = ref(false)
    // 结算手续费率（%）：实付 = 应结 − 应结 × 费率；打开页面时沿用最近一次结算的费率
    const feeRate = ref(DEFAULT_FEE_PERCENT)
    // 待结算物品（原「设备/材料」）：两次结算之间随时登记并入库，本次结算全部自动带入，
    // 按各归属人「分摊比例」分摊。保存结算后被绑定到该记录、不再出现。
    const pendingItems = ref([])
    const pendingForm = ref({ name: '', quantity: 1, unit_price: 0, currency: 'JPY' })
    const pendingAdding = ref(false)
    // 每个归属人的待结算物品分摊比例：{ [owner_user_id]: 数字 }
    const ratioMap = ref({})
    // 汇率：1 人民币 = ? 日元（自动从 Google Finance 获取，可手改）
    const exchangeRate = ref(null)
    const rateLoading = ref(false)

    const rows = ref([])
    const overall = ref({ order_count: 0, sum_amount: 0, sum_service_fee: 0, sum_shipping_fee: 0, packaging: 0, net_income: 0 })
    const assignedNet = ref(0)

    // 结算记录 & 已结算区间（用于禁选已结算天数）
    const saving = ref(false)
    const settledRanges = ref([])
    const records = ref([])
    const detailVisible = ref(false)
    const detailRecord = ref(null)
    const resettling = ref(false)

    const rate = computed(() => Math.max(0, Number(exchangeRate.value) || 0))
    // 页面上按「100 日元 = ? 人民币」输入与显示；内部与落库仍是 1 人民币 = ? 日元（exchangeRate），
    // 旧结算记录与所有换算口径因此不变
    const rateInput = computed({
      get: () => (rate.value > 0 ? Math.round((100 / rate.value) * 10000) / 10000 : null),
      set: (v) => {
        const n = Number(v)
        exchangeRate.value = n > 0 ? 100 / n : null
      },
    })
    const hasRate = computed(() => rate.value > 0)

    // 1 人民币 = rate 日元 → 「100 日元 = ? 人民币」的显示值
    function formatRate100(r) {
      const n = Number(r) || 0
      return n > 0 ? (100 / n).toFixed(4) : '-'
    }
    function formatYen(v) {
      return Number(v || 0).toLocaleString()
    }
    function formatCny(v) {
      return Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    }
    // 日元 → 人民币；无汇率时返回 null
    function toCny(jpy) {
      if (!hasRate.value) return null
      return (Number(jpy) || 0) / rate.value
    }

    // 明细表格通用：名称显示（旧记录快照里的泡泡纸/胶带按语言显示）、小计文案、折算日元
    function displayName(row) {
      return row.fixed ? t(row.nameKey) : (row.name || '')
    }
    function rowSubtotalText(row) {
      const amount = rowRawAmount(row)
      if (row.currency === 'CNY') {
        if (!hasRate.value) return `CN¥${formatCny(amount)} ${t('system.settlementNeedRate')}`
        return `CN¥${formatCny(amount)} ≈ JP¥${formatYen(Math.round(amount * rate.value))}`
      }
      return `JP¥${formatYen(amount)}`
    }
    function tableTotalJpy(list) {
      return tableTotalJpyAt(list, rate.value)
    }
    // 切到日元时单价取整（日元无小数）
    function onCurrencyChange(row) {
      if (row.currency !== 'CNY') {
        row.unit_price = Math.round(Number(row.unit_price) || 0)
      }
    }
    const consumableTotalJpy = computed(() => tableTotalJpy(fixedFees.value))
    const pendingTotalJpy = computed(() => tableTotalJpy(pendingItems.value))

    // 结算固定费按净收益（取正值）分摊；待结算物品按各人卡片填写的比例分摊；
    // 最终应结 = 净收益 − 固定费分摊 − 待结算物品分摊
    const tableRows = computed(() =>
      buildSettlementRows({
        rows: rows.value,
        consumableTotal: consumableTotalJpy.value,
        pendingTotal: pendingTotalJpy.value,
        ratioOf: (r) => ratioMap.value[r.owner_user_id],
        rate: rate.value,
        feePercent: feeRate.value,
      })
    )

    const totals = computed(() => {
      const list = tableRows.value
      const finalJpy = list.reduce((a, r) => a + (Number(r.final_amount) || 0), 0)
      // 实付合计按各行相加，而不是对合计再扣手续费：逐行取整后两者会差几日元
      const payoutJpy = list.reduce((a, r) => a + (Number(r.payout_amount) || 0), 0)
      const sum = (key) => list.reduce((a, r) => a + (Number(r[key]) || 0), 0)
      return {
        sum_amount: sum('sum_amount'),
        sum_service_fee: sum('sum_service_fee'),
        sum_shipping_fee: sum('sum_shipping_fee'),
        packaging: sum('packaging'),
        net_income: list.reduce((a, r) => a + (Number(r.net_income) || 0), 0),
        consumable_share: list.reduce((a, r) => a + (Number(r.consumable_share) || 0), 0),
        equipment_share: list.reduce((a, r) => a + (Number(r.equipment_share) || 0), 0),
        final_amount: finalJpy,
        final_amount_cny: toCny(finalJpy),
        settlement_fee: list.reduce((a, r) => a + (Number(r.settlement_fee) || 0), 0),
        payout_amount: payoutJpy,
        payout_amount_cny: toCny(payoutJpy),
      }
    })

    async function loadFixedFees() {
      try {
        const res = await settlementApi.fixedFees()
        fixedFees.value = Array.isArray(res?.items) ? res.items : []
      } catch {
        fixedFees.value = []
      }
    }

    async function addFixedFee() {
      const form = fixedForm.value
      if (!String(form.name || '').trim()) {
        ElMessage.warning(t('system.settlementPendingNameRequired'))
        return
      }
      fixedAdding.value = true
      try {
        await settlementApi.addFixedFee({
          name: String(form.name).trim(),
          quantity: Math.max(0, Math.round(Number(form.quantity) || 0)),
          unit_price: Math.max(0, Number(form.unit_price) || 0),
          currency: form.currency,
        })
        fixedForm.value = { name: '', quantity: 1, unit_price: 0, currency: 'JPY' }
        await loadFixedFees()
        ElMessage.success(t('system.settlementFixedFeeAdded'))
      } finally {
        fixedAdding.value = false
      }
    }

    async function removeFixedFee(row) {
      try {
        await ElMessageBox.confirm(t('system.settlementFixedFeeDeleteConfirm'), t('common.warning'), {
          type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel')
        })
      } catch {
        return
      }
      await settlementApi.deleteFixedFee(row.id)
      await loadFixedFees()
      ElMessage.success(t('system.settlementDeleteSuccess'))
    }

    async function loadPendingItems() {
      try {
        const res = await settlementApi.pendingItems()
        pendingItems.value = Array.isArray(res?.items) ? res.items : []
      } catch {
        pendingItems.value = []
      }
    }

    async function addPendingItem() {
      const form = pendingForm.value
      if (!String(form.name || '').trim()) {
        ElMessage.warning(t('system.settlementPendingNameRequired'))
        return
      }
      pendingAdding.value = true
      try {
        await settlementApi.addPendingItem({
          name: String(form.name).trim(),
          quantity: Math.max(0, Math.round(Number(form.quantity) || 0)),
          unit_price: Math.max(0, Number(form.unit_price) || 0),
          currency: form.currency,
        })
        pendingForm.value = { name: '', quantity: 1, unit_price: 0, currency: 'JPY' }
        await loadPendingItems()
        ElMessage.success(t('system.settlementPendingAdded'))
      } finally {
        pendingAdding.value = false
      }
    }

    async function removePendingItem(row) {
      try {
        await ElMessageBox.confirm(t('system.settlementPendingDeleteConfirm'), t('common.warning'), {
          type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel')
        })
      } catch {
        return
      }
      await settlementApi.deletePendingItem(row.id)
      await loadPendingItems()
      ElMessage.success(t('system.settlementDeleteSuccess'))
    }

    // 结算区间秒：起始日 0 点 ~ 结束日 23:59:59（含结束当天整天）
    function rangeSeconds() {
      const start = Math.floor(Number(dateRange.value[0]) / 1000)
      const end = Math.floor(Number(dateRange.value[1]) / 1000) + 86399
      return { start, end }
    }

    async function load() {
      if (dateRange.value?.length !== 2) return
      loading.value = true
      try {
        const params = rangeSeconds()
        const res = await settlementApi.summary(params)
        rows.value = Array.isArray(res?.rows) ? res.rows : []
        overall.value = res?.overall || overall.value
        assignedNet.value = Number(res?.assigned_net_income || 0)
        // 初始化/保留各归属人的比例输入（新出现的默认空，已存在的沿用）
        const nextRatio = {}
        for (const r of rows.value) {
          const key = r.owner_user_id
          nextRatio[key] = Object.prototype.hasOwnProperty.call(ratioMap.value, key) ? ratioMap.value[key] : null
        }
        ratioMap.value = nextRatio
        loaded.value = true
      } finally {
        loading.value = false
      }
    }

    // 选完日期直接出数，不必再点查询；清空日期则回到空白框架
    watch(dateRange, (val) => {
      if (val?.length === 2) {
        load()
        return
      }
      rows.value = []
      loaded.value = false
    })

    // 汇率自动获取；失败时静默留空由用户手填，手动点刷新才提示原因
    async function loadExchangeRate(notify = false) {
      rateLoading.value = true
      try {
        const res = await settlementApi.exchangeRate()
        const val = Number(res?.rate)
        if (val > 0) {
          exchangeRate.value = val
          if (notify) ElMessage.success(t('system.settlementRateFetched', { rate: formatRate100(val) }))
        }
      } catch (e) {
        if (notify) ElMessage.warning(e?.response?.data?.detail || t('system.settlementRateFetchFailed'))
      } finally {
        rateLoading.value = false
      }
    }

    function formatDate(sec) {
      if (!sec) return '-'
      const d = new Date(Number(sec) * 1000)
      const p = (n) => String(n).padStart(2, '0')
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
    }

    // 禁选已结算天数：候选日的本地 0 点秒落在任一已结区间 [start_date, end_date] 内则禁用
    function disabledDate(date) {
      const sec = Math.floor(date.getTime() / 1000)
      return (settledRanges.value || []).some(
        (r) => sec >= Number(r.start_date) && sec <= Number(r.end_date)
      )
    }

    async function loadSettledRanges() {
      try {
        const res = await settlementApi.settledRanges()
        settledRanges.value = Array.isArray(res?.ranges) ? res.ranges : []
      } catch {
        settledRanges.value = []
      }
    }

    // 结算区间默认 = 上次结算结束日的次日 ~ 昨天（保存时后端也只收已过完的日期）。
    // 从未结算过、或已结到昨天时清空，由人自己选。
    function applyDefaultRange() {
      const lastEnd = (settledRanges.value || []).reduce((m, r) => Math.max(m, Number(r.end_date) || 0), 0)
      const now = new Date()
      const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1).getTime()
      if (!lastEnd) {
        dateRange.value = []
        return
      }
      // end_date 是结束日 23:59:59，+1 秒即次日本地 0 点
      const d = new Date((lastEnd + 1) * 1000)
      const start = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
      dateRange.value = start <= yesterday ? [start, yesterday] : []
    }

    async function loadRecords() {
      try {
        const res = await settlementApi.listRecords()
        records.value = Array.isArray(res?.items) ? res.items : []
      } catch {
        records.value = []
      }
    }

    async function saveSettlement() {
      if (dateRange.value?.length !== 2) {
        ElMessage.warning(t('system.settlementSelectDate'))
        return
      }
      if (!loaded.value || !tableRows.value.length) {
        ElMessage.warning(t('system.settlementQueryFirst'))
        return
      }
      const payload = {
        ...rangeSeconds(),
        exchange_rate: hasRate.value ? rate.value : null,
        settlement_fee_rate: Math.max(0, Number(feeRate.value) || 0),
        // 结算固定费快照（沿用旧「耗材」字段名）
        consumables: fixedFees.value,
        // 后端按快照里的 id 把这几件物品标记为已结算，故必须原样带上 id
        equipments: pendingItems.value,
        rows: serializeRows(tableRows.value, (r) => ratioMap.value[r.owner_user_id]),
        overall: overall.value,
        assigned_net_income: assignedNet.value,
        consumable_total: consumableTotalJpy.value,
        equipment_total: pendingTotalJpy.value,
        final_total: totals.value.final_amount,
      }
      saving.value = true
      try {
        await settlementApi.saveRecord(payload)
        ElMessage.success(t('system.settlementSaveSuccess'))
        await Promise.all([loadSettledRanges(), loadRecords(), loadPendingItems()])
        applyDefaultRange()
      } finally {
        saving.value = false
      }
    }

    function openDetail(row) {
      detailRecord.value = row
      detailVisible.value = true
    }

    /** 详情弹窗里这条记录的手续费率（%）。 */
    const detailFeePercent = computed(() => recordFeePercent(detailRecord.value))

    /** 详情弹窗里一行的手续费/实付（缺失值按该记录自己的费率推算）。 */
    function detailPayoutOf(row) {
      return payoutOf(row, detailRecord.value?.exchange_rate, detailFeePercent.value)
    }

    /** 详情弹窗里这条记录的手续费/实付合计。 */
    const detailPayout = computed(() => {
      const rec = detailRecord.value
      const list = rec?.rows || []
      let fee = 0
      let payout = 0
      for (const r of list) {
        const p = detailPayoutOf(r)
        fee += p.fee
        payout += p.payout
      }
      const recRate = Math.max(0, Number(rec?.exchange_rate) || 0)
      return { fee, payout, cny: recRate > 0 ? payout / recRate : null }
    })

    /** 本条记录的重算差额；从未重算过为 null。 */
    const resettleDiff = computed(() => detailRecord.value?.resettle?.diff || null)

    /**
     * 差额的订单级归因（后端按 (订单号, 归属人) 对齐两份快照给出）。
     *
     * `available: false` = 这条结算保存时还没有订单级快照（本功能上线前的记录），
     * 此时只能报合计差额——基线事后重建不出来，见 `settlement_orders.py`。
     */
    const resettleOrders = computed(() => resettleDiff.value?.orders || null)
    const resettleOrderRows = computed(() => resettleOrders.value?.rows || [])

    /** 差额一句话：多/少了多少钱，以及来自哪几类订单变化（明细见下表）。 */
    const resettleSummaryText = computed(() => {
      const diff = resettleDiff.value
      if (!diff) return ''
      const delta = Math.round(Number(diff.final_total_delta) || 0)
      const orders = resettleOrders.value
      const counts = {
        added: Number(orders?.added) || 0,
        removed: Number(orders?.removed) || 0,
        changed: Number(orders?.changed) || 0,
      }
      const total = counts.added + counts.removed + counts.changed
      const dir = t(delta > 0 ? 'system.settlementDiffDirMore' : 'system.settlementDiffDirLess')
      const cny = diff.final_total_delta_cny != null
        ? t('system.settlementDiffCny', { cny: formatCny(Math.abs(diff.final_total_delta_cny)) })
        : ''
      const params = { dir, delta: formatYen(Math.abs(delta)), cny, total, ...counts }
      if (!orders?.available) {
        return delta === 0 ? t('system.settlementDiffNone') : t('system.settlementDiffNoSnapshot', params)
      }
      if (delta === 0) {
        // 合计持平但订单有变动：几笔一增一减刚好抵消，这同样要核对
        return total > 0 ? t('system.settlementDiffZeroChanged', params) : t('system.settlementDiffNone')
      }
      return t('system.settlementDiffSentence', params)
    })

    function orderKindLabel(kind) {
      return t(`system.settlementDiffKind_${kind}`)
    }
    function orderKindTagType(kind) {
      return kind === 'added' ? 'success' : kind === 'removed' ? 'info' : 'warning'
    }

    /**
     * 重新结算：同一区间用最新订单数据重算，结果与原结算并存（后端算差额）。
     *
     * 汇率、结算固定费、待结算物品、手续费率全部沿用这条记录的快照，只有订单重查：差额必须只来自
     * 订单变化，混进汇率浮动就成了「谁也说不清为什么多出这几百块」。待结算物品本来
     * 也已经绑定在这条结算上，不存在「最新」一说。
     */
    async function resettleRecord() {
      const rec = detailRecord.value
      if (!rec) return
      resettling.value = true
      try {
        const res = await settlementApi.summary({ start: rec.start_date, end: rec.end_date })
        const freshRows = Array.isArray(res?.rows) ? res.rows : []
        const recRate = Math.max(0, Number(rec.exchange_rate) || 0)
        // 分摊比例取自原结算；重算后才出现的归属人没有比例，按 buildSettlementRows 的规则处理
        const ratios = {}
        for (const r of rec.rows || []) ratios[r.owner_user_id] = r.equipment_ratio

        const consumableTotal = tableTotalJpyAt(rec.consumables || [], recRate)
        const pendingTotal = tableTotalJpyAt(rec.equipments || [], recRate)
        const newRows = buildSettlementRows({
          rows: freshRows,
          consumableTotal,
          pendingTotal,
          ratioOf: (r) => ratios[r.owner_user_id],
          rate: recRate,
          feePercent: recordFeePercent(rec),
        })

        await settlementApi.resettleRecord(rec.id, {
          rows: serializeRows(newRows, (r) => ratios[r.owner_user_id]),
          overall: res?.overall || {},
          assigned_net_income: Number(res?.assigned_net_income || 0),
          consumable_total: consumableTotal,
          equipment_total: pendingTotal,
          final_total: newRows.reduce((a, r) => a + (Number(r.final_amount) || 0), 0),
        })
        ElMessage.success(t('system.settlementResettleDone'))
        await loadRecords()
        // 弹窗切到刚更新过的那条记录，直接看到对比
        const fresh = records.value.find((x) => x.id === rec.id)
        if (fresh) detailRecord.value = fresh
      } finally {
        resettling.value = false
      }
    }

    // 差额带符号显示：正=需补付，负=需退回
    function formatSignedYen(v) {
      const n = Math.round(Number(v) || 0)
      return `${n > 0 ? '+' : n < 0 ? '-' : ''}JP¥${formatYen(Math.abs(n))}`
    }
    function formatSignedCny(v) {
      if (v == null) return ''
      const n = Number(v) || 0
      return `${n > 0 ? '+' : n < 0 ? '-' : ''}CN¥${formatCny(Math.abs(n))}`
    }
    function deltaClass(v) {
      const n = Number(v) || 0
      return { 'delta-pos': n > 0, 'delta-neg': n < 0 }
    }

    // 明细弹窗里物料行的币种标签（不依赖当前汇率）
    function currencyLabel(cur) {
      return cur === 'CNY' ? t('system.settlementCnyUnit') : t('system.settlementRateJpyUnit')
    }

    async function removeRecord(id) {
      await settlementApi.deleteRecord(id)
      ElMessage.success(t('system.settlementDeleteSuccess'))
      // 该记录绑定的待结算物品会被后端解绑，重新回到待结算列表
      await Promise.all([loadSettledRanges(), loadRecords(), loadPendingItems()])
      applyDefaultRange()
    }

    onMounted(async () => {
      loadSettledRanges().then(applyDefaultRange)
      loadFixedFees()
      loadPendingItems()
      loadExchangeRate()
      await loadRecords()
      // 记录按结算区间倒序，第一条即最近一次结算
      if (records.value.length) feeRate.value = recordFeePercent(records.value[0])
    })

    return {
      t,
      loading,
      loaded,
      dateRange,
      fixedFees,
      fixedForm,
      fixedAdding,
      addFixedFee,
      removeFixedFee,
      feeRate,
      pendingItems,
      pendingForm,
      pendingAdding,
      addPendingItem,
      removePendingItem,
      ratioMap,
      exchangeRate,
      rateInput,
      formatRate100,
      rateLoading,
      loadExchangeRate,
      hasRate,
      rows,
      overall,
      assignedNet,
      tableRows,
      totals,
      consumableTotalJpy,
      pendingTotalJpy,
      formatYen,
      formatCny,
      displayName,
      rowSubtotalText,
      onCurrencyChange,
      load,
      saving,
      settledRanges,
      records,
      detailVisible,
      detailRecord,
      openDetail,
      detailPayout,
      detailPayoutOf,
      detailFeePercent,
      resettling,
      resettleRecord,
      resettleDiff,
      resettleOrders,
      resettleOrderRows,
      resettleSummaryText,
      orderKindLabel,
      orderKindTagType,
      formatSignedYen,
      formatSignedCny,
      deltaClass,
      currencyLabel,
      formatDate,
      disabledDate,
      saveSettlement,
      removeRecord,
    }
  },
})
