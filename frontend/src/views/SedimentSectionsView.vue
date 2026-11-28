<template>
  <section class="page section-page">
    <header class="page-head">
      <div>
        <h2>岩芯分层样品登记</h2>
        <p class="page-desc">
          对指定岩芯批量登记实际分出的各段，单段办理入库与移交；同站位多支岩芯母样独立，
          分段不得跨岩芯挂载，有效分段不得覆盖同一段长度。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn ghost" to="/sediment_sample">返回沉积物采样</RouterLink>
      </div>
    </header>

    <form class="filter-bar core-picker" @submit.prevent="loadCore">
      <label class="filter-item">
        <span>岩芯ID（沉积物样品）</span>
        <input v-model.number="coreIdInput" data-testid="core-id" type="number" min="1" placeholder="例如 4" />
      </label>
      <button class="btn primary" data-testid="load-core" type="submit">载入岩芯</button>
      <span v-if="coreMeta" class="core-meta">
        样品编号：{{ coreMeta['样品编号'] }} ｜ 站位：{{ coreMeta['采样站位'] }} ｜ 柱状长度：{{ coreMeta['柱状长度'] }}cm
      </span>
    </form>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>

    <template v-if="coreId">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">岩芯长度(cm)</span>
          <strong class="stat-value">{{ inventory?.岩芯长度 ?? '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已交接总长度</span>
          <strong class="stat-value">{{ inventory?.已交接总长度 ?? '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">剩余库存总长度</span>
          <strong class="stat-value">{{ inventory?.剩余库存总长度 ?? '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">库存加总 / 原始长度</span>
          <strong class="stat-value" :class="{ warn: inventory && !inventory.未超原始长度 }">
            {{ inventory?.库存加总长度 ?? '—' }} / {{ inventory?.岩芯长度 ?? '—' }}
          </strong>
        </article>
      </div>

      <section class="panel">
        <h3>批量登记分层样品（分层样品列表）</h3>
        <p class="hint">按 起始深度-结束深度 半开区间登记，端点相接允许、区间重叠拒绝；重送同一份列表只生效一次。</p>
        <table class="data-table">
          <thead>
            <tr><th>分层标签</th><th>起始深度(cm)</th><th>结束深度(cm)</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in draftRows" :key="index">
              <td><input v-model="row.标签" :data-testid="`draft-label-${index}`" placeholder="如 A-1" /></td>
              <td><input v-model.number="row.起始深度" :data-testid="`draft-start-${index}`" type="number" step="0.1" /></td>
              <td><input v-model.number="row.结束深度" :data-testid="`draft-end-${index}`" type="number" step="0.1" /></td>
              <td><button class="link danger" type="button" @click="draftRows.splice(index, 1)">删除</button></td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="add-draft" @click="addDraftRow">增加一段</button>
          <button class="btn primary" type="button" data-testid="submit-sections" :disabled="submitting" @click="submitSections">
            {{ submitting ? '提交中…' : '批量登记' }}
          </button>
        </div>
      </section>

      <section class="panel">
        <h3>该岩芯分层样品（单段入库 / 移交 / 签收）</h3>
        <table class="data-table">
          <thead>
            <tr>
              <th>段ID</th><th>分层标签</th><th>原深度区间</th><th>分段长度</th>
              <th>状态</th><th>领取人</th><th>可执行操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="sec in sections" :key="sec.id" :data-status="sec.状态">
              <td>{{ sec.id }}</td>
              <td>{{ sec.分层标签 }}</td>
              <td>{{ sec.原深度区间 }}</td>
              <td>{{ sec.分段长度 }}</td>
              <td><span class="status-tag" :data-state="sec.状态">{{ sec.状态 }}</span></td>
              <td>{{ sec.领取人 ?? '—' }}</td>
              <td class="row-actions">
                <button v-if="sec.状态 === '待入库'" class="link" type="button" @click="doAction(sec.id, '执行入库')">执行入库</button>
                <button v-if="sec.状态 === '已入库'" class="link" type="button" @click="doAction(sec.id, '移交样品')">移交样品</button>
                <button v-if="sec.状态 === '移交中'" class="link" type="button" @click="doAction(sec.id, '签收取样')">签收取样</button>
                <button
                  v-if="sec.状态 === '待入库' || sec.状态 === '已入库'"
                  class="link" type="button" @click="openRelabel(sec)">更正标签</button>
                <button
                  v-if="sec.状态 === '待入库' || sec.状态 === '已入库'"
                  class="link" type="button" @click="openInterval(sec)">调整切点</button>
                <button class="link" type="button" @click="openTrace(sec)">溯源/历史</button>
                <span v-if="sec.状态 === '移交中' || sec.状态 === '已签收'" class="frozen-note">标签·切点已冻结</span>
              </td>
            </tr>
            <tr v-if="!sections.length">
              <td colspan="7" class="empty-state">该岩芯尚未登记分层样品</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="panel two-col">
        <div>
          <h3>仍可办理的区间</h3>
          <p class="hint">改切点期间，分段员据此确认余下哪些长度还能登记或调整。</p>
          <ul class="interval-list">
            <li v-for="(gap, i) in available?.可登记空白区间" :key="`g-${i}`">
              空白可登记：[{{ gap.起始深度 }}, {{ gap.结束深度 }})，长度 {{ gap.分段长度 }}
            </li>
            <li v-if="available && !available.可登记空白区间.length" class="muted">无空白区间（已铺满或已登记）</li>
            <li v-for="sec in available?.可调整分段" :key="`a-${sec.id}`" class="ok">
              可调整：{{ sec.分层标签 }} {{ sec.原深度区间 }}（{{ sec.状态 }}）
            </li>
            <li v-for="sec in available?.移交中分段" :key="`h-${sec.id}`" class="warn-text">
              移交中（冻结）：{{ sec.分层标签 }} {{ sec.原深度区间 }}
            </li>
            <li v-for="sec in available?.已签收分段" :key="`s-${sec.id}`" class="warn-text">
              已签收（冻结）：{{ sec.分层标签 }} {{ sec.原深度区间 }}
            </li>
          </ul>
        </div>
        <div>
          <h3>库存区间加总校验</h3>
          <ul class="interval-list">
            <li>已交接：{{ inventory?.已交接总长度 ?? 0 }}cm（{{ (inventory?.已交接分段 ?? []).map((s) => s.分层标签).join('、') || '无' }}）</li>
            <li>剩余库存：{{ inventory?.剩余库存总长度 ?? 0 }}cm（{{ (inventory?.剩余库存分段 ?? []).map((s) => s.分层标签).join('、') || '无' }}）</li>
            <li>未登记空白：{{ inventory?.未登记空白长度 ?? 0 }}cm</li>
            <li :class="{ ok: inventory?.未超原始长度, warn: inventory && !inventory.未超原始长度 }">
              加总 {{ inventory?.库存加总长度 ?? 0 }} ≤ 岩芯 {{ inventory?.岩芯长度 ?? 0 }}：{{ inventory?.未超原始长度 ? '通过' : '超限' }}
            </li>
          </ul>
        </div>
      </section>
    </template>

    <!-- 标签更正 -->
    <div v-if="relabelTarget" class="modal-backdrop" data-testid="relabel-modal" @click.self="relabelTarget = null">
      <form class="modal" @submit.prevent="submitRelabel">
        <h3>更正分层标签</h3>
        <p class="hint">段 {{ relabelTarget.id }} ｜ 原深度 {{ relabelTarget.原深度区间 }} ｜ 当前标签「{{ relabelTarget.分层标签 }}」</p>
        <label class="create-field"><span>新标签</span>
          <input v-model="relabelNew" data-testid="relabel-input" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="relabelTarget = null">取消</button>
          <button class="btn primary" type="submit">确认更正</button>
        </div>
      </form>
    </div>

    <!-- 切点调整 -->
    <div v-if="intervalTarget" class="modal-backdrop" data-testid="interval-modal" @click.self="intervalTarget = null">
      <form class="modal" @submit.prevent="submitInterval">
        <h3>调整切点</h3>
        <p class="hint">{{ intervalTarget.分层标签 }} ｜ 原区间 {{ intervalTarget.原深度区间 }}；移交中/已签收段切点冻结。</p>
        <label class="create-field"><span>起始深度</span>
          <input v-model.number="intervalStart" data-testid="interval-start" type="number" step="0.1" required />
        </label>
        <label class="create-field"><span>结束深度</span>
          <input v-model.number="intervalEnd" data-testid="interval-end" type="number" step="0.1" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="intervalTarget = null">取消</button>
          <button class="btn primary" type="submit">确认调整</button>
        </div>
      </form>
    </div>

    <!-- 溯源/历史 -->
    <div v-if="traceData" class="modal-backdrop" data-testid="trace-modal" @click.self="traceData = null">
      <div class="modal wide">
        <h3>分层溯源与标签历史</h3>
        <ul class="interval-list">
          <li>母样岩芯ID：{{ traceData['母样岩芯ID'] }} ｜ 母样编号：{{ traceData['母样样品编号'] }}</li>
          <li>采样站位：{{ traceData['采样站位'] }} ｜ 原深度：{{ traceData['原深度区间'] }}（长度 {{ traceData['分段长度'] }}）</li>
          <li>当前状态：{{ traceData['当前状态'] }} ｜ 领取人：{{ traceData['领取人'] ?? '—' }}</li>
          <li>入库：{{ traceData['入库时间'] ?? '—' }} ｜ 移交：{{ traceData['移交时间'] ?? '—' }} ｜ 签收：{{ traceData['签收时间'] ?? '—' }}</li>
        </ul>
        <h4>标签历史（已签收段仍保留原标签）</h4>
        <ul class="interval-list">
          <li v-for="(h, i) in traceData['标签历史']" :key="`l-${i}`">{{ h.时间 }} ｜ {{ h.操作 }} ｜ 标签「{{ h.标签 }}」 ｜ {{ h.操作人 ?? '—' }}</li>
        </ul>
        <h4>切点历史</h4>
        <ul class="interval-list">
          <li v-for="(h, i) in traceData['切点历史']" :key="`c-${i}`">{{ h.时间 }} ｜ {{ h.操作 }} ｜ [{{ h.起始深度 }}, {{ h.结束深度 }}) ｜ {{ h.操作人 ?? '—' }}</li>
        </ul>
        <div class="page-actions"><button class="btn primary" type="button" @click="traceData = null">关闭</button></div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { listEntries } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import {
  adjustSectionInterval,
  fetchAvailableIntervals,
  fetchCoreInventory,
  fetchSectionTrace,
  listCoreSections,
  registerSections,
  relabelSection,
  runSectionAction,
  type AvailableIntervals,
  type InventorySummary,
  type SedimentSection,
  type SectionInput,
} from '@/api/sediment-sections'

const coreIdInput = ref<number | null>(null)
const coreId = ref<number | null>(null)
const coreMeta = ref<EntryRow | null>(null)
const sections = ref<SedimentSection[]>([])
const inventory = ref<InventorySummary | null>(null)
const available = ref<AvailableIntervals | null>(null)
const errorMessage = ref('')
const submitting = ref(false)

const draftRows = ref<SectionInput[]>([{ 标签: '', 起始深度: 0, 结束深度: 4 }])

const relabelTarget = ref<SedimentSection | null>(null)
const relabelNew = ref('')
const intervalTarget = ref<SedimentSection | null>(null)
const intervalStart = ref(0)
const intervalEnd = ref(0)
const traceData = ref<Record<string, any> | null>(null)

function addDraftRow() {
  const last = draftRows.value[draftRows.value.length - 1]
  const start = last ? Number(last.结束深度) || 0 : 0
  draftRows.value.push({ 标签: '', 起始深度: start, 结束深度: start + 4 })
}

async function loadCore() {
  errorMessage.value = ''
  if (!coreIdInput.value) {
    errorMessage.value = '请输入岩芯ID'
    return
  }
  const id = Number(coreIdInput.value)
  try {
    const page = await listEntries('sediment_sample', {})
    const found = page.items.find((r) => Number(r.id) === id)
    if (!found) {
      errorMessage.value = `岩芯（沉积物样品）${id} 不存在`
      coreId.value = null
      coreMeta.value = null
      return
    }
    coreMeta.value = found
    coreId.value = id
    await refresh()
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '载入岩芯失败'
  }
}

async function refresh() {
  if (!coreId.value) return
  const id = coreId.value
  const [secRes, invRes, availRes] = await Promise.all([
    listCoreSections(id),
    fetchCoreInventory(id),
    fetchAvailableIntervals(id),
  ])
  sections.value = secRes.items ?? []
  inventory.value = invRes
  available.value = availRes
}

async function submitSections() {
  if (!coreId.value) return
  errorMessage.value = ''
  const payload = draftRows.value
    .filter((r) => r.标签.trim() !== '')
    .map((r) => ({ 标签: r.标签.trim(), 起始深度: Number(r.起始深度), 结束深度: Number(r.结束深度) }))
  if (!payload.length) {
    errorMessage.value = '至少填写一段有效的分层（标签与深度）'
    return
  }
  submitting.value = true
  try {
    const res = await registerSections(coreId.value, payload)
    if (!res.ok) throw new Error(res.message)
    draftRows.value = [{ 标签: '', 起始深度: 0, 结束深度: 4 }]
    await refresh()
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '批量登记失败'
  } finally {
    submitting.value = false
  }
}

async function doAction(sectionId: number, action: '执行入库' | '移交样品' | '签收取样') {
  errorMessage.value = ''
  try {
    const res = await runSectionAction(sectionId, action)
    if (!res.ok) throw new Error(res.message)
    await refresh()
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '操作失败'
  }
}

function openRelabel(sec: SedimentSection) {
  relabelTarget.value = sec
  relabelNew.value = sec.分层标签
}

async function submitRelabel() {
  if (!relabelTarget.value) return
  errorMessage.value = ''
  try {
    const res = await relabelSection(relabelTarget.value.id, relabelNew.value.trim())
    if (!res.ok) throw new Error(res.message)
    relabelTarget.value = null
    await refresh()
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '标签更正失败'
  }
}

function openInterval(sec: SedimentSection) {
  intervalTarget.value = sec
  intervalStart.value = Number(sec.起始深度)
  intervalEnd.value = Number(sec.结束深度)
}

async function submitInterval() {
  if (!intervalTarget.value) return
  errorMessage.value = ''
  try {
    const res = await adjustSectionInterval(
      intervalTarget.value.id,
      Number(intervalStart.value),
      Number(intervalEnd.value),
    )
    if (!res.ok) throw new Error(res.message)
    intervalTarget.value = null
    await refresh()
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '切点调整失败'
  }
}

async function openTrace(sec: SedimentSection) {
  errorMessage.value = ''
  try {
    traceData.value = await fetchSectionTrace(sec.id)
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '溯源查询失败'
  }
}
</script>

<style scoped>
.core-picker { align-items: flex-end; flex-wrap: wrap; gap: 12px; }
.core-meta { color: var(--text-secondary, #4a5568); font-size: 13px; }
.panel { background: #fff; border: 1px solid var(--border-color, #e2e8f0); border-radius: 8px; padding: 16px; margin-bottom: 18px; }
.panel h3 { margin: 0 0 8px; font-size: 15px; }
.hint { font-size: 12px; color: var(--text-secondary, #718096); margin: 4px 0 10px; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.interval-list { list-style: none; padding: 0; margin: 0; font-size: 13px; display: flex; flex-direction: column; gap: 6px; }
.interval-list .muted { color: #a0aec0; }
.interval-list .ok { color: #2f855a; }
.interval-list .warn, .warn-text { color: #c05621; }
.status-tag { padding: 2px 8px; border-radius: 10px; font-size: 12px; background: #edf2f7; }
.status-tag[data-state='已签收'] { background: #c6f6d5; color: #22543d; }
.status-tag[data-state='移交中'] { background: #feebc8; color: #7b341e; }
.status-tag[data-state='已入库'] { background: #bee3f8; color: #2a4365; }
.frozen-note { font-size: 12px; color: #c05621; }
.frozen-note::before { content: '🔒 '; }
.modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.35); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: #fff; border-radius: 8px; padding: 24px; width: 460px; max-height: 82vh; overflow-y: auto; }
.modal.wide { width: 620px; }
.create-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
.create-field span { font-size: 13px; color: var(--text-secondary, #4a5568); }
.create-field input { padding: 6px 8px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; font-size: 13px; }
table input { padding: 4px 6px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; width: 100%; box-sizing: border-box; }
.warn { color: #c53030; }
</style>
