// Lớp gọi API backend. Chat dùng Server-Sent Events qua fetch (POST) để nhận câu trả lời dạng stream.

export interface Source {
  uri: string
  doc_id: string
  title: string
  section: string
  text: string
  source: string
  score: number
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

export interface Turn {
  question: string
  answer: string
  sources: Source[]
  tools: ToolRecord[]
  alert: Alert | null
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
  | { type: 'done'; session_id: string; answer: string; sources: Source[]; usage: Record<string, number> }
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
  if (!res.ok || !res.body) throw new Error(`Máy chủ trả lỗi ${res.status}`)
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
  register: (username: string, password: string) =>
    fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    }).then((r) => json<{ token: string; username: string }>(r)),
  login: (username: string, password: string) =>
    fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    }).then((r) => json<{ token: string; username: string }>(r)),
  checkUsername: (username: string) =>
    fetch(`/api/auth/check-username?username=${encodeURIComponent(username)}`).then((r) => json<{ available: boolean }>(r)),
  me: () => authFetch('/api/auth/me').then((r) => json<{ username: string; is_admin: boolean }>(r)),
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
