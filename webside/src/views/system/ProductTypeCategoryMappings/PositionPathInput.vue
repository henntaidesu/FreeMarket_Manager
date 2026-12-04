<!--
  分类点选路径录入：一排输入框，长度即层级数。
  每一格填数字 = 逐级点第 N 个条目；填分类名文本 = 按名称点（可混排）。
  粘贴多行路径（如「1. [PCパーツ (→ jp.mercari.com)](https://…)」逐行一级）会从该格起拆成多级。
  空格子在提交时被滤掉（见 script.js 的 cleanPositions），所以预设几个空位不影响落库；
  清空某一格即等于去掉该级，不另设删除按钮。
-->
<template>
  <div class="pos-path">
    <template v-for="(pos, idx) in levels" :key="idx">
      <span v-if="idx > 0" class="pos-path__sep">-</span>
      <el-input
        :model-value="pos"
        class="pos-path__input"
        :class="{ 'pos-path__input--text': isText(pos) }"
        :style="isText(pos) ? { width: textWidth(pos) } : null"
        @update:model-value="(v) => setLevel(idx, v)"
        @paste="(e) => onPaste(idx, e)"
      />
    </template>
    <el-button circle :icon="Plus" class="pos-path__add" @click="addLevel" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Plus } from '@element-plus/icons-vue'

// 只保证「正整数」，不设上限：分类某一层可能有几十项，
// 卡上限会让合法位置填不进去。填错了出品时会报「位置 N 超出范围（当前层共 M 项）」。
const POSITION_MIN = 1
/** 默认铺满 5 级，够绝大多数分类；更深的用 + 继续加 */
const MIN_LEVELS = 5

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue'])

/** 编辑期允许空串（正在删改中），提交时由调用方过滤 */
const levels = computed(() => {
  const list = (Array.isArray(props.modelValue) ? props.modelValue : []).map((v) =>
    v === null || v === undefined || v === '' ? '' : String(v),
  )
  while (list.length < MIN_LEVELS) list.push('')
  return list
})

/** 纯数字 → 位置（钳到 ≥1）；其余原样保留为分类名（编辑中不 trim，免得名字里的空格打不进去） */
function clamp(raw) {
  const text = String(raw ?? '')
  if (!text.trim()) return ''
  if (!/^\s*\d+\s*$/.test(text)) return text
  return String(Math.max(POSITION_MIN, parseInt(text, 10)))
}

function isText(v) {
  const s = String(v ?? '').trim()
  return s !== '' && !/^\d+$/.test(s)
}

/** 文本格按字数撑宽（全角按 2 个半角算），上限交给 max-width */
function textWidth(v) {
  const units = [...String(v ?? '')].reduce((n, ch) => n + (ch.charCodeAt(0) > 0xff ? 2 : 1), 0)
  return `${Math.max(54, units * 8 + 20)}px`
}

/** 粘贴来的一行 → 一级：去掉列表序号、Markdown 链接外壳、「(→ jp.mercari.com)」后缀（与后端 clean_level_text 同口径） */
function cleanLine(line) {
  let s = String(line ?? '').trim()
  s = s.replace(/^\s*\d+[.)]\s+/, '').trim()
  const m = s.match(/^\[(.*)\]\([^)]*\)$/)
  if (m) s = m[1].trim()
  return s.replace(/\s*\(\s*→[^)]*\)\s*$/, '').trim()
}

/** 多行粘贴（或单行 Markdown 链接）拆成多级，从当前格起覆盖 */
function onPaste(idx, e) {
  const text = e?.clipboardData?.getData('text') ?? ''
  const lines = text.split(/\r?\n/).map(cleanLine).filter(Boolean)
  const multi = lines.length > 1
  if (!multi && !(lines.length === 1 && lines[0] !== text.trim())) return
  e.preventDefault()
  const next = [...levels.value]
  lines.forEach((v, i) => {
    next[idx + i] = clamp(v)
  })
  push(next)
}

function push(next) {
  emit('update:modelValue', next)
}

function setLevel(idx, value) {
  const next = [...levels.value]
  next[idx] = clamp(value)
  push(next)
}

function addLevel() {
  push([...levels.value, ''])
}
</script>

<style scoped>
.pos-path { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; }
.pos-path__sep { color: var(--el-text-color-secondary); user-select: none; }
/* el-input 自带 width:100%，在 flex 里会被撑开——固定成两位数的宽度。
   字号/高度跟随「商品类型」输入框（Element Plus default size），故不设 size="small" */
.pos-path__input { flex: 0 0 auto; width: 54px; }
.pos-path__input--text { max-width: 100%; }
.pos-path__input--text :deep(.el-input__inner) { text-align: left; }
.pos-path__input :deep(.el-input__wrapper) { padding: 0 6px; }
.pos-path__input :deep(.el-input__inner) { text-align: center; }
.pos-path__add { margin-left: 2px; }
</style>
