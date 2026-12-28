// Lớp gọi API backend. Chat dùng Server-Sent Events qua fetch (POST) để nhận câu trả lời dạng stream.

export interface Source {
  uri: string
  doc_id: string
  title: string
  section: string
  text: string
  source: string
  score: number
  url?: string // chỉ có với nguồn lấy từ web
}

export interface ToolRecord {
  name: string
  input: Record<string, unknown>
  summary: string
  is_error: boolean
}

export interface Alert {
  level: 'emergency' | 'crisis'
  title: string
  message: string
  matched: string[]
}

// Kết quả bước tự kiểm tra: từng ý trong câu trả lời có khớp với tài liệu không
export interface CheckedClaim {
  claim: string
  verdict: 'supported' | 'stated_outside' | 'not_found' | 'contradicted'
  reason: string
  source: string
}

export interface AnswerCheck {
  claims: CheckedClaim[]
  revised: boolean
  fixed: CheckedClaim[] // các ý sai của bản đầu, đã được sửa
}

export interface Turn {
  question: string
  answer: string
  sources: Source[]
  tools: ToolRecord[]
  alert: Alert | null
  check?: AnswerCheck | null // tin nhắn cũ không có
}

export type Relation = 'self' | 'child' | 'parent' | 'spouse' | 'grandparent' | 'sibling' | 'other'

export interface Patient {
  id: string
  name: string
  relation: Relation
  created_at: number
}

export const RELATION_LABELS: Record<Relation, string> = {
  self: 'Bản thân',
  child: 'Con',
  parent: 'Bố/Mẹ',
  spouse: 'Vợ/Chồng',
  grandparent: 'Ông/Bà',
  sibling: 'Anh/Chị/Em',
  other: 'Người thân khác',
}

export type Meal = '' | 'Trước ăn' | 'Sau ăn' | 'Trong bữa ăn'

export interface Medication {
  id?: string
  name: string
  dose: string
  times: string[] // "HH:MM"
  meal: Meal
  start_date: string // YYYY-MM-DD, rỗng = ngày khám
  days: number // 0 = không ghi số ngày
  note: string
  end_date?: string
}

export interface Visit {
  id?: string
  visit_date: string
  place: string
  reason: string
  notes: string
  followup_date: string
  followup_time: string
  medications: Medication[]
}

export interface VisitDraft extends Visit {
  questions: string[]
}

export interface NotifySettings {
  email: string
  pending_email: string
  resend_after: number // số giây phải đợi trước khi gửi lại mã OTP
  notify_meds: boolean
  notify_followups: boolean
  mail_configured: boolean
  timezone: string
}

export interface SessionInfo {
  id: string
  title: string
  updated_at: number
}

export type ChatEvent =
  | { type: 'session'; session_id: string }
  | { type: 'status'; message: string }
  | { type: 'alert' } & Alert
  | { type: 'text'; delta: string }
  | { type: 'tool_start'; id: string; name: string }
  | ({ type: 'tool_end'; id: string; retrieved: { title: string; section: string; score: number }[] } & ToolRecord)
  | { type: 'sources'; sources: Source[] }
  | { type: 'checking'; answer: string; sources: Source[] }
  | {
      type: 'done'
      session_id: string
      answer: string
      sources: Source[]
      check: AnswerCheck | null
      usage: Record<string, number>
    }
  | { type: 'error'; message: string }

// ---------------------------------------------------------------- đăng nhập
// Token đăng nhập (chuỗi ngẫu nhiên do backend cấp) được giữ trong localStorage và gửi kèm
// mọi request qua header Authorization. Mật khẩu không bao giờ được lưu ở trình duyệt.
const TOKEN_KEY = 'health-assistant-token'
let onUnauthorized: () => void = () => {}

export const auth = {
  token: () => localStorage.getItem(TOKEN_KEY),
  setToken: (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)),
  onUnauthorized: (fn: () => void) => {
    onUnauthorized = fn
  },
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = auth.token()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  return fetch(url, { ...init, headers }).then((res) => {
    if (res.status === 401 && token) {
      auth.setToken(null)
      onUnauthorized()
    }
    return res
  })
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* bỏ qua */
    }
    // Lỗi kiểm tra dữ liệu của FastAPI: [{msg: "Value error, Ngày tái khám phải sau ngày khám", ...}]
    if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') {
      detail = detail[0].msg.replace(/^Value error, /, '')
    }
    throw new ApiError(res.status, typeof detail === 'string' ? detail : 'Dữ liệu nhập chưa hợp lệ')
  }
  return res.json() as Promise<T>
}

export async function streamChat(
  message: string,
  patientId: string,
  sessionId: string | null,
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await authFetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, patient_id: patientId, session_id: sessionId }),
    signal,
  })
  if (res.status === 401) throw new ApiError(401, 'Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.')
  if (!res.ok) {
    let detail = `Máy chủ trả lỗi ${res.status}`
    try {
      const d = (await res.json()).detail
      if (typeof d === 'string') detail = d
    } catch {
      /* bỏ qua */
    }
    throw new ApiError(res.status, detail)
  }
  if (!res.body) throw new Error('Máy chủ không trả dữ liệu')
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      const data = raw
        .split('\n')
        .filter((l) => l.startsWith('data: '))
        .map((l) => l.slice(6))
        .join('\n')
      if (data) onEvent(JSON.parse(data) as ChatEvent)
    }
  }
}

export const api = {
  register: (username: string, password: string, invite_code = '') =>
    fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password, invite_code }),
    }).then((r) => json<{ token: string; username: string }>(r)),
  authConfig: () => fetch('/api/auth/config').then((r) => json<{ invite_required: boolean }>(r)),
  login: (username: string, password: string) =>
    fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    }).then((r) => json<{ token: string; username: string }>(r)),
  checkUsername: (username: string) =>
    fetch(`/api/auth/check-username?username=${encodeURIComponent(username)}`).then((r) => json<{ available: boolean }>(r)),
  me: () => authFetch('/api/auth/me').then((r) => json<{ username: string; is_admin: boolean; knowledge_base: boolean }>(r)),
  logout: () => authFetch('/api/auth/logout', { method: 'POST' }).then((r) => json(r)),

  patients: () => authFetch('/api/patients').then((r) => json<{ patients: Patient[] }>(r)).then((r) => r.patients),
  createPatient: (name: string, relation: Relation, values: Record<string, string>) =>
    authFetch('/api/patients', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, relation, values }),
    }).then((r) => json<Patient>(r)),
  updatePatient: (id: string, changes: { name?: string; relation?: Relation }) =>
    authFetch(`/api/patients/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(changes),
    }).then((r) => json<Patient>(r)),
  deletePatient: (id: string) => authFetch(`/api/patients/${id}`, { method: 'DELETE' }).then((r) => json(r)),

  sessions: (patientId: string) =>
    authFetch(`/api/sessions?patient_id=${encodeURIComponent(patientId)}`).then((r) => json<SessionInfo[]>(r)),
  session: (id: string) => authFetch(`/api/sessions/${id}`).then((r) => json<{ id: string; title: string; turns: Turn[] }>(r)),
  deleteSession: (id: string) => authFetch(`/api/sessions/${id}`, { method: 'DELETE' }).then((r) => json(r)),

  profile: (patientId: string) => authFetch(`/api/patients/${patientId}/profile`).then((r) => json<{ fields: Record<string, string>; values: Record<string, string> }>(r)),
  saveProfile: (patientId: string, values: Record<string, string>) =>
    authFetch(`/api/patients/${patientId}/profile`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ values }),
    }).then((r) => json<{ values: Record<string, string> }>(r)),
  clearProfile: (patientId: string) => authFetch(`/api/patients/${patientId}/profile`, { method: 'DELETE' }).then((r) => json(r)),

  visits: (patientId: string) =>
    authFetch(`/api/patients/${patientId}/visits`).then((r) => json<{ today: string; visits: Visit[] }>(r)),
  addVisit: (patientId: string, visit: Visit) =>
    authFetch(`/api/patients/${patientId}/visits`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(visit),
    }).then((r) => json<Visit>(r)),
  updateVisit: (id: string, visit: Visit) =>
    authFetch(`/api/visits/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(visit),
    }).then((r) => json<Visit>(r)),
  deleteVisit: (id: string) => authFetch(`/api/visits/${id}`, { method: 'DELETE' }).then((r) => json(r)),
  parseVisit: (patientId: string, text: string) =>
    authFetch(`/api/patients/${patientId}/visits/parse`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }).then((r) => json<{ draft: VisitDraft }>(r)).then((r) => r.draft),

  notifications: () => authFetch('/api/account/notifications').then((r) => json<NotifySettings>(r)),
  setNotifications: (notify_meds: boolean, notify_followups: boolean) =>
    authFetch('/api/account/notifications', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ notify_meds, notify_followups }),
    }).then((r) => json<NotifySettings>(r)),
  sendEmailCode: (email: string) =>
    authFetch('/api/account/email', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    }).then((r) => json<NotifySettings>(r)),
  verifyEmail: (code: string) =>
    authFetch('/api/account/email/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    }).then((r) => json<NotifySettings>(r)),
  removeEmail: () => authFetch('/api/account/email', { method: 'DELETE' }).then((r) => json<NotifySettings>(r)),
  testEmail: () => authFetch('/api/account/notifications/test', { method: 'POST' }).then((r) => json<{ ok: boolean; mail_configured: boolean }>(r)),

  documents: () =>
    authFetch('/api/knowledge/documents').then((r) =>
      json<{ documents: { doc_id: string; title: string; category: string; source: string; chunks: number }[]; chunks: number; embedder: string }>(r),
    ),
  search: (query: string, mode: string, top_k = 5) =>
    authFetch('/api/knowledge/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, mode, top_k }),
    }).then((r) => json<(Source & { chunk_id: string; category: string; dense_rank: number | null; sparse_rank: number | null })[]>(r)),
  upload: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return authFetch('/api/knowledge/upload', { method: 'POST', body: fd }).then((r) => json<{ doc_id: string; chunks: number }>(r))
  },
  deleteDocument: (docId: string) => authFetch(`/api/knowledge/documents/${docId}`, { method: 'DELETE' }).then((r) => json(r)),
  health: () => fetch('/api/health').then((r) => json<{ status: string; model: string; chunks: number }>(r)),
}
