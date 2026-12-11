<template>
  <!-- ヤフオク!拍卖专用参数：配送方式 / 拍卖天数 / 终了时段 / 即决价格（只随本次出品提交） -->
  <el-form-item :label="t('dialogs.listingPlatform.auctionShipMethod')" required>
    <el-select :model-value="value.ship_method" style="width: 100%" @update:model-value="set('ship_method', $event)">
      <el-option v-for="m in shipMethodOptions" :key="m.value" :label="m.label" :value="m.value" />
    </el-select>
  </el-form-item>
  <el-form-item :label="t('dialogs.listingPlatform.auctionEnd')" required>
    <div class="yahoo-auction-end">
      <el-select :model-value="value.days" @update:model-value="set('days', $event)">
        <el-option
          v-for="d in YAHOO_AUCTION_DAYS"
          :key="d"
          :label="t('dialogs.listingPlatform.auctionDays', { n: d })"
          :value="d"
        />
      </el-select>
      <el-select :model-value="value.end_hour" @update:model-value="set('end_hour', $event)">
        <el-option
          v-for="h in hours"
          :key="h"
          :label="t('dialogs.listingPlatform.auctionEndHour', { from: h, to: (h + 1) % 24 })"
          :value="h"
        />
      </el-select>
    </div>
  </el-form-item>
  <el-form-item :label="t('dialogs.listingPlatform.buyoutPrice')">
    <el-input-number
      :model-value="value.buyout_price || undefined"
      :min="0"
      :max="9999999999"
      :step="100"
      :controls="false"
      style="width: 100%"
      @update:model-value="set('buyout_price', $event || 0)"
    />
  </el-form-item>
</template>

<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { YAHOO_AUCTION_DAYS, YAHOO_AUCTION_SHIP_METHODS, defaultYahooAuction } from '@/composables/useListingPlatform.js'

const props = defineProps({
  modelValue: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue'])
const { t } = useI18n()

const value = computed(() => ({ ...defaultYahooAuction(), ...(props.modelValue || {}) }))
const hours = Array.from({ length: 24 }, (_, i) => i)
const shipMethodOptions = computed(() =>
  YAHOO_AUCTION_SHIP_METHODS.map((m) => ({ value: m, label: t(`dialogs.listingPlatform.auctionShip_${m}`) }))
)

function set(key, v) {
  emit('update:modelValue', { ...value.value, [key]: v })
}
</script>

<style scoped>
.yahoo-auction-end {
  display: flex;
  gap: 8px;
  width: 100%;
}
.yahoo-auction-end > * {
  flex: 1 1 0;
  min-width: 0;
}
</style>
