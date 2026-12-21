import { useCallback, useEffect, useState } from 'react'
import { api, auth, type SessionInfo } from './api'
import AuthView from './components/AuthView'
import ChatView from './components/ChatView'
import KnowledgeView from './components/KnowledgeView'
import ProfileView from './components/ProfileView'

type Tab = 'chat' | 'profile' | 'knowledge'

export default function App() {
  // undefined = đang kiểm tra token, null = chưa đăng nhập
  const [user, setUser] = useState<string | null | undefined>(auth.token() ? undefined : null)

  useEffect(() => {
    auth.onUnauthorized(() => setUser(null))
    if (auth.token()) api.me().then((u) => setUser(u.username)).catch(() => setUser(null))
  }, [])

  if (user === undefined) return <div className="auth-page"><span className="spinner" /></div>
  if (user === null) return <AuthView onLoggedIn={setUser} />
  // key: đổi tài khoản thì dựng lại toàn bộ giao diện, không lẫn dữ liệu người trước
  return <MainApp key={user} username={user} onLogout={() => setUser(null)} />
}

function MainApp({ username, onLogout }: { username: string; onLogout: () => void }) {
  const [tab, setTab] = useState<Tab>('chat')
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)

  const refresh = useCallback(() => {
    api.sessions().then(setSessions).catch(() => {})
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  const logout = async () => {
    await api.logout().catch(() => {})
    auth.setToken(null)
    onLogout()
  }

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
          <b>Trợ lý Sức khoẻ</b>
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
        <div className="account">
          <span className="account-avatar">{username.slice(0, 1).toUpperCase()}</span>
          <span className="account-name" title={username}>{username}</span>
          <button onClick={logout}>Đăng xuất</button>
        </div>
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
