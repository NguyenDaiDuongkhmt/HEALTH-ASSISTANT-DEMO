import { useCallback, useEffect, useState } from 'react'
import { api, auth, RELATION_LABELS, type Patient, type SessionInfo } from './api'
import AuthView from './components/AuthView'
import CareView from './components/CareView'
import ChatView from './components/ChatView'
import EmailSetup from './components/EmailSetup'
import KnowledgeView from './components/KnowledgeView'
import LandingView from './components/LandingView'
import ProfileView from './components/ProfileView'
import ProfileWizard from './components/ProfileWizard'
import WhaleMark from './components/WhaleMark'

type Tab = 'chat' | 'care' | 'profile' | 'settings' | 'knowledge'

export default function App() {
  // undefined = đang kiểm tra token, null = chưa đăng nhập
  const [user, setUser] = useState<string | null | undefined>(auth.token() ? undefined : null)

  // Chưa đăng nhập: trang giới thiệu, hoặc #dang-nhap / #dang-ky. Dùng hash để nút Quay lại của trình duyệt hoạt động
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const update = () => setHash(window.location.hash)
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])

  const loggedIn = (username: string) => {
    window.history.replaceState(null, '', window.location.pathname)
    setHash('')
    setUser(username)
  }

  useEffect(() => {
    // Phiên đăng nhập hết hạn: đưa thẳng tới màn hình đăng nhập
    auth.onUnauthorized(() => {
      window.location.hash = '#dang-nhap'
      setUser(null)
    })
    if (auth.token()) api.me().then((u) => setUser(u.username)).catch(() => setUser(null))
  }, [])

  if (user === undefined) return <div className="auth-page"><span className="spinner" /></div>
  if (user === null) {
    if (hash === '#dang-nhap') return <AuthView key="login" initialMode="login" onLoggedIn={loggedIn} />
    if (hash === '#dang-ky') return <AuthView key="register" initialMode="register" onLoggedIn={loggedIn} />
    return <LandingView />
  }
  // key: đổi tài khoản thì dựng lại toàn bộ giao diện, không lẫn dữ liệu người trước
  return <MainApp key={user} username={user} onLogout={() => setUser(null)} />
}

function initials(name: string) {
  const words = name.trim().split(/\s+/)
  return (words.length > 1 ? words[words.length - 1] : words[0]).slice(0, 1).toUpperCase()
}

function MainApp({ username, onLogout }: { username: string; onLogout: () => void }) {
  // Mục Kho tri thức: chỉ quản trị viên (ADMIN_USERNAME ở backend) thấy, và chỉ khi backend bật kho tài liệu
  const [showKnowledge, setShowKnowledge] = useState(false)
  useEffect(() => {
    api.me().then((u) => setShowKnowledge(u.is_admin && u.knowledge_base)).catch(() => setShowKnowledge(false))
  }, [])

  // Hỏi email nhận nhắc lịch ngay sau khi đăng ký / đăng nhập (một lần; bấm "Để sau" thì thôi)
  const emailAskedKey = `health-assistant-email-asked:${username}`
  const [hasEmail, setHasEmail] = useState<boolean | null>(null)
  const [askEmail, setAskEmail] = useState(false)
  useEffect(() => {
    api.notifications().then((n) => {
      setHasEmail(!!n.email)
      if (!n.email && !localStorage.getItem(emailAskedKey)) setAskEmail(true)
    }).catch(() => setHasEmail(null))
  }, [emailAskedKey])
  const finishEmailStep = () => {
    localStorage.setItem(emailAskedKey, '1')
    setAskEmail(false)
  }

  const activeKey = `health-assistant-patient:${username}`
  const [tab, setTab] = useState<Tab>('chat')
  const [patients, setPatients] = useState<Patient[] | null>(null)
  const [activeId, setActiveId] = useState<string | null>(() => localStorage.getItem(activeKey))
  const [creating, setCreating] = useState(false)
  // Người dùng bấm X khi chưa có hồ sơ nào: không tự mở lại các câu hỏi
  const [wizardDismissed, setWizardDismissed] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)

  const active = patients?.find((p) => p.id === activeId) ?? patients?.[0] ?? null

  useEffect(() => {
    api.patients().then(setPatients).catch(() => setPatients([]))
  }, [])

  useEffect(() => {
    if (active) localStorage.setItem(activeKey, active.id)
  }, [active, activeKey])

  const refresh = useCallback(() => {
    if (active) api.sessions(active.id).then(setSessions).catch(() => {})
    else setSessions([])
  }, [active])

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

  const switchTo = (id: string) => {
    setActiveId(id)
    setPickerOpen(false)
    open(null)
  }

  const remove = async (id: string) => {
    if (!confirm('Xoá cuộc trò chuyện này?')) return
    await api.deleteSession(id)
    if (id === sessionId) setSessionId(null)
    refresh()
  }

  const created = (p: Patient) => {
    setPatients((list) => [...(list ?? []), p])
    setCreating(false)
    switchTo(p.id)
  }

  const deleted = () => {
    const rest = (patients ?? []).filter((p) => p.id !== active?.id)
    setPatients(rest)
    setActiveId(rest[0]?.id ?? null)
    open(null)
  }

  if (patients === null) return <div className="auth-page"><span className="spinner" /></div>
  if (askEmail) {
    return <EmailSetup mode="onboarding" username={username} onDone={finishEmailStep} onChanged={(n) => setHasEmail(!!n.email)} />
  }
  // Chưa có hồ sơ nào, hoặc đang tạo hồ sơ mới: hiện các câu hỏi tạo hồ sơ
  if (creating || (!active && !wizardDismissed)) {
    const close = () => {
      setCreating(false)
      setWizardDismissed(true)
    }
    return <ProfileWizard first={!active} onClose={close} onCreated={created} />
  }
  if (!active) {
    return (
      <div className="auth-page">
        <div className="empty-profiles">
          <span className="logo big"><WhaleMark /></span>
          <h2>Bạn chưa có hồ sơ nào</h2>
          <p>Tạo một hồ sơ cho bản thân hoặc người thân để bắt đầu hỏi đáp về sức khoẻ.</p>
          <button className="primary big" onClick={() => setCreating(true)}>
            + Tạo hồ sơ
          </button>
          <button className="link-button" onClick={logout}>
            Đăng xuất ({username})
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className={`app ${menuOpen ? 'menu-open' : ''}`}>
      <aside className="sidebar">
        <div className="brand">
          <span className="logo"><WhaleMark /></span>
          <b>OCEAN</b>
        </div>

        <div className="patient-picker">
          <button className="patient-current" onClick={() => setPickerOpen((v) => !v)} aria-expanded={pickerOpen}>
            <span className="patient-avatar">{initials(active.name)}</span>
            <span className="patient-info">
              <b>{active.name}</b>
              <small>{RELATION_LABELS[active.relation]}</small>
            </span>
            <span className="caret-down">▾</span>
          </button>
          {pickerOpen && (
            <>
              <div className="picker-backdrop" onClick={() => setPickerOpen(false)} />
              <ul className="patient-menu">
                {patients.map((p) => (
                  <li key={p.id}>
                    <button className={p.id === active.id ? 'active' : ''} onClick={() => switchTo(p.id)}>
                      <span className="patient-avatar small">{initials(p.name)}</span>
                      <span className="patient-info">
                        <b>{p.name}</b>
                        <small>{RELATION_LABELS[p.relation]}</small>
                      </span>
                      {p.id === active.id && <span className="check">✓</span>}
                    </button>
                  </li>
                ))}
                <li>
                  <button className="add-patient" onClick={() => { setPickerOpen(false); setMenuOpen(false); setCreating(true) }}>
                    + Tạo hồ sơ mới
                  </button>
                </li>
              </ul>
            </>
          )}
        </div>

        <button className="new-chat" onClick={() => open(null)}>
          + Cuộc trò chuyện mới
        </button>
        <nav>
          <button className={tab === 'chat' ? 'active' : ''} onClick={() => { setTab('chat'); setMenuOpen(false) }}>
            Trò chuyện
          </button>
          <button className={tab === 'care' ? 'active' : ''} onClick={() => { setTab('care'); setMenuOpen(false) }}>
            Sổ khám bệnh
          </button>
          <button className={tab === 'profile' ? 'active' : ''} onClick={() => { setTab('profile'); setMenuOpen(false) }}>
            Thông tin hồ sơ
          </button>
          <button className={tab === 'settings' ? 'active' : ''} onClick={() => { setTab('settings'); setMenuOpen(false) }}>
            Nhắc lịch & email
          </button>
          {showKnowledge && (
            <button className={tab === 'knowledge' ? 'active' : ''} onClick={() => { setTab('knowledge'); setMenuOpen(false) }}>
              Kho tri thức <span className="admin-badge">Quản trị</span>
            </button>
          )}
        </nav>
        <div className="history-title">Lịch sử của {active.name}</div>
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
        {/* Giữ ChatView luôn được mount để câu trả lời đang stream không bị gián đoạn khi chuyển tab.
            key: đổi hồ sơ thì bắt đầu khung chat mới */}
        <div className="view" style={{ display: tab === 'chat' ? 'flex' : 'none' }}>
          <ChatView
            key={active.id}
            patient={active}
            sessionId={sessionId}
            onSessionChange={(id) => setSessionId(id)}
            onTurnFinished={refresh}
          />
        </div>
        {tab === 'profile' && (
          <ProfileView
            key={active.id}
            patient={active}
            onChanged={(p) => setPatients((list) => (list ?? []).map((x) => (x.id === p.id ? p : x)))}
            onDeleted={deleted}
          />
        )}
        {tab === 'care' && (
          <CareView key={active.id} patient={active} hasEmail={hasEmail} onOpenSettings={() => setTab('settings')} />
        )}
        {tab === 'settings' && (
          <EmailSetup mode="settings" username={username} onChanged={(n) => setHasEmail(!!n.email)} />
        )}
        {tab === 'knowledge' && showKnowledge && <KnowledgeView />}
      </main>
    </div>
  )
}
