import { useCallback, useEffect, useState } from 'react'
import { api, type SessionInfo } from './api'
import ChatView from './components/ChatView'
import KnowledgeView from './components/KnowledgeView'
import ProfileView from './components/ProfileView'

type Tab = 'chat' | 'profile' | 'knowledge'

export default function App() {
  const [tab, setTab] = useState<Tab>('chat')
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [model, setModel] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)

  const refresh = useCallback(() => {
    api.sessions().then(setSessions).catch(() => {})
  }, [])

  useEffect(() => {
    refresh()
    api.health().then((h) => setModel(h.model)).catch(() => setModel(''))
  }, [refresh])

  const open = (id: string | null) => {
    setSessionId(id)
    setTab('chat')
    setMenuOpen(false)
  }

  const remove = async (id: string) => {
    if (!confirm('Xoá cuộc trò chuyện này?')) return
    await api.deleteSession(id)
    if (id === sessionId) setSessionId(null)
    refresh()
  }

  return (
    <div className={`app ${menuOpen ? 'menu-open' : ''}`}>
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">✚</span>
          <div>
            <b>Trợ lý Sức khoẻ</b>
            <small>{model ? `Claude · ${model}` : 'Đang kết nối…'}</small>
          </div>
        </div>
        <button className="new-chat" onClick={() => open(null)}>
          + Cuộc trò chuyện mới
        </button>
        <nav>
          <button className={tab === 'chat' ? 'active' : ''} onClick={() => setTab('chat')}>
            💬 Trò chuyện
          </button>
          <button className={tab === 'profile' ? 'active' : ''} onClick={() => { setTab('profile'); setMenuOpen(false) }}>
            🩺 Hồ sơ sức khoẻ
          </button>
          <button className={tab === 'knowledge' ? 'active' : ''} onClick={() => { setTab('knowledge'); setMenuOpen(false) }}>
            📚 Kho tri thức
          </button>
        </nav>
        <div className="history-title">Lịch sử</div>
        <ul className="history">
          {sessions.map((s) => (
            <li key={s.id} className={s.id === sessionId && tab === 'chat' ? 'active' : ''}>
              <button onClick={() => open(s.id)} title={s.title}>
                {s.title}
              </button>
              <button className="del" onClick={() => remove(s.id)} aria-label="Xoá">
                ×
              </button>
            </li>
          ))}
          {sessions.length === 0 && <li className="empty">Chưa có cuộc trò chuyện</li>}
        </ul>
      </aside>

      <main>
        <button className="menu-btn" onClick={() => setMenuOpen((v) => !v)} aria-label="Mở menu">
          ☰
        </button>
        {/* Giữ ChatView luôn được mount để câu trả lời đang stream không bị gián đoạn khi chuyển tab */}
        <div className="view" style={{ display: tab === 'chat' ? 'flex' : 'none' }}>
          <ChatView sessionId={sessionId} onSessionChange={(id) => setSessionId(id)} onTurnFinished={refresh} />
        </div>
        {tab === 'profile' && <ProfileView />}
        {tab === 'knowledge' && <KnowledgeView />}
      </main>
    </div>
  )
}
