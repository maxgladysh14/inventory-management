<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

// Same convention as Orders/Inventory: symbol prefix, values shown as returned by the API
const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))
const formatMoney = (value, decimals = 2) => {
  const amount = Number(value || 0)
  // Sign goes before the symbol: -$985, not $-985
  const sign = amount < 0 ? '-' : ''
  return `${sign}${currencySymbol.value}${Math.abs(amount).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals
  })}`
}

const formatDate = (value) => {
  // Date-only API strings ("2026-12-13") must be read as local dates: new Date()
  // treats them as UTC midnight, which shows the previous day west of UTC.
  const dateOnly = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
  const date = value instanceof Date
    ? value
    : dateOnly
      ? new Date(...value.split('-').map((part, i) => Number(part) - (i === 1 ? 1 : 0)))
      : new Date(value)
  if (isNaN(date.getTime())) return '—'
  const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
  return date.toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' })
}

const recs = ref(null)
const loading = ref(true) // first load only
const error = ref(null)
const budget = ref(0)
const maxBudget = ref(0)
const step = ref(500)
const selected = ref(new Set())
const submitting = ref(false)
const orderError = ref(null)
const placedOrder = ref(null)

let debounceTimer = null
let requestSeq = 0

const items = computed(() => recs.value?.items ?? [])
const isFunded = (item) => item.recommended_quantity > 0
const selectedItems = computed(() => items.value.filter(i => selected.value.has(i.sku)))
const selectedTotal = computed(() => selectedItems.value.reduce((sum, i) => sum + i.line_total, 0))
const remaining = computed(() => budget.value - selectedTotal.value)

// Recommendations are only valid for the budget they were computed for. Until a
// refetch for the current slider value lands (the debounce window, or a failed
// request), the selection can cost more than the budget, so ordering is blocked.
const recsMatchBudget = computed(() => recs.value !== null && Number(recs.value.budget) === budget.value)
const overBudget = computed(() => selectedTotal.value > budget.value + 0.005)
const canPlaceOrder = computed(() =>
  !submitting.value && selectedItems.value.length > 0 && recsMatchBudget.value && !overBudget.value
)

const estimatedDelivery = computed(() => {
  if (selectedItems.value.length === 0) return '—'
  const maxLead = Math.max(...selectedItems.value.map(i => i.lead_time_days))
  const date = new Date()
  date.setDate(date.getDate() + maxLead)
  return formatDate(date)
})

const sliderFill = computed(() => {
  const pct = maxBudget.value > 0 ? (budget.value / maxBudget.value) * 100 : 0
  return `${Math.min(100, Math.max(0, pct))}%`
})

const fetchRecs = async (value) => {
  const seq = ++requestSeq
  try {
    const data = await api.getRestockRecommendations(value)
    if (seq !== requestSeq) return null // a newer request superseded this one
    recs.value = data
    // Reset selection to all funded rows on every refetch
    selected.value = new Set(data.items.filter(isFunded).map(i => i.sku))
    error.value = null
    return data
  } catch (err) {
    if (seq === requestSeq) {
      error.value = t('restocking.error')
      console.error('Restock load error:', err)
    }
    return null
  }
}

const init = async () => {
  loading.value = true
  // Budget 0 first, just to learn full_cost for the slider range
  const probe = await fetchRecs(0)
  if (probe) {
    const fullCost = Number(probe.full_cost) || 0
    const max = Math.ceil(fullCost / 1000) * 1000
    maxBudget.value = max
    step.value = max <= 5000 ? 100 : 500
    // Default to half of max, rounded to the nearest step
    budget.value = Math.round(max / 2 / step.value) * step.value
    if (budget.value > 0) await fetchRecs(budget.value)
  }
  loading.value = false
}

const onBudgetInput = (event) => {
  budget.value = Number(event.target.value)
  placedOrder.value = null
  // Debounce: only refetch once the slider has paused for 250ms
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => fetchRecs(budget.value), 250)
}

const toggle = (sku) => {
  const next = new Set(selected.value)
  if (next.has(sku)) next.delete(sku)
  else next.add(sku)
  selected.value = next
}

const errorMessage = (err) => {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map(d => (typeof d === 'string' ? d : d.msg || JSON.stringify(d))).join('; ')
  }
  return t('restocking.orderError')
}

// Retry after a failed load: re-run the first load if the slider range was never set
const retry = () => (maxBudget.value === 0 ? init() : fetchRecs(budget.value))

const placeOrder = async () => {
  if (!canPlaceOrder.value) return
  submitting.value = true
  orderError.value = null
  placedOrder.value = null
  clearTimeout(debounceTimer)
  try {
    const order = await api.createRestockOrder({
      budget: budget.value,
      items: selectedItems.value.map(i => ({ sku: i.sku, quantity: i.recommended_quantity }))
    })
    placedOrder.value = order
    await fetchRecs(budget.value)
  } catch (err) {
    orderError.value = errorMessage(err)
  } finally {
    submitting.value = false
  }
}

onMounted(init)
onBeforeUnmount(() => clearTimeout(debounceTimer))
</script>

<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error && !recs" class="error error-row" role="alert">
      <span>{{ error }}</span>
      <button type="button" class="retry-btn" @click="retry">{{ t('restocking.retry') }}</button>
    </div>
    <div v-else>
      <div v-if="error" class="error error-row" role="alert">
        <span>{{ error }}</span>
        <button type="button" class="retry-btn" @click="retry">{{ t('restocking.retry') }}</button>
      </div>

      <div class="card budget-card">
        <div class="budget-row">
          <label for="restock-budget" class="budget-label">{{ t('restocking.budgetLabel') }}</label>
          <span class="budget-value">{{ formatMoney(budget, 0) }}</span>
        </div>
        <input
          id="restock-budget"
          class="budget-slider"
          type="range"
          min="0"
          :max="maxBudget"
          :step="step"
          :value="budget"
          :disabled="maxBudget === 0"
          :style="{ '--fill': sliderFill }"
          @input="onBudgetInput"
        />
        <div class="budget-hint">
          {{ t('restocking.budgetHint', { amount: formatMoney(recs?.full_cost, 0) }) }}
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
          <div class="stat-value">{{ formatMoney(selectedTotal, 0) }}</div>
        </div>
        <div :class="['stat-card', { danger: overBudget }]">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(remaining, 0) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.selectedLines') }}</div>
          <div class="stat-value">{{ selectedItems.length }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.estimatedDelivery') }}</div>
          <div class="stat-value stat-date">{{ estimatedDelivery }}</div>
        </div>
      </div>

      <div v-if="placedOrder" class="success-panel" role="status">
        <span>{{ t('restocking.success', {
          orderNumber: placedOrder.order_number,
          date: formatDate(placedOrder.expected_delivery)
        }) }}</span>
        <router-link to="/orders">{{ t('restocking.viewInOrders') }}</router-link>
      </div>
      <div v-if="orderError" class="error" role="alert">{{ orderError }}</div>
      <div v-if="overBudget && error" class="error" role="alert">{{ t('restocking.overBudgetWarning') }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="!canPlaceOrder"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table class="restock-table">
            <thead>
              <tr>
                <th class="col-check"><span class="sr-only">{{ t('restocking.table.select') }}</span></th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.category') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.shortfall') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.sku" :class="{ muted: !isFunded(item) }">
                <td class="col-check">
                  <input
                    v-if="isFunded(item)"
                    type="checkbox"
                    :checked="selected.has(item.sku)"
                    :aria-label="`${t('restocking.table.select')} ${item.sku}`"
                    @change="toggle(item.sku)"
                  />
                </td>
                <td>
                  <div class="item-sku">{{ item.sku }}</div>
                  <div class="item-name">{{ translateProductName(item.name) }}</div>
                </td>
                <td>{{ item.category }}</td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td class="num">{{ item.shortfall.toLocaleString() }}</td>
                <td class="num">
                  <template v-if="isFunded(item)">
                    {{ item.recommended_quantity.toLocaleString() }}
                    <span v-if="item.partial" class="badge warning">{{ t('restocking.partial') }}</span>
                  </template>
                  <span v-else class="badge danger">{{ t('restocking.overBudget') }}</span>
                </td>
                <td class="num">{{ formatMoney(item.unit_cost) }}</td>
                <td class="num"><strong>{{ formatMoney(item.line_total) }}</strong></td>
                <td class="num">{{ item.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.budget-card {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 1rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: var(--color-text);
  letter-spacing: -0.025em;
}

.budget-hint {
  font-size: 0.813rem;
  color: var(--color-text-muted);
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 6px;
  border-radius: 999px;
  background: linear-gradient(to right, var(--color-primary-solid) 0, var(--color-primary-solid) var(--fill, 0%), var(--chart-track) var(--fill, 0%), var(--chart-track) 100%);
  outline: none;
  cursor: pointer;
  margin: 0.5rem 0;
}

.budget-slider:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--color-primary-solid);
  border: 2px solid var(--color-surface);
  box-shadow: var(--shadow-sm);
}

.budget-slider::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--color-primary-solid);
  border: 2px solid var(--color-surface);
  box-shadow: var(--shadow-sm);
}

.budget-slider::-moz-range-track {
  background: transparent;
}

.budget-slider:focus-visible {
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}

.stat-date {
  font-size: 1.5rem;
}

.success-panel {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  background: var(--color-success-bg);
  border: 1px solid var(--color-success-border);
  color: var(--color-success-fg);
  border-radius: 10px;
  padding: 0.875rem 1.25rem;
  margin-bottom: 1.25rem;
  font-size: 0.875rem;
  font-weight: 500;
}

.success-panel a {
  color: var(--color-primary);
  font-weight: 600;
}

.place-order-btn {
  background: var(--color-primary-solid);
  color: var(--color-on-primary);
  border: 1px solid var(--color-primary);
  border-radius: 8px;
  padding: 0.5rem 1rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.place-order-btn:hover:not(:disabled) {
  background: var(--color-primary-solid-hover);
}

.place-order-btn:focus-visible {
  outline: none;
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}

.place-order-btn:disabled {
  background: var(--color-text-subtle);
  border-color: var(--color-text-subtle);
  cursor: not-allowed;
}

.empty-state {
  padding: 1rem 0;
  color: var(--color-text-muted);
  font-size: 0.875rem;
}

.restock-table {
  width: 100%;
  min-width: 860px;
}

.restock-table th.num,
.restock-table td.num {
  text-align: right;
  white-space: nowrap;
}

.col-check {
  width: 40px;
}

.item-sku {
  font-weight: 600;
  color: var(--color-text);
}

.item-name {
  font-size: 0.813rem;
  color: var(--color-text-muted);
}

tr.muted td {
  color: var(--color-text-subtle);
}

tr.muted .item-sku {
  color: var(--color-text-subtle);
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
}

.error-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}

.retry-btn {
  padding: 0.4rem 1rem;
  background: var(--color-surface);
  color: var(--color-danger-fg);
  border: 1px solid var(--color-danger-border);
  border-radius: 6px;
  font-weight: 600;
  cursor: pointer;
}

.retry-btn:hover {
  background: var(--color-danger-bg);
}

.retry-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}
</style>
