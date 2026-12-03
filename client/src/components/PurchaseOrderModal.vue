<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="isOpen && backlogItem" class="modal-overlay" @click="close">
        <div class="modal-container" role="dialog" aria-modal="true" @click.stop>
          <div class="modal-header">
            <h3 class="modal-title">
              {{ mode === 'view' ? t('purchaseOrder.viewTitle') : t('purchaseOrder.createTitle') }}
            </h3>
            <button class="close-button" :aria-label="t('purchaseOrder.close')" @click="close">
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
                <path d="M15 5L5 15M5 5L15 15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
              </svg>
            </button>
          </div>

          <div class="modal-body">
            <div class="item-header">
              <h4 class="item-name">{{ translateProductName(backlogItem.item_name) }}</h4>
              <div class="item-meta">
                <span>{{ t('purchaseOrder.sku') }}: <span class="mono">{{ backlogItem.item_sku }}</span></span>
                <span>{{ t('purchaseOrder.orderId') }}: <span class="mono">{{ backlogItem.order_id }}</span></span>
                <span class="shortage">{{ t('purchaseOrder.shortage') }}: {{ shortage }} {{ t('purchaseOrder.units') }}</span>
              </div>
            </div>

            <!-- CREATE MODE -->
            <form v-if="mode !== 'view'" id="po-form" class="po-form" novalidate @submit.prevent="submit"
                  @focusout="touched = true">
              <div class="field">
                <label for="po-supplier">{{ t('purchaseOrder.supplierName') }} *</label>
                <input id="po-supplier" v-model="form.supplier_name" type="text" maxlength="200"
                       :placeholder="t('purchaseOrder.supplierPlaceholder')" autocomplete="off" />
                <div v-if="touched && errors.supplier" class="field-error">{{ errors.supplier }}</div>
              </div>

              <div class="field-row">
                <div class="field">
                  <label for="po-qty">{{ t('purchaseOrder.quantity') }} *</label>
                  <input id="po-qty" v-model="form.quantity" type="number" min="1" step="1" />
                  <div v-if="touched && errors.quantity" class="field-error">{{ errors.quantity }}</div>
                </div>
                <div class="field">
                  <label for="po-cost">{{ t('purchaseOrder.unitCost') }} ({{ currencySymbol }}) *</label>
                  <input id="po-cost" v-model="form.unit_cost" type="number" min="0.01" step="0.01" />
                  <div v-if="touched && errors.unitCost" class="field-error">{{ errors.unitCost }}</div>
                </div>
              </div>

              <div class="field">
                <label for="po-date">{{ t('purchaseOrder.expectedDelivery') }} *</label>
                <input id="po-date" v-model="form.expected_delivery_date" type="date" :min="todayStr" />
                <div v-if="touched && errors.date" class="field-error">{{ errors.date }}</div>
              </div>

              <div class="field">
                <label for="po-notes">{{ t('purchaseOrder.notes') }} ({{ t('purchaseOrder.optional') }})</label>
                <textarea id="po-notes" v-model="form.notes" rows="3" :placeholder="t('purchaseOrder.notesPlaceholder')"></textarea>
                <div v-if="touched && errors.notes" class="field-error">{{ errors.notes }}</div>
              </div>

              <div class="total-row">
                <span class="total-label">{{ t('purchaseOrder.total') }}</span>
                <span class="total-value">{{ formatMoney(liveTotal) }}</span>
              </div>

              <div v-if="submitError" class="error-box" role="alert">{{ submitError }}</div>
            </form>

            <!-- VIEW MODE -->
            <template v-else>
              <div v-if="viewLoading" class="state-box">{{ t('purchaseOrder.loading') }}</div>
              <div v-else-if="viewError" class="error-box" role="alert">
                <div>{{ viewError }}</div>
                <button class="btn-secondary retry" @click="loadPO">{{ t('purchaseOrder.retry') }}</button>
              </div>
              <div v-else-if="po" class="info-grid">
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.poId') }}</div>
                  <div class="info-value mono accent">{{ po.id }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.status') }}</div>
                  <div class="info-value"><span class="badge" :class="statusClass">{{ statusLabel }}</span></div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.supplier') }}</div>
                  <div class="info-value">{{ po.supplier_name }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.quantity') }}</div>
                  <div class="info-value">{{ po.quantity }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.unitCost') }}</div>
                  <div class="info-value">{{ formatMoney(po.unit_cost) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.total') }}</div>
                  <div class="info-value strong">{{ formatMoney(po.quantity * po.unit_cost) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.createdDate') }}</div>
                  <div class="info-value">{{ formatDate(po.created_date) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.expectedDelivery') }}</div>
                  <div class="info-value">{{ formatDate(po.expected_delivery_date) }}</div>
                </div>
                <div class="info-item full">
                  <div class="info-label">{{ t('purchaseOrder.notes') }}</div>
                  <div class="info-value notes">{{ po.notes || t('purchaseOrder.noNotes') }}</div>
                </div>
              </div>
            </template>
          </div>

          <div class="modal-footer">
            <button type="button" class="btn-secondary" @click="close">{{ t('purchaseOrder.close') }}</button>
            <button v-if="mode !== 'view'" type="submit" form="po-form" class="btn-primary"
                    :disabled="!isValid || submitting">
              {{ submitting ? t('purchaseOrder.creating') : t('purchaseOrder.create') }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

const { t, currentCurrency, translateProductName } = useI18n()

const props = defineProps({
  isOpen: { type: Boolean, default: false },
  backlogItem: { type: Object, default: null },
  mode: { type: String, default: 'create' }
})
const emit = defineEmits(['close', 'po-created'])

const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))
// No currency conversion: same convention as Orders.vue (symbol only).
const formatMoney = (n) => {
  const v = Number(n)
  return `${currencySymbol.value}${(Number.isFinite(v) ? v : 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

const shortage = computed(() =>
  props.backlogItem ? props.backlogItem.quantity_needed - props.backlogItem.quantity_available : 0
)

// ---- Date helpers -------------------------------------------------------
// Build 'YYYY-MM-DD' from LOCAL date parts. toISOString() would convert to UTC
// and can yield tomorrow/yesterday depending on the timezone.
const toLocalDateStr = (d) => {
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}
const addDays = (days) => {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return toLocalDateStr(d)
}
const todayStr = ref(toLocalDateStr(new Date()))

// Parse date-only strings as LOCAL dates. new Date('YYYY-MM-DD') is parsed as
// UTC midnight and displays the previous day west of UTC.
const formatDate = (str) => {
  if (!str) return '-'
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(str)
  const d = m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(str)
  if (isNaN(d.getTime())) return str
  return d.toLocaleDateString(currentCurrency.value === 'JPY' ? 'ja-JP' : 'en-US',
    { year: 'numeric', month: 'long', day: 'numeric' })
}

// ---- Create mode --------------------------------------------------------
const form = reactive({
  supplier_name: '', quantity: 1, unit_cost: '', expected_delivery_date: '', notes: ''
})
const touched = ref(false)
const submitting = ref(false)
const submitError = ref('')

const errors = computed(() => {
  const e = {}
  const supplier = String(form.supplier_name ?? '').trim()
  if (!supplier) e.supplier = t('purchaseOrder.validation.supplierRequired')
  else if (supplier.length > 120) e.supplier = t('purchaseOrder.validation.supplierTooLong')

  const qty = Number(form.quantity)
  if (form.quantity === '' || form.quantity === null || !Number.isInteger(qty) || qty <= 0) {
    e.quantity = t('purchaseOrder.validation.quantityInvalid')
  }
  const cost = Number(form.unit_cost)
  if (form.unit_cost === '' || form.unit_cost === null || !Number.isFinite(cost) || cost <= 0) {
    e.unitCost = t('purchaseOrder.validation.unitCostInvalid')
  }
  // ISO date strings compare correctly as plain strings.
  if (!form.expected_delivery_date) e.date = t('purchaseOrder.validation.dateRequired')
  else if (form.expected_delivery_date < todayStr.value) e.date = t('purchaseOrder.validation.datePast')

  if ((form.notes || '').length > 1000) e.notes = t('purchaseOrder.validation.notesTooLong')
  return e
})
const isValid = computed(() => Object.keys(errors.value).length === 0)

const liveTotal = computed(() => {
  const q = Number(form.quantity)
  const c = Number(form.unit_cost)
  return Number.isFinite(q) && Number.isFinite(c) ? q * c : 0
})

// FastAPI 422 returns detail as an array of {msg, loc}; 400/404/409 return a string.
const extractError = (err, fallback) => {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => {
      const field = Array.isArray(d.loc) ? d.loc.filter((p) => p !== 'body').join('.') : ''
      return field ? `${field}: ${d.msg}` : d.msg
    })
    return msgs.join('; ')
  }
  return fallback
}

// Unit cost prefill from demand forecasts; failure just leaves the field empty.
const prefillUnitCost = async (sku, itemId) => {
  try {
    const forecasts = await api.getDemandForecasts()
    const match = Array.isArray(forecasts) ? forecasts.find((f) => f.item_sku === sku) : null
    // Don't overwrite if the user already typed a value or the modal moved to another item.
    if (match && match.unit_cost > 0 && props.backlogItem?.id === itemId && form.unit_cost === '') {
      form.unit_cost = match.unit_cost
    }
  } catch (err) {
    console.error('Failed to load unit cost prefill', err)
  }
}

const resetForm = () => {
  todayStr.value = toLocalDateStr(new Date())
  form.supplier_name = ''
  form.quantity = Math.max(shortage.value, 1)
  form.unit_cost = ''
  form.expected_delivery_date = addDays(10)
  form.notes = ''
  touched.value = false
  submitting.value = false
  submitError.value = ''
  if (props.backlogItem) prefillUnitCost(props.backlogItem.item_sku, props.backlogItem.id)
}

const submit = async () => {
  touched.value = true
  if (submitting.value || !isValid.value) return // guard double submit
  submitting.value = true
  submitError.value = ''
  try {
    const po = await api.createPurchaseOrder({
      backlog_item_id: props.backlogItem.id,
      supplier_name: form.supplier_name.trim(),
      quantity: Number(form.quantity),
      unit_cost: Number(form.unit_cost),
      expected_delivery_date: form.expected_delivery_date,
      notes: form.notes?.trim() ? form.notes.trim() : null
    })
    emit('po-created', po)
  } catch (err) {
    console.error('Create PO failed', err)
    submitError.value = extractError(err, t('purchaseOrder.createError'))
  } finally {
    submitting.value = false
  }
}

// ---- View mode ----------------------------------------------------------
const po = ref(null)
const viewLoading = ref(false)
const viewError = ref('')
let loadToken = 0 // ignore stale responses if the modal switches items quickly

const loadPO = async () => {
  if (!props.backlogItem) return
  const token = ++loadToken
  viewLoading.value = true
  viewError.value = ''
  po.value = null
  try {
    const result = await api.getPurchaseOrderByBacklogItem(props.backlogItem.id)
    if (token === loadToken) po.value = result
  } catch (err) {
    if (token === loadToken) {
      console.error('Load PO failed', err)
      viewError.value = extractError(err, t('purchaseOrder.loadError'))
    }
  } finally {
    if (token === loadToken) viewLoading.value = false
  }
}

const statusLabel = computed(() =>
  po.value?.status === 'Pending' ? t('purchaseOrder.statusPending') : po.value?.status
)
const statusClass = computed(() => {
  const s = (po.value?.status || '').toLowerCase()
  if (s === 'received' || s === 'delivered') return 'success'
  if (s === 'shipped' || s === 'ordered') return 'info'
  if (s === 'cancelled') return 'danger'
  return 'warning'
})

// Reset / load whenever the modal opens or the target item changes.
watch(
  () => [props.isOpen, props.backlogItem?.id, props.mode],
  () => {
    if (!props.isOpen || !props.backlogItem) return
    if (props.mode === 'view') loadPO()
    else resetForm()
  },
  { immediate: true }
)

const close = () => emit('close')

const onKeydown = (e) => {
  if (e.key === 'Escape' && props.isOpen) close()
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<style scoped>
.modal-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 1rem;
}
.modal-container {
  background: var(--color-surface);
  border-radius: 12px;
  box-shadow: var(--shadow-xl);
  max-width: 640px;
  width: 100%;
  max-height: 90vh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1.5rem;
  border-bottom: 1px solid var(--color-border);
}
.modal-title {
  font-size: 1.25rem;
  font-weight: 700;
  color: var(--color-text);
  letter-spacing: -0.025em;
}
.close-button {
  background: none;
  border: none;
  color: var(--color-text-muted);
  cursor: pointer;
  padding: 0.5rem;
  display: flex;
  border-radius: 6px;
  transition: all 0.15s ease;
}
.close-button:hover { background: var(--color-surface-hover); color: var(--color-text); }
.modal-body { flex: 1; overflow-y: auto; padding: 1.5rem 2rem; }

.item-header {
  padding-bottom: 1rem;
  border-bottom: 1px solid var(--color-border);
  margin-bottom: 1.25rem;
}
.item-name { font-size: 1.25rem; font-weight: 700; color: var(--color-text); margin: 0 0 0.5rem 0; }
.item-meta { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; font-size: 0.875rem; color: var(--color-text-muted); }
.mono { font-family: 'Monaco', 'Courier New', monospace; }
.shortage { color: var(--color-danger); font-weight: 600; }

.po-form { display: flex; flex-direction: column; gap: 1rem; }
.field { display: flex; flex-direction: column; gap: 0.375rem; flex: 1; min-width: 0; }
.field-row { display: flex; gap: 1rem; }
.field label {
  font-size: 0.813rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--color-text-muted);
}
.field input, .field textarea {
  padding: 0.625rem 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  font-size: 0.938rem;
  font-family: inherit;
  color: var(--color-text);
  background: var(--color-surface);
}
.field input::placeholder, .field textarea::placeholder { color: var(--color-text-subtle); }
.field input:focus, .field textarea:focus {
  outline: none;
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}
.field textarea { resize: vertical; }
.field-error { font-size: 0.813rem; color: var(--color-danger); }

.total-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 1rem 1.25rem;
  background: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: 10px;
}
.total-label { font-size: 0.813rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--color-text-muted); }
.total-value { font-size: 1.5rem; font-weight: 700; color: var(--color-text); }

.error-box {
  padding: 0.75rem 1rem;
  background: var(--color-danger-soft);
  border: 1px solid var(--color-danger-border);
  border-radius: 8px;
  color: var(--color-danger-fg);
  font-size: 0.875rem;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.5rem;
}
.state-box { padding: 2rem; text-align: center; color: var(--color-text-muted); }
.retry { margin-top: 0.25rem; }

.info-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 1.25rem 1.5rem; }
.info-item { display: flex; flex-direction: column; gap: 0.375rem; }
.info-item.full { grid-column: 1 / -1; }
.info-label { font-size: 0.813rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--color-text-muted); }
.info-value { font-size: 0.938rem; color: var(--color-text); font-weight: 500; }
.info-value.accent { color: var(--color-primary); }
.info-value.strong { font-weight: 700; }
.info-value.notes { white-space: pre-wrap; }

.badge {
  display: inline-block;
  padding: 0.25rem 0.75rem;
  border-radius: 999px;
  font-size: 0.813rem;
  font-weight: 600;
}
.badge.warning { background: var(--color-warning-bg); color: var(--color-warning-fg); }
.badge.info { background: var(--color-info-bg); color: var(--color-info-fg); }
.badge.success { background: var(--color-success-bg); color: var(--color-success-fg); }
.badge.danger { background: var(--color-danger-bg); color: var(--color-danger-fg); }

.modal-footer {
  padding: 1.25rem 1.5rem;
  border-top: 1px solid var(--color-border);
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
}
.btn-secondary, .btn-primary {
  padding: 0.625rem 1.25rem;
  border-radius: 8px;
  font-weight: 500;
  font-size: 0.875rem;
  cursor: pointer;
  transition: all 0.15s ease;
  font-family: inherit;
}
.btn-secondary { background: var(--color-surface-hover); border: 1px solid var(--color-border); color: var(--color-text-body); }
.btn-secondary:hover { background: var(--color-border); border-color: var(--color-border-strong); }
.btn-primary { background: var(--color-primary-solid); border: 1px solid var(--color-primary-solid); color: var(--color-on-primary); }
.btn-primary:hover:not(:disabled) { background: var(--color-primary-solid-hover); }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }

.modal-enter-active, .modal-leave-active { transition: opacity 0.2s ease; }
.modal-enter-from, .modal-leave-to { opacity: 0; }
.modal-enter-active .modal-container, .modal-leave-active .modal-container { transition: transform 0.2s ease; }
.modal-enter-from .modal-container, .modal-leave-to .modal-container { transform: scale(0.95); }

@media (max-width: 520px) {
  .field-row, .info-grid { grid-template-columns: 1fr; flex-direction: column; }
}
</style>
