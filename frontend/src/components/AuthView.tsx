import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, auth } from '../api'
import WhaleMark from './WhaleMark'

type Mode = 'login' | 'register'

const USERNAME_RE = /^[A-Za-z0-9_.]{3,32}$/

interface Props {
  initialMode: Mode
  onLoggedIn: (username: string) => void
}

export default function AuthView({ initialMode, onLoggedIn }: Props) {
  const [mode, setMode] = useState<Mode>(initialMode)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPw, setShowPw] = useState(false)
  // Máy chủ có đặt SIGNUP_CODE thì đăng ký phải nhập mã mời
  const [inviteRequired, setInviteRequired] = useState(false)
  const [invite, setInvite] = useState('')
  useEffect(() => {
    api.authConfig().then((c) => setInviteRequired(c.invite_required)).catch(() => {})
  }, [])
  const [usernameError, setUsernameError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const usernameRef = useRef<HTMLInputElement>(null)
  // Trạng thái mới nhất, để bỏ qua kết quả kiểm tra tên đã cũ (đã đổi tab hoặc sửa tên)
  const latest = useRef({ mode, username })
  latest.current = { mode, username }

  const switchMode = (m: Mode) => {
    latest.current.mode = m
    setMode(m)
    setError('')
    setUsernameError('')
    setPassword('')
    setConfirm('')
  }

  // Báo tên trùng và đưa con trỏ về ô tên đăng nhập để người dùng nhập tên khác
  const rejectUsername = (msg: string) => {
    setUsernameError(msg)
    usernameRef.current?.focus()
    usernameRef.current?.select()
  }

  const checkUsername = async () => {
    const name = username.trim()
    if (latest.current.mode !== 'register' || !name) return
    if (!USERNAME_RE.test(name)) {
      setUsernameError('Tên đăng nhập dài 3–32 ký tự, chỉ gồm chữ không dấu, số, dấu chấm hoặc gạch dưới.')
      return
    }
    try {
      const { available } = await api.checkUsername(name)
      const now = latest.current
      if (!available && now.mode === 'register' && now.username.trim() === name) rejectUsername('Tên đăng nhập đã tồn tại, vui lòng chọn tên khác.')
    } catch {
      /* kiểm tra lại khi bấm Đăng ký */
    }
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    if (mode === 'register') {
      if (!USERNAME_RE.test(username.trim())) {
        rejectUsername('Tên đăng nhập dài 3–32 ký tự, chỉ gồm chữ không dấu, số, dấu chấm hoặc gạch dưới.')
        return
      }
      if (password.length < 6) return setError('Mật khẩu phải có ít nhất 6 ký tự.')
      if (password !== confirm) return setError('Mật khẩu nhập lại không khớp.')
      if (inviteRequired && !invite.trim()) return setError('Vui lòng nhập mã mời.')
    }
    setBusy(true)
    try {
      const r = mode === 'login' ? await api.login(username.trim(), password) : await api.register(username.trim(), password, invite.trim())
      auth.setToken(r.token)
      onLoggedIn(r.username)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Có lỗi xảy ra'
      if (mode === 'register' && err instanceof ApiError && err.status === 409) rejectUsername(msg)
      else setError(err instanceof TypeError ? 'Không kết nối được máy chủ. Backend đã chạy chưa?' : msg)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit} noValidate>
        <div className="auth-brand">
          <span className="logo"><WhaleMark /></span>
          <b>OCEAN</b>
        </div>

        <div className="auth-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={mode === 'login'} className={mode === 'login' ? 'active' : ''} onClick={() => switchMode('login')}>
            Đăng nhập
          </button>
          <button type="button" role="tab" aria-selected={mode === 'register'} className={mode === 'register' ? 'active' : ''} onClick={() => switchMode('register')}>
            Đăng ký
          </button>
        </div>

        <label>
          Tên đăng nhập
          <input
            ref={usernameRef}
            value={username}
            onChange={(e) => {
              setUsername(e.target.value)
              setUsernameError('')
            }}
            onBlur={checkUsername}
            autoComplete="username"
            autoFocus
            className={usernameError ? 'invalid' : ''}
            aria-invalid={!!usernameError}
            placeholder="vd: duong_nguyen"
          />
          {usernameError && <span className="field-error">{usernameError}</span>}
        </label>

        <label>
          Mật khẩu
          <div className="pw">
            <input
              type={showPw ? 'text' : 'password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              placeholder={mode === 'register' ? 'Ít nhất 6 ký tự' : ''}
            />
            <button type="button" className="pw-toggle" onClick={() => setShowPw((v) => !v)}>
              {showPw ? 'Ẩn' : 'Hiện'}
            </button>
          </div>
        </label>

        {mode === 'register' && (
          <label>
            Nhập lại mật khẩu
            <input type={showPw ? 'text' : 'password'} value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
          </label>
        )}

        {mode === 'register' && inviteRequired && (
          <label>
            Mã mời
            <input value={invite} onChange={(e) => setInvite(e.target.value)} autoComplete="off" placeholder="Mã do người quản lý ứng dụng cung cấp" />
          </label>
        )}

        {error && <div className="error">{error}</div>}

        <button className="auth-submit" disabled={busy || !username.trim() || !password || !!usernameError}>
          {busy ? 'Đang xử lý…' : mode === 'login' ? 'Đăng nhập' : 'Tạo tài khoản'}
        </button>

        <p className="auth-switch">
          {mode === 'login' ? (
            <>
              Chưa có tài khoản?{' '}
              <button type="button" onClick={() => switchMode('register')}>
                Đăng ký
              </button>
            </>
          ) : (
            <>
              Đã có tài khoản?{' '}
              <button type="button" onClick={() => switchMode('login')}>
                Đăng nhập
              </button>
            </>
          )}
        </p>
        <a className="auth-back" href="#">← Về trang chủ</a>
      </form>
    </div>
  )
}
