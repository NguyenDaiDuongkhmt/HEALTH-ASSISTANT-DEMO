import { useEffect, useState } from 'react'
import { api, type NotifySettings } from '../api'
import WhaleMark from './WhaleMark'

interface Props {
  /** onboarding: màn hình hỏi email ngay sau khi đăng nhập; settings: trang cài đặt */
  mode: 'onboarding' | 'settings'
  username: string
  onDone?: () => void
  onChanged?: (s: NotifySettings) => void
}

export default function EmailSetup({ mode, username, onDone, onChanged }: Props) {
  const [s, setS] = useState<NotifySettings | null>(null)
  const [editing, setEditing] = useState(false)
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [wait, setWait] = useState(0) // giây còn phải đợi trước khi gửi lại mã

  useEffect(() => {
    if (wait <= 0) return
    const t = setTimeout(() => setWait(wait - 1), 1000)
    return () => clearTimeout(t)
  }, [wait])

  const apply = (n: NotifySettings) => {
    setS(n)
    setWait(n.resend_after)
    onChanged?.(n)
  }

  useEffect(() => {
    api.notifications().then(apply).catch(() => setError('Không tải được cài đặt'))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError('')
    setMsg('')
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Có lỗi xảy ra')
    } finally {
      setBusy(false)
    }
  }

  const sendCode = (to = email) =>
    run(async () => {
      const r = await api.sendEmailCode(to)
      apply(r)
      setCode('')
      if (r.mail_configured) setMsg(`Đã gửi mã OTP tới ${r.pending_email}.`)
    })

  const verify = () =>
    run(async () => {
      const r = await api.verifyEmail(code)
      apply(r)
      setEditing(false)
      setCode('')
      setMsg('Đã xác minh email. Bạn sẽ nhận nhắc lịch tại địa chỉ này.')
      if (mode === 'onboarding') onDone?.()
    })

  if (!s) {
    return mode === 'onboarding' ? <div className="auth-page"><span className="spinner" /></div> : <div className="page"><span className="spinner" /></div>
  }

  const step: 'show' | 'email' | 'code' = s.pending_email ? 'code' : !s.email || editing ? 'email' : 'show'

  const devNote = !s.mail_configured && (
    <p className="dev-note">
      <b>Email chưa được gửi đi</b> vì web chưa kết nối Gmail. Người quản lý web: bấm đúp <b>cai-gmail.bat</b> trong thư
      mục dự án, làm theo hướng dẫn, rồi chạy lại <b>chay-web.bat</b>.
    </p>
  )

  const form = (
    <>
      {step === 'email' && (
        <form
          className="email-form"
          onSubmit={(e) => {
            e.preventDefault()
            sendCode()
          }}
        >
          <label>
            <span>Địa chỉ email (Gmail hoặc email khác)</span>
            <input type="email" autoComplete="email" value={email} placeholder="tenban@gmail.com" onChange={(e) => setEmail(e.target.value)} autoFocus={mode === 'onboarding'} />
          </label>
          <div className="actions">
            <button className="primary" disabled={busy || !email.trim()}>
              {busy ? 'Đang gửi…' : 'Gửi mã OTP'}
            </button>
            {mode === 'settings' && editing && (
              <button type="button" className="ghost" onClick={() => setEditing(false)}>Huỷ</button>
            )}
          </div>
        </form>
      )}
      {step === 'code' && (
        <form
          className="email-form"
          onSubmit={(e) => {
            e.preventDefault()
            verify()
          }}
        >
          <p>
            {s.mail_configured ? (
              <>Nhập mã OTP 6 số đã gửi tới <b>{s.pending_email}</b>. Mã có hiệu lực 10 phút; không thấy thì xem mục Thư rác.</>
            ) : (
              <>Mã OTP cho <b>{s.pending_email}</b></>
            )}
          </p>
          <input
            className="code-input"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            value={code}
            placeholder="______"
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            autoFocus
            aria-label="Mã OTP"
          />
          <div className="actions">
            <button className="primary" disabled={busy || code.length !== 6}>Xác minh</button>
            <button type="button" className="ghost" disabled={busy || wait > 0} onClick={() => sendCode(s.pending_email)}>
              {wait > 0 ? `Gửi lại mã (${wait}s)` : 'Gửi lại mã'}
            </button>
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setEmail(s.pending_email)
                setS({ ...s, pending_email: '' })
                setEditing(true)
              }}
            >
              Đổi email
            </button>
          </div>
        </form>
      )}
      {error && <div className="field-error">{error}</div>}
      {msg && <div className="ok">{msg}</div>}
      {devNote}
    </>
  )

  if (mode === 'onboarding') {
    return (
      <div className="auth-page">
        <div className="auth-card email-card">
          <div className="auth-brand">
            <span className="logo"><WhaleMark /></span>
            <b>Nhận nhắc lịch qua email</b>
          </div>
          <p className="muted">
            Chào {username}! Thêm email để trợ lý nhắc <b>giờ uống thuốc</b> và <b>ngày tái khám</b> của bạn và người thân.
          </p>
          {form}
          <button className="link-button skip" onClick={onDone}>Để sau</button>
        </div>
      </div>
    )
  }

  return (
    <div className="page">
      <h2>Nhắc lịch & email</h2>
      <p className="muted">Trợ lý gửi email nhắc giờ uống thuốc và nhắc tái khám (8:00 ngày hôm trước và 6:30 sáng ngày tái khám).</p>

      <section className="card settings-card">
        <h3>Email nhận nhắc lịch</h3>
        {step === 'show' && (
          <>
            <p className="email-current">
              <b>{s.email}</b> <span className="verified">✓ Đã xác minh</span>
            </p>
            <div className="actions">
              <button className="ghost" onClick={() => { setEmail(s.email); setEditing(true) }}>Đổi email</button>
              <button className="ghost" disabled={busy} onClick={() => run(async () => {
                const r = await api.testEmail()
                setMsg(r.mail_configured ? `Đã gửi email thử tới ${s.email}.` : '')
              })}>
                Gửi email thử
              </button>
              <button className="danger" disabled={busy} onClick={() => {
                if (confirm('Gỡ email? Bạn sẽ không nhận nhắc lịch nữa.')) run(async () => apply(await api.removeEmail()))
              }}>
                Gỡ email
              </button>
            </div>
            {error && <div className="field-error">{error}</div>}
            {msg && <div className="ok">{msg}</div>}
            {devNote}
          </>
        )}
        {step !== 'show' && form}
      </section>

      <section className="card settings-card">
        <h3>Loại nhắc nhở</h3>
        {[
          ['notify_meds', 'Nhắc uống thuốc', 'Gửi đúng giờ uống trong đơn thuốc của mọi hồ sơ.'],
          ['notify_followups', 'Nhắc tái khám', 'Gửi ngày hôm trước và sáng ngày tái khám.'],
        ].map(([key, label, hint]) => (
          <label className="switch-row" key={key}>
            <input
              type="checkbox"
              checked={s[key as 'notify_meds' | 'notify_followups']}
              disabled={busy}
              onChange={(e) => run(async () => {
                const next = { notify_meds: s.notify_meds, notify_followups: s.notify_followups, [key]: e.target.checked }
                apply(await api.setNotifications(next.notify_meds, next.notify_followups))
              })}
            />
            <span>
              <b>{label}</b>
              <small>{hint}</small>
            </span>
          </label>
        ))}
        <p className="muted small-note">
          Lưu ý: nhắc lịch được gửi từ máy chủ đang chạy ứng dụng (múi giờ {s.timezone}). Nếu backend tắt đúng lúc đến giờ
          nhắc thì lần nhắc đó sẽ bị bỏ qua.
        </p>
      </section>
    </div>
  )
}
