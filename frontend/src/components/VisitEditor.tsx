import { useState } from 'react'
import { api, type Meal, type Medication, type Patient, type Visit } from '../api'

// Các buổi uống thuốc thường gặp, bấm để bật/tắt; giờ khác thì thêm bằng ô chọn giờ.
export const SLOTS: { label: string; time: string }[] = [
  { label: 'Sáng', time: '07:00' },
  { label: 'Trưa', time: '12:00' },
  { label: 'Chiều', time: '17:00' },
  { label: 'Tối', time: '20:00' },
]
const MEALS: Meal[] = ['', 'Trước ăn', 'Sau ăn', 'Trong bữa ăn']

export const emptyMed = (): Medication => ({ name: '', dose: '', times: [], meal: '', start_date: '', days: 0, note: '' })

export function emptyVisit(today: string): Visit {
  return { visit_date: today, place: '', reason: '', notes: '', followup_date: '', followup_time: '', medications: [] }
}

interface Props {
  patient: Patient
  initial: Visit
  questions?: string[]
  heard?: string
  onCancel: () => void
  onSaved: () => void
}

export default function VisitEditor({ patient, initial, questions = [], heard, onCancel, onSaved }: Props) {
  const [v, setV] = useState<Visit>(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [customTime, setCustomTime] = useState<Record<number, string>>({})

  const set = <K extends keyof Visit>(k: K, value: Visit[K]) => {
    setV((x) => ({ ...x, [k]: value }))
    setError('')
  }
  const setMed = (i: number, changes: Partial<Medication>) => {
    setV((x) => ({ ...x, medications: x.medications.map((m, j) => (j === i ? { ...m, ...changes } : m)) }))
    setError('')
  }
  const toggleTime = (i: number, t: string) => {
    const times = v.medications[i].times
    setMed(i, { times: times.includes(t) ? times.filter((x) => x !== t) : [...times, t].sort() })
  }

  const save = async () => {
    const missingTimes = v.medications.findIndex((m) => m.times.length === 0)
    if (missingTimes >= 0 && !confirm(
      `Thuốc thứ ${missingTimes + 1} chưa có giờ uống nên sẽ không được nhắc. Vẫn lưu?`,
    )) return
    setBusy(true)
    setError('')
    try {
      // Thuốc bắt đầu uống từ ngày khám (đổi ngày khám thì lịch uống đổi theo)
      const body = { ...v, medications: v.medications.map((m) => ({ ...m, start_date: '', days: Number(m.days) || 0 })) }
      if (v.id) await api.updateVisit(v.id, body)
      else await api.addVisit(patient.id, body)
      onSaved()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không lưu được')
      setBusy(false)
    }
  }

  return (
    <div className="page visit-editor">
      <h2>{v.id ? 'Sửa lần khám' : `Lần khám mới của ${patient.name}`}</h2>
      {heard && (
        <p className="heard">
          <span>Bạn đã nói:</span> “{heard}”
        </p>
      )}
      {questions.length > 0 && (
        <div className="draft-questions">
          <b>Bạn kiểm tra và bổ sung giúp mình:</b>
          <ul>
            {questions.map((q) => (
              <li key={q}>{q}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="profile-grid">
        <label>
          <span>Ngày khám *</span>
          <input type="date" value={v.visit_date} onChange={(e) => set('visit_date', e.target.value)} />
        </label>
        <label>
          <span>Nơi khám / bác sĩ</span>
          <input value={v.place} maxLength={160} placeholder="VD: BV Nhi Đồng 1" onChange={(e) => set('place', e.target.value)} />
        </label>
        <label className="wide">
          <span>Lý do khám / chẩn đoán</span>
          <input value={v.reason} maxLength={500} placeholder="VD: Viêm họng cấp" onChange={(e) => set('reason', e.target.value)} />
        </label>
        <label>
          <span>Ngày tái khám</span>
          <input type="date" value={v.followup_date} min={v.visit_date} onChange={(e) => set('followup_date', e.target.value)} />
        </label>
        <label>
          <span>Giờ tái khám</span>
          <input type="time" value={v.followup_time} disabled={!v.followup_date} onChange={(e) => set('followup_time', e.target.value)} />
        </label>
        <label className="wide">
          <span>Lời dặn của bác sĩ</span>
          <textarea rows={2} value={v.notes} maxLength={1000} placeholder="VD: Uống nhiều nước, tái khám nếu sốt trên 3 ngày" onChange={(e) => set('notes', e.target.value)} />
        </label>
      </div>

      <h3 className="section-title">Đơn thuốc</h3>
      {v.medications.length === 0 && <p className="muted">Chưa có thuốc nào. Bấm “+ Thêm thuốc” nếu bác sĩ có kê đơn.</p>}
      {v.medications.map((m, i) => (
        <div className="med-card" key={i}>
          <div className="med-head">
            <b>Thuốc {i + 1}</b>
            <button className="link-button" onClick={() => set('medications', v.medications.filter((_, j) => j !== i))}>
              Bỏ thuốc này
            </button>
          </div>
          <div className="profile-grid">
            <label>
              <span>Tên thuốc</span>
              <input value={m.name} maxLength={120} placeholder="VD: Amoxicillin 500 mg" onChange={(e) => setMed(i, { name: e.target.value })} />
            </label>
            <label>
              <span>Liều mỗi lần</span>
              <input value={m.dose} maxLength={120} placeholder="VD: 1 viên" onChange={(e) => setMed(i, { dose: e.target.value })} />
            </label>
            <div className="wide field">
              <span>Giờ uống (nhận email nhắc đúng các giờ này)</span>
              <div className="time-chips">
                {SLOTS.map((s) => (
                  <button key={s.time} type="button" className={m.times.includes(s.time) ? 'on' : ''} onClick={() => toggleTime(i, s.time)}>
                    {s.label} {s.time}
                  </button>
                ))}
                {m.times.filter((t) => !SLOTS.some((s) => s.time === t)).map((t) => (
                  <button key={t} type="button" className="on" onClick={() => toggleTime(i, t)} title="Bấm để bỏ">
                    {t} ×
                  </button>
                ))}
                <span className="add-time">
                  <input type="time" value={customTime[i] ?? ''} onChange={(e) => setCustomTime({ ...customTime, [i]: e.target.value })} aria-label="Giờ khác" />
                  <button
                    type="button"
                    disabled={!customTime[i]}
                    onClick={() => {
                      if (!m.times.includes(customTime[i])) toggleTime(i, customTime[i])
                      setCustomTime({ ...customTime, [i]: '' })
                    }}
                  >
                    + Giờ khác
                  </button>
                </span>
              </div>
            </div>
            <label>
              <span>Uống</span>
              <select value={m.meal} onChange={(e) => setMed(i, { meal: e.target.value as Meal })}>
                {MEALS.map((x) => (
                  <option key={x} value={x}>
                    {x || '— Không ghi —'}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Số ngày uống (để trống nếu dùng lâu dài)</span>
              <input
                type="number"
                min={0}
                max={3650}
                value={m.days || ''}
                placeholder="VD: 7"
                onChange={(e) => setMed(i, { days: Math.max(0, Math.min(3650, Number(e.target.value) || 0)) })}
              />
            </label>
            <label className="wide">
              <span>Ghi chú</span>
              <input value={m.note} maxLength={300} placeholder="VD: uống cách nhau 12 giờ" onChange={(e) => setMed(i, { note: e.target.value })} />
            </label>
          </div>
        </div>
      ))}
      <button className="ghost add-med" onClick={() => set('medications', [...v.medications, emptyMed()])}>
        + Thêm thuốc
      </button>

      <div className="actions">
        <button className="primary" onClick={save} disabled={busy || !v.visit_date}>
          {busy ? 'Đang lưu…' : 'Lưu lần khám'}
        </button>
        <button className="ghost" onClick={onCancel} disabled={busy}>
          Huỷ
        </button>
        {error && <span className="field-error">{error}</span>}
      </div>
    </div>
  )
}
