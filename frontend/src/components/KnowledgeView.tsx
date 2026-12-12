import { useEffect, useState } from 'react'
import { api } from '../api'

type Docs = Awaited<ReturnType<typeof api.documents>>
type Hits = Awaited<ReturnType<typeof api.search>>

const MODES = [
  { id: 'hybrid', label: 'Hybrid (RRF)' },
  { id: 'dense', label: 'Vector' },
  { id: 'sparse', label: 'BM25' },
]

export default function KnowledgeView() {
  const [docs, setDocs] = useState<Docs | null>(null)
  const [query, setQuery] = useState('dấu hiệu cảnh báo sốt xuất huyết')
  const [mode, setMode] = useState('hybrid')
  const [hits, setHits] = useState<Hits>([])
  const [msg, setMsg] = useState('')
  const [uploading, setUploading] = useState(false)

  const load = () => api.documents().then(setDocs)
  useEffect(() => {
    load()
  }, [])

  const search = async () => {
    if (query.trim()) setHits(await api.search(query, mode, 5))
  }

  const upload = async (file: File | undefined) => {
    if (!file) return
    setUploading(true)
    try {
      const r = await api.upload(file)
      setMsg(`Đã thêm "${r.doc_id}" (${r.chunks} đoạn).`)
      await load()
    } catch (e) {
      setMsg(`Lỗi: ${(e as Error).message}`)
    } finally {
      setUploading(false)
    }
  }

  const remove = async (docId: string) => {
    if (!confirm(`Xoá tài liệu "${docId}" khỏi kho tri thức?`)) return
    await api.deleteDocument(docId)
    await load()
  }

  return (
    <div className="page">
      <h2>Kho tri thức (RAG)</h2>
      <p className="muted">
        Tài liệu được chia đoạn, lập chỉ mục vector trong Qdrant và chỉ mục từ khoá BM25. Khi trả lời, trợ lý tìm kiếm
        kết hợp hai cách (hybrid) rồi trích dẫn các đoạn liên quan.
        {docs && (
          <>
            {' '}
            Hiện có <b>{docs.documents.length}</b> tài liệu, <b>{docs.chunks}</b> đoạn; embedding: <code>{docs.embedder}</code>.
          </>
        )}
      </p>

      <section className="card">
        <h3>Thử truy xuất</h3>
        <div className="search-row">
          <input value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && search()} />
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            {MODES.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
          <button className="primary" onClick={search}>
            Tìm
          </button>
        </div>
        {hits.map((h, i) => (
          <div key={h.chunk_id} className="hit">
            <div className="hit-head">
              <span className="num">{i + 1}</span>
              <b>{h.title}</b> — {h.section}
              <span className="badges">
                <span title="Điểm RRF">RRF {h.score.toFixed(4)}</span>
                <span>vector #{h.dense_rank ?? '–'}</span>
                <span>BM25 #{h.sparse_rank ?? '–'}</span>
              </span>
            </div>
            <p>{h.text.length > 320 ? h.text.slice(0, 320) + '…' : h.text}</p>
          </div>
        ))}
      </section>

      <section className="card">
        <div className="card-head">
          <h3>Tài liệu</h3>
          <label className="upload">
            {uploading ? 'Đang xử lý…' : '+ Thêm tài liệu (.md, .txt, .pdf)'}
            <input type="file" accept=".md,.markdown,.txt,.pdf" hidden onChange={(e) => upload(e.target.files?.[0])} />
          </label>
        </div>
        {msg && <p className="ok">{msg}</p>}
        <table>
          <thead>
            <tr>
              <th>Tiêu đề</th>
              <th>Chuyên mục</th>
              <th>Số đoạn</th>
              <th>Nguồn</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {docs?.documents.map((d) => (
              <tr key={d.doc_id}>
                <td>{d.title}</td>
                <td>
                  <span className="tag">{d.category}</span>
                </td>
                <td>{d.chunks}</td>
                <td className="src">{d.source}</td>
                <td>
                  <button className="link" onClick={() => remove(d.doc_id)}>
                    Xoá
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  )
}
