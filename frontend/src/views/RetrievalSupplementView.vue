<template>
  <section class="page retrieval-page" data-testid="retrieval-supplement-page">
    <header class="page-head">
      <div>
        <h2>查阅申请待补档办理台</h2>
        <p class="page-desc">
          公众服务办理入口：历史流量查阅申请按 A/B/C 材料跟踪交付、补答预受理、窗口再次领取、
          资料整编补档凭据回传、两处交付对账与未知材料继续核对。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="refresh-pending" type="button" :disabled="loading" @click="refresh()">
          {{ loading ? '刷新中…' : '刷新待补档列表' }}
        </button>
        <button class="btn" data-testid="run-scenario" type="button" :disabled="runningScenario || !!busy" @click="runScenario">
          {{ runningScenario ? '场景演练中…' : '一键演练 A/B/C 叙事场景' }}
        </button>
        <button class="btn ghost" data-testid="reset-scenario" type="button" :disabled="runningScenario || !!busy" @click="resetAll">
          重置场景起点
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">待补档申请</span><strong class="stat-value" data-testid="stat-pending-cases">{{ board?.pending_cases ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">待补档/待核材料</span><strong class="stat-value">{{ board?.pending_materials ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">真实 B 送达数</span><strong class="stat-value" data-testid="stat-b-deliveries">{{ board?.real_b_deliveries ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">C 仍待核申请</span><strong class="stat-value">{{ board?.c_still_verifying.length ?? 0 }}</strong></article>
    </div>

    <p v-if="notice" class="notice" :class="notice.kind === 'ok' ? 'notice-ok' : 'notice-error'" data-testid="notice">
      {{ notice.text }}
    </p>

    <div v-if="scenarioChecks.length" class="check-strip" data-testid="scenario-checklist">
      <div v-for="item in scenarioChecks" :key="item.key" class="check-item" :class="item.ok ? 'check-ok' : 'check-bad'" :data-testid="`check-${item.key}`">
        <span class="check-icon">{{ item.ok ? '✓' : '…' }}</span>
        <div>
          <strong>{{ item.label }}</strong>
          <small>{{ item.detail }}</small>
        </div>
      </div>
    </div>

    <div v-for="c in board?.cases ?? []" :key="c.id" class="case-card" :data-testid="`case-card-${c.id}`" :data-case-no="c.case_no">
      <div class="case-head">
        <div>
          <h3>{{ c.case_no }} · {{ c.title }}</h3>
          <p class="case-meta">申请人：{{ c.applicant }}　登记：{{ c.created_at }}　<span class="badge" :class="badgeClass(c.status)">{{ c.status }}</span></p>
          <p v-if="c.continuable_window" class="continue-line" data-testid="continuable-window">
            可继续的窗口：<strong>{{ c.continuable_window.window_id }} {{ c.continuable_window.window_name ?? '' }}</strong>
            （{{ c.continuable_window.reason }}）
          </p>
          <p v-else class="continue-line muted">当前没有可继续办理的窗口任务。</p>
        </div>
      </div>

      <div class="table-scroll">
        <table class="data-table material-table" :data-testid="`material-table-${c.id}`">
          <thead>
            <tr>
              <th>材料</th><th>状态</th><th>核查结论</th><th>发送号 / 回执</th><th>交付窗口</th><th>办理操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in c.materials" :key="m.code" :data-testid="`material-row-${c.id}-${m.code}`" :data-status="m.status">
              <td>
                <strong>{{ m.code }}</strong>　{{ m.name }}
                <div v-if="m.note" class="cell-note">{{ m.note }}</div>
              </td>
              <td><span class="badge" :class="badgeClass(m.status)">{{ m.status }}</span></td>
              <td>
                <span v-if="m.conclusion">{{ m.conclusion }}</span>
                <span v-else class="muted">未下结论</span>
                <div v-if="m.missing_confirmed" class="cell-note error-text">已证实不存在（需证据）</div>
              </td>
              <td class="mono">
                <template v-if="m.send_no">
                  <div data-testid="send-no">{{ m.send_no }}</div>
                  <div class="muted">回执：{{ m.receipt_no ?? '—' }} {{ m.receipt_verified ? '· 已核实' : '· 待核实' }}</div>
                </template>
                <span v-else class="muted">—</span>
              </td>
              <td>{{ m.window_id ?? '—' }}</td>
              <td class="row-actions wrap">
                <template v-if="m.code === 'A'">
                  <button class="link" :data-testid="`btn-send-A-${c.id}`" type="button" :disabled="!!busy" @click="querySend(c, m.send_no ?? '')">回查原发送号</button>
                  <button class="link" :data-testid="`btn-complete-A-${c.id}`" type="button" :disabled="!!busy" @click="run(`办结材料A`, () => retrievalApi.completeMaterial(c.id, 'A', { note: 'A 已交付且发送号核对一致，先行办结' }))">办结已有材料</button>
                </template>
                <template v-else-if="m.code === 'B'">
                  <button class="link" :data-testid="`btn-preaccept-B-W01-${c.id}`" type="button" :disabled="!!busy" @click="run('旧窗 W01 预受理 B', () => retrievalApi.preaccept(c.id, 'B', { window_id: 'W01', operator: '周受理' }))">旧窗预受理</button>
                  <button class="link" :data-testid="`btn-claim-B-W02-${c.id}`" type="button" :disabled="!!busy" @click="run('接班窗 W02 再次领取', () => retrievalApi.addClaim(c.id, 'B', { window_id: 'W02', kind: '再次领取', operator: '吴接班' }))">新窗再次领取</button>
                  <button class="link" :data-testid="`btn-supplement-B-${c.id}`" type="button" :disabled="!!busy" @click="supplementB(c)">档案递交正式补档</button>
                  <button class="link" :data-testid="`btn-resend-B-${c.id}`" type="button" :disabled="!!busy" @click="resendB(c)">发送前核查</button>
                  <button class="link" :data-testid="`btn-deliver-B-W01-${c.id}`" type="button" :disabled="!!busy" @click="deliverB(c, 'W01')">W01 尝试交付 B</button>
                  <button class="link" :data-testid="`btn-deliver-B-W02-${c.id}`" type="button" :disabled="!!busy" @click="deliverB(c, 'W02')">W02 尝试交付 B</button>
                  <button class="link" :data-testid="`btn-verify-B-${c.id}`" type="button" :disabled="!!busy" @click="run('核实 B 原回执', () => retrievalApi.verifyReceipt(c.id, 'B'))">核实原回执</button>
                </template>
                <template v-else-if="m.code === 'C'">
                  <span class="muted">继续核对（见下方核对登记）</span>
                </template>
                <template v-else>
                  <button class="link" type="button" :disabled="!!busy" @click="run(`发送核查 ${m.code}`, () => retrievalApi.resendCheck(c.id, m.code))">发送前核查</button>
                  <button class="link" type="button" :disabled="!!busy" @click="run(`窗口交付 ${m.code}`, () => retrievalApi.deliver(c.id, m.code, { window_id: c.windows[0]?.id ?? 'W01' }))">窗口交付</button>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="c.case_no === 'CR-LS-2026-1206-01'" class="check-form" data-testid="c-check-form">
        <label>
          <span>C 核对进展说明</span>
          <input v-model="cNote" data-testid="c-note-input" placeholder="例如：继续比对王家坝 2016 年汛期测流簿，仍未查清" />
        </label>
        <label class="evidence-field">
          <span>核查证据（仅在登记“已证实不存在”时必填）</span>
          <input v-model="cEvidence" data-testid="c-evidence-input" placeholder="缺少证据时，C 只能保持待核" />
        </label>
        <button class="btn" data-testid="btn-check-C" type="button" :disabled="!!busy" @click="checkC(c, false)">登记继续核对</button>
        <button class="btn danger" data-testid="btn-missing-C" type="button" :disabled="!!busy" @click="checkC(c, true)">登记已证实不存在</button>
        <span class="guard-hint">规则：缺少 C 的结果不能写成已证实不存在。</span>
      </div>

      <div class="panel-grid">
        <section class="sub-panel" data-testid="windows-panel">
          <h4>窗口与领取申请</h4>
          <table class="data-table compact">
            <thead><tr><th>窗口</th><th>领取/预受理申请</th><th>状态</th><th>签署时间</th></tr></thead>
            <tbody>
              <tr v-for="w in c.windows" :key="w.id">
                <td>{{ w.id }} {{ w.name }}<div class="cell-note">{{ w.role }} · {{ w.operator }}</div></td>
                <td>
                  <div v-for="cl in claimsOf(c, w.id)" :key="cl.id" class="claim-line">
                    <span class="mono">{{ cl.claim_no }}</span>（{{ cl.kind }}）
                  </div>
                  <span v-if="!claimsOf(c, w.id).length" class="muted">无</span>
                </td>
                <td>
                  <span v-for="cl in claimsOf(c, w.id)" :key="`s-${cl.id}`" class="badge" :class="badgeClass(cl.state)">{{ cl.state }}</span>
                  <span v-if="!claimsOf(c, w.id).length" class="muted">{{ w.state }}</span>
                </td>
                <td class="mono">{{ claimsOf(c, w.id).map((cl) => cl.signed_at).join('；') || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="sub-panel" data-testid="credentials-panel">
          <h4>补档凭据与已受理答复</h4>
          <table class="data-table compact">
            <thead><tr><th>补档凭据</th><th>材料</th><th>档案/签返人</th><th>核销</th><th>已受理答复</th></tr></thead>
            <tbody>
              <tr v-for="cr in c.credentials" :key="cr.code">
                <td class="mono">{{ cr.code }}</td>
                <td>{{ cr.material_code }}</td>
                <td>档案#{{ cr.source_archive_id }}<div class="cell-note">{{ cr.signer }} · {{ cr.signed_at }}</div></td>
                <td><span class="badge" :class="cr.used ? 'badge-green' : 'badge-amber'">{{ cr.used ? '已核销（一次）' : '有效未用' }}</span></td>
                <td>
                  <span v-for="an in answersOf(cr.code)" :key="an.answer_no" class="mono">{{ an.answer_no }} @{{ an.window_id }}</span>
                  <span v-if="!answersOf(cr.code).length" class="muted">尚未办理答复</span>
                </td>
              </tr>
              <tr v-if="!c.credentials.length"><td colspan="5" class="empty-state">档案员递交正式补档后，资料整编回传与原申请关联的补档凭据。</td></tr>
            </tbody>
          </table>
        </section>

        <section class="sub-panel" data-testid="attempts-panel">
          <h4>两处交付尝试与真实送达</h4>
          <table class="data-table compact">
            <thead><tr><th>尝试/送达</th><th>窗口</th><th>材料</th><th>状态</th><th>发送号 / 回执</th></tr></thead>
            <tbody>
              <tr v-for="a in c.attempts" :key="a.id" :data-testid="`attempt-${c.id}-${a.id}`">
                <td class="mono">{{ a.attempt_no ?? `#${a.id}` }}<div class="cell-note">{{ a.phase }}</div></td>
                <td>{{ a.window_id }}</td>
                <td>{{ a.material_code }}</td>
                <td><span class="badge" :class="badgeClass(a.status)">{{ a.status }}</span></td>
                <td class="mono">
                  <template v-if="deliveryOfAttempt(c, a)">
                    {{ deliveryOfAttempt(c, a)?.send_no }}<br /><span class="muted">{{ deliveryOfAttempt(c, a)?.receipt_no }}</span>
                  </template>
                  <span v-else class="muted">—</span>
                </td>
              </tr>
              <tr v-if="!c.attempts.length"><td colspan="5" class="empty-state">尚无交付尝试。</td></tr>
            </tbody>
          </table>
        </section>

        <section class="sub-panel timeline-panel" data-testid="timeline-panel">
          <h4>办理时间线</h4>
          <ol class="timeline-list">
            <li v-for="(ev, i) in [...c.events].reverse()" :key="i">
              <span class="timeline-at mono">{{ ev.at }}</span>
              <span class="badge badge-blue">{{ ev.type }}</span>
              <span class="timeline-text">{{ ev.text }}</span>
            </li>
          </ol>
        </section>
      </div>
    </div>

    <section class="log-panel" data-testid="action-log-panel">
      <h4>本次操作记录</h4>
      <div v-if="!logs.length" class="muted">在上方点击任一办理按钮，或使用“一键演练 A/B/C 叙事场景”。</div>
      <ul class="log-list">
        <li v-for="(line, i) in logs" :key="i">{{ line }}</li>
      </ul>
    </section>

    <footer class="page-foot">
      <span>查阅申请待补档工作流 · 数据由后端 /api/retrieval 持久化</span>
      <span v-if="busy" class="muted">正在办理：{{ busy }}…</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  retrievalApi,
  type BoardCase,
  type BoardResult,
  type RetrievalAttempt,
  type RetrievalClaim,
  type RetrievalCredential,
  type RetrievalDelivery,
  type RetrievalMaterial,
  type WorkflowResult,
} from '@/api/retrieval'

const board = ref<BoardResult | null>(null)
const loading = ref(false)
const busy = ref('')
const runningScenario = ref(false)
const notice = ref<{ kind: 'ok' | 'error'; text: string } | null>(null)
const logs = ref<string[]>([])
const cNote = ref('')
const cEvidence = ref('')

const canonicalCase = computed<BoardCase | null>(() =>
  board.value?.cases.find((c) => c.case_no === 'CR-LS-2026-1206-01') ?? board.value?.cases[0] ?? null,
)

const scenarioChecks = computed(() => {
  const c = canonicalCase.value
  if (!c) return []
  const nc = c.narrative_check
  return [
    {
      key: 'window',
      label: '可继续的窗口',
      ok: Boolean(nc.continuable_window),
      detail: nc.continuable_window
        ? `${nc.continuable_window.window_id} ${nc.continuable_window.window_name ?? ''}`
        : '暂无',
    },
    {
      key: 'b',
      label: '真实 B 送达（凭据仅一次答复）',
      ok: nc.b_real_delivery.delivered
        && nc.b_real_delivery.delivery_count === 1
        && nc.b_real_delivery.answer_count === 1
        && nc.b_real_delivery.credential_use_count === 1,
      detail: nc.b_real_delivery.delivery
        ? `${nc.b_real_delivery.delivery.send_no} @${nc.b_real_delivery.delivery.window_id}`
        : 'B 尚未送达',
    },
    {
      key: 'c',
      label: 'C 仍待核（不得写成不存在）',
      ok: nc.c_still_verifying.must_not_be_confirmed_missing,
      detail: `C 状态=${nc.c_still_verifying.status}`,
    },
  ]
})

function errText(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

function logLine(text: string) {
  const time = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  logs.value.unshift(`[${time}] ${text}`)
  if (logs.value.length > 80) logs.value = logs.value.slice(0, 80)
}

async function refresh() {
  loading.value = true
  try {
    board.value = await retrievalApi.board()
  } catch (error) {
    notice.value = { kind: 'error', text: errText(error, '待补档列表读取失败') }
  } finally {
    loading.value = false
  }
}

async function run(label: string, task: () => Promise<WorkflowResult>) {
  if (busy.value || runningScenario.value) return
  busy.value = label
  notice.value = null
  try {
    const result = await task()
    const message = result.message || `${label}完成`
    notice.value = { kind: 'ok', text: message }
    logLine(`${label}：${message}`)
    await refresh()
  } catch (error) {
    const text = errText(error, `${label}失败`)
    notice.value = { kind: 'error', text }
    logLine(`${label}失败：${text}`)
  } finally {
    busy.value = ''
  }
}

async function resetAll() {
  if (busy.value || runningScenario.value) return
  busy.value = '重置场景'
  try {
    const result = await retrievalApi.resetScenario()
    notice.value = { kind: 'ok', text: result.message }
    logLine(`重置场景：${result.message}`)
    cNote.value = ''
    cEvidence.value = ''
    await refresh()
  } catch (error) {
    notice.value = { kind: 'error', text: errText(error, '场景重置失败') }
  } finally {
    busy.value = ''
  }
}

function matOf(c: BoardCase, code: string): RetrievalMaterial | undefined {
  return c.materials.find((m) => m.code === code)
}

function bCredentialCode(c: BoardCase): string | undefined {
  const m = matOf(c, 'B')
  if (m?.credential_code) return String(m.credential_code)
  const unused = [...c.credentials].reverse().find((cr) => cr.material_code === 'B' && !cr.used)
  if (unused) return unused.code
  return c.credentials.find((cr) => cr.material_code === 'B')?.code
}

async function querySend(c: BoardCase, sendNo: string) {
  await run(`回查发送号 ${sendNo}`, () => retrievalApi.verifySendNumber(sendNo))
}

async function supplementB(c: BoardCase) {
  const archiveId = Number(matOf(c, 'B')?.supplement_archive_id ?? 9)
  await run('档案员递交 B 正式补档（回传凭据）', () =>
    retrievalApi.supplementArchive(archiveId, { case_id: c.id, material_code: 'B', signer: '钱档案' }))
}

async function resendB(c: BoardCase) {
  await run('发送前核查（旧窗 W01）', async () => {
    const result = await retrievalApi.resendCheck(c.id, 'B', 'W01')
    return { ...result, message: result.recommendation as string }
  })
}

async function deliverB(c: BoardCase, windowId: 'W01' | 'W02') {
  await run(`${windowId} 尝试交付 B`, () =>
    retrievalApi.deliver(c.id, 'B', {
      window_id: windowId,
      credential_code: bCredentialCode(c),
      operator: windowId === 'W01' ? '周受理' : '吴接班',
    }))
}

async function checkC(c: BoardCase, confirmedMissing: boolean) {
  if (confirmedMissing) {
    await run('登记 C 已证实不存在（需证据）', () =>
      retrievalApi.recordCheck(c.id, 'C', {
        result: '已证实不存在',
        note: '通过办理台提交缺失结论',
        evidence: cEvidence.value.trim(),
        operator: '郑档案',
      }))
    return
  }
  await run('登记 C 继续核对', () =>
    retrievalApi.recordCheck(c.id, 'C', {
      result: '继续核对',
      note: cNote.value.trim() || '继续按原申请核对 C，尚未查清',
      operator: '郑档案',
    }))
}

function claimsOf(c: BoardCase, windowId: string): RetrievalClaim[] {
  return c.claims.filter((cl) => cl.window_id === windowId)
}

function answersOf(credCode: string) {
  return board.value?.cases.flatMap((c) => c.answers.filter((an) => an.credential_code === credCode)) ?? []
}

function deliveryOfAttempt(c: BoardCase, attempt: RetrievalAttempt): RetrievalDelivery | undefined {
  if (attempt.delivery_id == null) return undefined
  return c.deliveries.find((d) => d.id === attempt.delivery_id)
}

function badgeClass(status: unknown): string {
  const s = String(status ?? '')
  if (['已交付', '已办结', '已补档', '已签收', '已受理答复', 'delivered', '已核实不存在'].includes(s)) {
    return s === '已核实不存在' ? 'badge-red' : 'badge-green'
  }
  if (['reconciled', '重复领取·回执已核实', '重复尝试·核实原回执'].includes(s)) return 'badge-teal'
  if (['interrupted', '响应中断', 'blocked', '缺少补档凭据'].includes(s)) return 'badge-orange'
  if (['待补档', '待核', '待整编', '整编中', '已签可领取', '核对中', 'open', '响应中', '办理中', '待申请'].includes(s)) {
    return 'badge-amber'
  }
  return 'badge-blue'
}

/** 一键按叙事顺序在浏览器内走完整个 A/B/C 场景，便于演示与自动化核验。 */
async function runScenario() {
  if (runningScenario.value || busy.value) return
  runningScenario.value = true
  notice.value = null
  logs.value = []
  const step = async (label: string, task: () => Promise<WorkflowResult>) => {
    try {
      const result = await task()
      logLine(`${label}：${result.message || '完成'}`)
    } catch (error) {
      const text = errText(error, '步骤失败')
      logLine(`${label}失败：${text}`)
      throw error
    }
  }
  try {
    const reset = await retrievalApi.resetScenario()
    logLine(`重置场景：${reset.message}`)
    await refresh()
    const caseId = canonicalCase.value?.id ?? 1
    await step('旧窗 W01 预受理 B', () => retrievalApi.preaccept(caseId, 'B', { window_id: 'W01', operator: '周受理' }))
    await step('接班窗 W02 再次领取', () => retrievalApi.addClaim(caseId, 'B', { window_id: 'W02', kind: '再次领取', operator: '吴接班' }))
    await step('发送前核查', async () => {
      const r = await retrievalApi.resendCheck(caseId, 'B', 'W01')
      return { ...r, message: r.recommendation as string }
    })
    const supp = await retrievalApi.supplementArchive(9, { case_id: caseId, material_code: 'B', signer: '钱档案' })
    logLine(`档案递交正式补档：${supp.message}`)
    const credCode = (supp.credential as RetrievalCredential | undefined)?.code
    await step('W01 首次尝试交付 B（真实送达）', () =>
      retrievalApi.deliver(caseId, 'B', { window_id: 'W01', credential_code: credCode, operator: '周受理' }))
    await step('W02 同一凭据再次尝试交付 B（对账核实回执）', () =>
      retrievalApi.deliver(caseId, 'B', { window_id: 'W02', credential_code: credCode, operator: '吴接班' }))
    await step('核实 B 原回执', () => retrievalApi.verifyReceipt(caseId, 'B'))
    await step('回查 A 原发送号', () => retrievalApi.verifySendNumber('SF-LS-20261118-A01'))
    await step('办结已有材料 A', () => retrievalApi.completeMaterial(caseId, 'A', { note: 'A 已交付，先行办结' }))
    await step('C 继续核对（保持待核）', () =>
      retrievalApi.recordCheck(caseId, 'C', { result: '继续核对', note: '继续比对王家坝 2016 年测流簿，仍未查清', operator: '郑档案' }))
    await refresh()
    const checks = scenarioChecks.value
    const allOk = checks.every((item) => item.ok)
    notice.value = {
      kind: allOk ? 'ok' : 'error',
      text: allOk
        ? '叙事场景演练完成：可继续窗口 W02、B 唯一真实送达且凭据仅一次答复、C 仍待核。'
        : '场景演练完成，但终检清单存在未通过项，请查看下方清单。',
    }
  } catch (error) {
    notice.value = { kind: 'error', text: `场景演练中断：${errText(error, '未知错误')}` }
    await refresh()
  } finally {
    runningScenario.value = false
  }
}

onMounted(refresh)
</script>

<style scoped>
.retrieval-page { max-width: 1280px; }
.notice { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 8px 0 12px; border: 1px solid var(--border); background: #fff; }
.notice-ok { border-color: #86efac; background: #f0fdf4; color: #166534; }
.notice-error { border-color: #fca5a5; background: #fef2f2; color: #991b1b; }
.check-strip { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; }
.check-item { flex: 1; min-width: 240px; display: flex; gap: 10px; align-items: center; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.check-item.check-ok { border-color: #86efac; background: #f0fdf4; }
.check-item.check-bad { border-color: #fca5a5; background: #fef2f2; }
.check-icon { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; font-weight: 700; color: #fff; background: #16a34a; flex-shrink: 0; }
.check-bad .check-icon { background: #dc2626; }
.check-item strong { display: block; font-size: 13px; }
.check-item small { color: var(--muted); font-size: 12px; word-break: break-all; }
.case-card { background: transparent; border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 18px; background: #fff; }
.case-head h3 { margin: 0 0 6px; font-size: 16px; }
.case-meta { margin: 0 0 4px; font-size: 13px; color: #334155; }
.continue-line { margin: 4px 0 0; font-size: 13px; color: #1d4ed8; }
.muted { color: var(--muted); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.cell-note { color: var(--muted); font-size: 11px; margin-top: 2px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; line-height: 1.6; white-space: nowrap; border: 1px solid transparent; }
.badge-green { background: #dcfce7; color: #166534; border-color: #86efac; }
.badge-amber { background: #fef3c7; color: #92400e; border-color: #fde68a; }
.badge-blue { background: #dbeafe; color: #1e40af; border-color: #93c5fd; }
.badge-teal { background: #ccfbf1; color: #115e59; border-color: #5eead4; }
.badge-orange { background: #ffedd5; color: #9a3412; border-color: #fdba74; }
.badge-red { background: #fee2e2; color: #991b1b; border-color: #fca5a5; }
.material-table td { vertical-align: top; }
.row-actions.wrap { flex-wrap: wrap; gap: 8px 10px; max-width: 360px; }
.check-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin: 12px 0; padding: 12px; background: #f8fafc; border: 1px dashed var(--border); border-radius: 8px; }
.check-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); flex: 1; min-width: 220px; }
.check-form input { padding: 7px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
.check-form .evidence-field { flex: 1.2; }
.btn.danger { border-color: #fca5a5; color: #b91c1c; background: #fff; }
.guard-hint { font-size: 12px; color: #92400e; align-self: center; }
.panel-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; }
.sub-panel { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; background: #fcfcfd; min-width: 0; }
.sub-panel h4 { margin: 0 0 8px; font-size: 13px; }
.data-table.compact th, .data-table.compact td { padding: 6px 8px; font-size: 12px; }
.claim-line { margin-bottom: 2px; }
.timeline-panel { max-height: 320px; overflow-y: auto; }
.timeline-list { list-style: none; margin: 0; padding: 0; }
.timeline-list li { display: flex; gap: 8px; align-items: baseline; padding: 6px 0; border-bottom: 1px solid #f0f2f5; font-size: 12px; }
.timeline-at { color: var(--muted); flex-shrink: 0; width: 132px; }
.timeline-text { color: #334155; }
.log-panel { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; margin-bottom: 14px; }
.log-panel h4 { margin: 0 0 8px; font-size: 13px; }
.log-list { margin: 0; padding-left: 0; list-style: none; max-height: 180px; overflow-y: auto; }
.log-list li { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #334155; padding: 2px 0; border-bottom: 1px dashed #eef2f7; }
@media (max-width: 1100px) { .panel-grid { grid-template-columns: 1fr; } }
</style>
