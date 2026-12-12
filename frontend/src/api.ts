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

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* bỏ qua */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.json() as Promise<T>
}

export async function streamChat(
  message: string,
  sessionId: string | null,
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, session_id: sessionId }),
    signal,
  })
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
  sessions: () => fetch('/api/sessions').then((r) => json<SessionInfo[]>(r)),
  session: (id: string) => fetch(`/api/sessions/${id}`).then((r) => json<{ id: string; title: string; turns: Turn[] }>(r)),
  deleteSession: (id: string) => fetch(`/api/sessions/${id}`, { method: 'DELETE' }).then((r) => json(r)),

  profile: () => fetch('/api/profile').then((r) => json<{ fields: Record<string, string>; values: Record<string, string> }>(r)),
  saveProfile: (values: Record<string, string>) =>
    fetch('/api/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ values }),
    }).then((r) => json<{ values: Record<string, string> }>(r)),
  clearProfile: () => fetch('/api/profile', { method: 'DELETE' }).then((r) => json(r)),

  documents: () =>
    fetch('/api/knowledge/documents').then((r) =>
      json<{ documents: { doc_id: string; title: string; category: string; source: string; chunks: number }[]; chunks: number; embedder: string }>(r),
    ),
  search: (query: string, mode: string, top_k = 5) =>
    fetch('/api/knowledge/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, mode, top_k }),
    }).then((r) => json<(Source & { chunk_id: string; category: string; dense_rank: number | null; sparse_rank: number | null })[]>(r)),
  upload: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return fetch('/api/knowledge/upload', { method: 'POST', body: fd }).then((r) => json<{ doc_id: string; chunks: number }>(r))
  },
  deleteDocument: (docId: string) => fetch(`/api/knowledge/documents/${docId}`, { method: 'DELETE' }).then((r) => json(r)),
  health: () => fetch('/api/health').then((r) => json<{ status: string; model: string; chunks: number }>(r)),
}
