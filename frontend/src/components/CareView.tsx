import { useCallback, useEffect, useState } from 'react'
import { api, type Medication, type Patient, type Visit, type VisitDraft } from '../api'
import VisitEditor, { emptyVisit } from './VisitEditor'
import VoiceButton, { voiceSupported } from './VoiceButton'

const WEEKDAYS = ['Chủ Nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy']

function parse(iso: string) {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}
export function fmtDate(iso: string, withWeekday = false) {
  if (!iso) return ''
  const d = parse(iso)
  const s = `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}/${d.getFullYear()}`
  return withWeekday ? `${WEEKDAYS[d.getDay()]}, ${s}` : s
}
const daysBetween = (a: string, b: string) => Math.round((parse(b).getTime() - parse(a).getTime()) / 86400000)

function activeOn(m: Medication, day: string) {
  return m.start_date <= day && (!m.end_date || day <= m.end_date)
}

function medLabel(m: Medication) {
  return [m.name || 'Thuốc theo đơn', m.dose].filter(Boolean).join(' · ')
}

interface Props {
  patient: Patient
  hasEmail: boolean | null
  onOpenSettings: () => void
}

type Editing = { visit: Visit; questions?: string[]; heard?: string } | null

export default function CareView({ patient, hasEmail, onOpenSettings }: Props) {
  const [visits, setVisits] = useState<Visit[] | null>(null)
  const [today, setToday] = useState(new Date().toISOString().slice(0, 10))
  const [editing, setEditing] = useState<Editing>(null)
  const [text, setText] = useState('')
  const [interim, setInterim] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api.visits(patient.id).then((r) => {
      setVisits(r.visits)
      setToday(r.today)
    }).catch((e) => setError(e instanceof Error ? e.message : 'Không tải được sổ khám bệnh'))
  }, [patient.id])

  useEffect(load, [load])

  const analyze = async () => {
    const t = text.trim()
    if (t.length < 3) return setError('Bạn hãy nói hoặc gõ vài câu về lần khám nhé.')
    setBusy(true)
    setError('')
    try {
      const draft: VisitDraft = await api.parseVisit(patient.id, t)
      const { questions, ...visit } = draft
      const qs = [...questions]
      if (!visit.visit_date) {
        visit.visit_date = today
        qs.unshift('Bạn chưa nói ngày khám nên mình tạm điền hôm nay.')
      }
      setEditing({ visit, questions: qs, heard: t })
      setText('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không phân tích được')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (v: Visit) => {
    if (!v.id || !confirm(`Xoá lần khám ngày ${fmtDate(v.visit_date)}? Lịch uống thuốc và nhắc tái khám của lần này cũng bị xoá.`)) return
    await api.deleteVisit(v.id)
    load()
  }

  if (editing) {
    return (
      <VisitEditor
        key={editing.visit.id ?? 'new'}
        patient={patient}
        initial={editing.visit}
        questions={editing.questions}
        heard={editing.heard}
        onCancel={() => setEditing(null)}
        onSaved={() => {
          setEditing(null)
          load()
        }}
      />
    )
  }

  // ------------------------------------------------------------- hôm nay
  const todayMeds = (visits ?? []).flatMap((v) => v.medications.filter((m) => m.times.length && activeOn(m, today)))
  const slots = new Map<string, Medication[]>()
  for (const m of todayMeds) for (const t of m.times) slots.set(t, [...(slots.get(t) ?? []), m])
  const timeline = [...slots.entries()].sort(([a], [b]) => a.localeCompare(b))
  const nextFollowup = (visits ?? [])
    .filter((v) => v.followup_date && v.followup_date >= today)
    .sort((a, b) => (a.followup_date + a.followup_time).localeCompare(b.followup_date + b.followup_time))[0]
  const nowHHMM = new Date().toTimeString().slice(0, 5)

  return (
    <div className="page care">
      <h2>Sổ khám bệnh của {patient.name}</h2>
      <p className="muted">Lưu ngày khám, đơn thuốc và ngày tái khám. Trợ lý sẽ nhắc giờ uống thuốc và lịch tái khám qua email.</p>

      {hasEmail === false && (
        <div className="email-nudge">
          <span>✉️ Bạn chưa thêm email nên chưa nhận được nhắc lịch.</span>
          <button className="primary" onClick={onOpenSettings}>Thêm email</button>
        </div>
      )}

      <div className="care-grid">
        <section className="card care-card">
          <h3>📅 Tái khám sắp tới</h3>
          {nextFollowup ? (
            <>
              <p className="big-date">
                {fmtDate(nextFollowup.followup_date, true)}
                {nextFollowup.followup_time && ` lúc ${nextFollowup.followup_time}`}
              </p>
              <p className="countdown">
                {(() => {
                  const n = daysBetween(today, nextFollowup.followup_date)
                  return n === 0 ? 'Hôm nay' : n === 1 ? 'Ngày mai' : `Còn ${n} ngày`
                })()}
                {nextFollowup.place && ` · ${nextFollowup.place}`}
              </p>
            </>
          ) : (
            <p className="muted">Chưa có lịch tái khám.</p>
          )}
        </section>

        <section className="card care-card">
          <h3>💊 Thuốc hôm nay</h3>
          {timeline.length ? (
            <ul className="med-timeline">
              {timeline.map(([t, ms]) => (
                <li key={t} className={t < nowHHMM ? 'past' : ''}>
                  <span className="slot-time">{t}</span>
                  <span>
                    {ms.map((m, i) => (
                      <span key={i} className="slot-med">
                        {medLabel(m)}
                        {m.meal && <small> · {m.meal}</small>}
                      </span>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Hôm nay không có thuốc cần uống theo giờ.</p>
          )}
        </section>
      </div>

      <section className="card quick-add">
        <h3>➕ Thêm lần khám</h3>
        <p className="muted">
          {voiceSupported() ? 'Bấm micro và kể lại, hoặc gõ vào ô dưới. ' : 'Gõ vài câu kể lại lần khám. '}
          Ví dụ: “Ngày 21/12 khám ở bệnh viện Nhi Đồng, bác sĩ kê amoxicillin ngày 2 lần sáng tối sau ăn trong 7 ngày,
          hẹn tái khám ngày 30/12.”
        </p>
        <div className="quick-input">
          <textarea
            rows={3}
            value={text + (interim ? (text ? ' ' : '') + interim : '')}
            maxLength={2000}
            placeholder="Kể lại lần khám của bạn…"
            onChange={(e) => {
              setText(e.target.value)
              setError('')
            }}
            readOnly={!!interim}
          />
          <VoiceButton
            className="big"
            onText={(t) => setText((x) => (x ? x.trimEnd() + ' ' : '') + t)}
            onInterim={setInterim}
            onError={setError}
            disabled={busy}
          />
        </div>
        <div className="actions">
          <button className="primary" onClick={analyze} disabled={busy || !text.trim()}>
            {busy ? 'Đang đọc thông tin…' : 'Tạo lần khám từ lời kể'}
          </button>
          <button className="ghost" onClick={() => setEditing({ visit: emptyVisit(today) })}>
            Nhập bằng biểu mẫu
          </button>
          {error && <span className="field-error">{error}</span>}
        </div>
      </section>

      <h3 className="section-title">Các lần khám</h3>
      {visits === null && !error && <span className="spinner" />}
      {visits?.length === 0 && <p className="muted">Chưa có lần khám nào.</p>}
      <div className="visit-list">
        {visits?.map((v) => (
          <article className="card visit" key={v.id}>
            <div className="visit-head">
              <div>
                <b>{fmtDate(v.visit_date, true)}</b>
                {v.place && <span className="muted"> · {v.place}</span>}
              </div>
              <div className="visit-actions">
                <button className="link-button" onClick={() => setEditing({ visit: v })}>Sửa</button>
                <button className="link-button danger-link" onClick={() => remove(v)}>Xoá</button>
              </div>
            </div>
            {v.reason && <p className="visit-reason">{v.reason}</p>}
            {v.notes && <p className="muted visit-notes">Lời dặn: {v.notes}</p>}
            {v.medications.length > 0 && (
              <ul className="visit-meds">
                {v.medications.map((m) => (
                  <li key={m.id} className={m.end_date && m.end_date < today ? 'done' : ''}>
                    <b>{medLabel(m)}</b>
                    <span>
                      {m.times.length ? m.times.join(', ') : 'chưa có giờ uống'}
                      {m.meal && ` · ${m.meal}`}
                      {m.days ? ` · ${m.days} ngày (đến ${fmtDate(m.end_date ?? '')})` : ' · dùng lâu dài'}
                      {m.end_date && m.end_date < today && ' · đã hết'}
                    </span>
                    {m.note && <small>{m.note}</small>}
                  </li>
                ))}
              </ul>
            )}
            {v.followup_date && (
              <p className="visit-followup">
                Tái khám: <b>{fmtDate(v.followup_date, true)}</b>
                {v.followup_time && ` lúc ${v.followup_time}`}
              </p>
            )}
          </article>
        ))}
      </div>
    </div>
  )
}
