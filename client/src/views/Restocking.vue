<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading && !recommendation" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else-if="recommendation">
      <div class="card budget-card">
        <div class="budget-header">
          <label for="budget-slider" class="budget-label">{{ t('restocking.availableBudget') }}</label>
          <span class="budget-value">{{ formatMoney(budget) }}</span>
        </div>
        <input
          id="budget-slider"
          v-model.number="budget"
          type="range"
          class="budget-slider"
          :min="recommendation.min_budget"
          :max="recommendation.max_budget"
          :step="sliderStep"
          @input="scheduleReload"
        />
        <div class="budget-range">
          <span>{{ formatMoney(recommendation.min_budget) }}</span>
          <span>{{ formatMoney(recommendation.max_budget) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.selectedItems') }}</div>
          <div class="stat-value">{{ selectedItems.length }} / {{ recommendation.items.length }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.orderTotal') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.total_cost) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.remaining_budget) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.leadTime') }}</div>
          <div class="stat-value">{{ t('restocking.days', { count: orderLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }}</h3>
          <button
            class="place-order-btn"
            :disabled="selectedItems.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="submittedOrder" class="order-confirmation">
          {{ t('restocking.orderPlaced', { number: submittedOrder.order_number, date: formatDate(submittedOrder.expected_delivery) }) }}
          <router-link to="/orders">{{ t('restocking.viewInOrders') }}</router-link>
        </div>
        <div v-if="submitError" class="error">{{ submitError }}</div>

        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.forecast') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineCost') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
                <th>{{ t('restocking.table.status') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in recommendation.items"
                :key="item.item_sku"
                :class="{ 'not-selected': !item.selected }"
              >
                <td>
                  <div class="item-name">{{ translateProductName(item.item_name) }}</div>
                  <div class="item-sku">{{ item.item_sku }} · {{ item.supplier }}</div>
                </td>
                <td><span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span></td>
                <td class="num">{{ item.current_demand }} → {{ item.forecasted_demand }}</td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ formatMoney(item.unit_cost, 2) }}</td>
                <td class="num"><strong>{{ formatMoney(item.line_cost) }}</strong></td>
                <td class="num">{{ t('restocking.days', { count: item.lead_time_days }) }}</td>
                <td>
                  <span :class="['badge', item.selected ? 'success' : 'info']">
                    {{ item.selected ? t('restocking.included') : t('restocking.overBudget') }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const recommendation = ref(null)
    const budget = ref(0)
    const submitting = ref(false)
    const submitError = ref(null)
    const submittedOrder = ref(null)
    let reloadTimer = null

    const selectedItems = computed(() =>
      recommendation.value ? recommendation.value.items.filter(item => item.selected) : []
    )

    // The order arrives when its slowest item does, matching the backend rule.
    const orderLeadTime = computed(() =>
      selectedItems.value.length ? Math.max(...selectedItems.value.map(item => item.lead_time_days)) : 0
    )

    // Roughly 200 slider positions across the range, rounded to whole dollars.
    const sliderStep = computed(() => {
      if (!recommendation.value) return 1
      const span = recommendation.value.max_budget - recommendation.value.min_budget
      return Math.max(1, Math.round(span / 200))
    })

    const loadRecommendations = async (requestedBudget) => {
      try {
        loading.value = true
        error.value = null
        const data = await api.getRestockRecommendations(requestedBudget)
        recommendation.value = data
        // On first load the backend picks the default (midpoint) budget.
        if (requestedBudget === undefined) budget.value = data.budget
      } catch (err) {
        error.value = t('restocking.loadError')
        console.error('Restocking load error:', err)
      } finally {
        loading.value = false
      }
    }

    // Debounce so dragging the slider doesn't fire a request per pixel.
    const scheduleReload = () => {
      submittedOrder.value = null
      clearTimeout(reloadTimer)
      reloadTimer = setTimeout(() => loadRecommendations(budget.value), 200)
    }

    const placeOrder = async () => {
      try {
        submitting.value = true
        submitError.value = null
        submittedOrder.value = await api.createRestockOrder(
          selectedItems.value.map(item => ({ item_sku: item.item_sku, quantity: item.quantity }))
        )
      } catch (err) {
        submitError.value = t('restocking.submitError')
        console.error('Restock order error:', err)
      } finally {
        submitting.value = false
      }
    }

    const formatMoney = (amount, decimals = 0) =>
      formatCurrencyWithDecimals(amount, currentCurrency.value, decimals)

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
      return date.toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' })
    }

    onMounted(() => loadRecommendations())
    onBeforeUnmount(() => clearTimeout(reloadTimer))

    return {
      t,
      loading,
      error,
      recommendation,
      budget,
      sliderStep,
      selectedItems,
      orderLeadTime,
      submitting,
      submitError,
      submittedOrder,
      scheduleReload,
      placeOrder,
      formatMoney,
      formatDate,
      translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  margin-bottom: 1.5rem;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-weight: 600;
  color: #0f172a;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  width: 100%;
  accent-color: #0f172a;
}

.budget-range {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
  margin-top: 0.25rem;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.place-order-btn {
  background: #0f172a;
  color: #fff;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #94a3b8;
  cursor: not-allowed;
}

.order-confirmation {
  background: #dcfce7;
  color: #166534;
  border-radius: 6px;
  padding: 0.75rem 1rem;
  margin: 0.75rem 0;
  font-size: 0.875rem;
}

.order-confirmation a {
  margin-left: 0.5rem;
  color: #166534;
  font-weight: 600;
}

.num {
  text-align: right;
}

.item-name {
  font-weight: 500;
  color: #0f172a;
}

.item-sku {
  font-size: 0.75rem;
  color: #64748b;
}

tr.not-selected td {
  color: #94a3b8;
}
</style>
