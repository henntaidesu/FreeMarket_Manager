/**
 * 地区分析页的 ECharts option。配色 / 坐标轴沿用系统概览的 chartTheme：
 * 系列色按 SERIES 顺位取，不同量纲不共图（不做双 y 轴）。
 */
import {
  INK,
  SERIES,
  SURFACE,
  categoryAxis,
  formatInt,
  tooltipStyle,
  valueAxis,
} from '../Dashboard/chartTheme.js'

const GRID = { top: 34, left: 8, right: 12, bottom: 4, containLabel: true }
const LEGEND = {
  top: 0,
  right: 0,
  type: 'scroll',
  itemWidth: 12,
  itemHeight: 8,
  itemGap: 14,
  icon: 'roundRect',
  textStyle: { color: INK.secondary, fontSize: 12 },
  pageTextStyle: { color: INK.secondary },
}

const row = (label, value) =>
  `<div style="display:flex;justify-content:space-between;gap:16px"><span>${label}</span>` +
  `<b style="font-variant-numeric:tabular-nums">${value}</b></div>`

/** 按月订单数（柱）；提示框带上成交额与平均送达 */
export function buildMonthlyOption(months, labels) {
  return {
    grid: { ...GRID, top: 12 },
    tooltip: {
      trigger: 'axis',
      ...tooltipStyle,
      formatter: (params) => {
        const m = months[params?.[0]?.dataIndex] || {}
        return (
          `<div style="margin-bottom:6px;color:${INK.secondary}">${m.month || ''}</div>` +
          row(labels.orders, formatInt(m.orders)) +
          row(labels.amount, `¥${formatInt(m.amount)}`) +
          row(labels.avgDays, m.avg_days == null ? '—' : m.avg_days.toFixed(2))
        )
      },
    },
    xAxis: categoryAxis(months.map((m) => m.month)),
    yAxis: valueAxis(),
    series: [
      {
        name: labels.orders,
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: { color: SERIES[0], borderRadius: [4, 4, 0, 0] },
        data: months.map((m) => m.orders),
      },
    ],
  }
}

/** 焦点下一级的前 5 个地区按月走势（多折线，颜色按排名顺位） */
export function buildRegionSeriesOption(months, series) {
  return {
    grid: GRID,
    legend: { ...LEGEND, data: series.map((s) => s.name) },
    tooltip: { trigger: 'axis', ...tooltipStyle },
    xAxis: categoryAxis(months.map((m) => m.month), { boundaryGap: false }),
    yAxis: valueAxis(),
    series: series.map((s, i) => ({
      name: s.name,
      type: 'line',
      showSymbol: true,
      symbolSize: 6,
      lineStyle: { color: SERIES[i % SERIES.length], width: 2 },
      itemStyle: { color: SERIES[i % SERIES.length], borderColor: SURFACE, borderWidth: 1 },
      data: s.values,
    })),
  }
}

/** 送达天数分布（单系列柱） */
export function buildHistogramOption(buckets, bucketLabel, countLabel) {
  return {
    grid: { ...GRID, top: 12 },
    tooltip: {
      trigger: 'axis',
      ...tooltipStyle,
      formatter: (p) => `${p[0].name}<br/>${row(countLabel, formatInt(p[0].value))}`,
    },
    xAxis: categoryAxis(buckets.map(bucketLabel)),
    yAxis: valueAxis(),
    series: [
      {
        name: countLabel,
        type: 'bar',
        barMaxWidth: 36,
        itemStyle: { color: SERIES[2], borderRadius: [4, 4, 0, 0] },
        data: buckets.map((b) => b.count),
      },
    ],
  }
}

/** 商品类型件数（横向柱，最多的在最上面） */
export function buildTypesOption(types, labels) {
  const rows = [...types].reverse()
  return {
    grid: { top: 4, left: 8, right: 40, bottom: 4, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      ...tooltipStyle,
      formatter: (p) => {
        const tp = rows[p?.[0]?.dataIndex] || {}
        return (
          `<div style="margin-bottom:6px">${tp.label}</div>` +
          row(labels.qty, formatInt(tp.qty)) +
          row(labels.share, `${(tp.share * 100).toFixed(1)}%`) +
          (tp.lift == null ? '' : row(labels.lift, `×${tp.lift.toFixed(2)}`))
        )
      },
    },
    xAxis: valueAxis(),
    yAxis: {
      ...categoryAxis(rows.map((r) => r.label)),
      axisLabel: { color: INK.secondary, fontSize: 11, width: 120, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { color: SERIES[3], borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', color: INK.secondary, fontSize: 11 },
        data: rows.map((r) => r.qty),
      },
    ],
  }
}
