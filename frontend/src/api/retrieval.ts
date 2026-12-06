/** 查阅申请待补档工作流接口封装：与后端 /api/retrieval 路由一一对应。 */
import { request } from './client'

export interface RetrievalWindow {
  id: string
  name: string
  role?: string
  operator?: string
  state?: string
}

export interface RetrievalMaterial {
  code: string
  name: string
  kind?: string
  status: string
  conclusion?: string | null
  conclusion_evidence?: string | null
  missing_confirmed?: boolean
  window_id?: string | null
  send_no?: string | null
  receipt_no?: string | null
  receipt_verified?: boolean
  delivered_at?: string | null
  credential_code?: string | null
  supplement_archive_id?: number | null
  note?: string
  [key: string]: unknown
}

export interface RetrievalClaim {
  id: number
  claim_no: string
  material_code: string
  window_id: string
  kind: string
  title?: string
  state: string
  signed_at?: string
  operator?: string
  note?: string
  [key: string]: unknown
}

export interface RetrievalAttempt {
  id: number
  attempt_no?: string
  material_code: string
  window_id: string
  status: string
  phase?: string
  created_at?: string
  updated_at?: string
  credential_code?: string | null
  delivery_id?: number | null
  note?: string
  [key: string]: unknown
}

export interface RetrievalDelivery {
  id: number
  delivery_no?: string
  material_code: string
  window_id: string
  send_no: string
  receipt_no: string
  delivered_at?: string
  receipt_verified?: boolean
  verified_at?: string | null
  credential_code?: string | null
  operator?: string
  message?: string
  [key: string]: unknown
}

export interface RetrievalCredential {
  code: string
  case_id?: number
  case_no?: string
  material_code: string
  source_archive_id?: number
  archive_project?: string
  signer?: string
  signed_at?: string
  issued_at?: string
  status: string
  used: boolean
  used_by_answer_id?: number | null
  used_by_delivery_id?: number | null
  [key: string]: unknown
}

export interface RetrievalAnswer {
  id?: number
  answer_no: string
  material_code: string
  window_id: string
  credential_code?: string | null
  delivery_id?: number
  created_at?: string
  status: string
}

export interface RetrievalEvent {
  at: string
  by: string
  type: string
  text: string
}

export interface ContinuableWindow {
  window_id: string
  window_name?: string
  operator?: string
  claim_no?: string
  material_code?: string
  reason: string
}

export interface NarrativeCheck {
  a_delivered_send_no?: string | null
  a_receipt_verified?: boolean
  b_real_delivery: {
    delivered: boolean
    delivery_count: number
    delivery: RetrievalDelivery | null
    answer_count: number
    credential_use_count: number
  }
  c_still_verifying: {
    code: string
    status: string
    conclusion: string | null
    missing_confirmed: boolean
    must_not_be_confirmed_missing: boolean
  }
  continuable_window: ContinuableWindow | null
}

export interface BoardCase {
  id: number
  case_no: string
  title: string
  applicant: string
  status: string
  created_at?: string
  remark?: string
  windows: RetrievalWindow[]
  materials: RetrievalMaterial[]
  pending_codes: string[]
  deliveries: RetrievalDelivery[]
  attempts: RetrievalAttempt[]
  credentials: RetrievalCredential[]
  answers: RetrievalAnswer[]
  claims: RetrievalClaim[]
  checks: Array<Record<string, unknown>>
  events: RetrievalEvent[]
  continuable_window: ContinuableWindow | null
  narrative_check: NarrativeCheck
}

export interface BoardResult {
  ok: boolean
  title: string
  generated_at: string
  total_cases: number
  pending_cases: number
  pending_materials: number
  real_b_deliveries: number
  c_still_verifying: string[]
  cases: BoardCase[]
}

export interface WorkflowResult {
  ok: boolean
  outcome?: string
  duplicated?: boolean
  message: string
  [key: string]: unknown
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const text = await response.text()
  const data = text ? (JSON.parse(text) as unknown) : {}
  if (!response.ok) {
    const detail = (data as { detail?: unknown })?.detail
    const message = typeof detail === 'string'
      ? detail
      : detail ? JSON.stringify(detail) : `接口返回 ${response.status}`
    throw new Error(message)
  }
  return data as T
}

function post<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  return api<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export const retrievalApi = {
  board(caseId?: number | string): Promise<BoardResult> {
    const query = caseId !== undefined && caseId !== '' ? `?case_id=${encodeURIComponent(String(caseId))}` : ''
    return api<BoardResult>(`/api/retrieval/pending${query}`)
  },
  root(): Promise<Record<string, unknown>> {
    return api('/api/retrieval')
  },
  resetScenario(): Promise<{ ok: boolean; message: string; case: BoardCase }> {
    return post('/api/retrieval/reset-scenario', {})
  },
  preaccept(caseId: number | string, code: string, body: Record<string, unknown> = {}) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/preaccept`, body)
  },
  addClaim(caseId: number | string, code: string, body: Record<string, unknown>) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/claims`, body)
  },
  resendCheck(caseId: number | string, code: string, windowId?: string) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/resend-check`, {
      window_id: windowId ?? null,
    })
  },
  deliver(caseId: number | string, code: string, body: Record<string, unknown>) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/deliver`, body)
  },
  verifyReceipt(caseId: number | string, code: string, body: Record<string, unknown> = {}) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/verify-receipt`, body)
  },
  recordCheck(caseId: number | string, code: string, body: Record<string, unknown>) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/check`, body)
  },
  completeMaterial(caseId: number | string, code: string, body: Record<string, unknown> = {}) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/materials/${code}/complete`, body)
  },
  supplementArchive(archiveId: number | string, body: Record<string, unknown>) {
    return post<WorkflowResult>(`/api/hydrology_archive/${archiveId}/supplement-return`, body)
  },
  verifySendNumber(sendNo: string) {
    return api<WorkflowResult>(`/api/retrieval/send-numbers/${encodeURIComponent(sendNo)}/verify`)
  },
  dispatch(caseId: number | string, action: string, params: Record<string, unknown> = {}) {
    return post<WorkflowResult>(`/api/retrieval/cases/${caseId}/actions`, { action, params })
  },
}
