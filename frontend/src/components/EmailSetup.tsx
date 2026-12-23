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

  const apply = (n: NotifySettings) => {
    setS(n)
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
      setS((x) => (x ? { ...x, pending_email: r.pending_email, mail_configured: r.mail_configured } : x))
      setCode('')
      setMsg(`Đã gửi mã tới ${r.pending_email}.`)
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
      Máy chủ chưa cấu hình gửi email (SMTP) nên đang chạy chế độ thử: email không được gửi đi mà được in ra cửa sổ
      đang chạy backend. Mã xác minh nằm ở đó.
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
              {busy ? 'Đang gửi…' : 'Gửi mã xác minh'}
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
            Nhập mã 6 số đã gửi tới <b>{s.pending_email}</b> (có thể nằm trong mục Thư rác / Quảng cáo).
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
            aria-label="Mã xác minh"
          />
          <div className="actions">
            <button className="primary" disabled={busy || code.length !== 6}>Xác minh</button>
            <button type="button" className="ghost" disabled={busy} onClick={() => sendCode(s.pending_email)}>Gửi lại mã</button>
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
                setMsg(r.mail_configured ? `Đã gửi email thử tới ${s.email}.` : 'Đã tạo email thử (chế độ thử: xem trong cửa sổ backend).')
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
