import { useEffect, useState } from 'react'
import { api, RELATION_LABELS, type Patient, type Relation } from '../api'

const PLACEHOLDERS: Record<string, string> = {
  age: 'Chỉ cần khi chưa có ngày sinh',
  sex: 'Nam / Nữ',
  weight_kg: 'VD: 60',
  height_cm: 'VD: 165',
  conditions: 'VD: tăng huyết áp, đái tháo đường týp 2',
  allergies: 'VD: penicillin, tôm cua',
  medications: 'VD: amlodipine 5 mg mỗi sáng',
  pregnancy: 'VD: đang mang thai 20 tuần',
  smoking: 'VD: không hút thuốc',
  lifestyle: 'VD: đi bộ 30 phút/ngày, ít rượu bia',
  notes: '',
}
const LONG = new Set(['conditions', 'allergies', 'medications', 'lifestyle', 'notes'])
const LABEL_OVERRIDE: Record<string, string> = { birth_date: 'Ngày sinh' }

interface Props {
  patient: Patient
  onChanged: (p: Patient) => void
  onDeleted: () => void
}

export default function ProfileView({ patient, onChanged, onDeleted }: Props) {
  const [fields, setFields] = useState<Record<string, string>>({})
  const [values, setValues] = useState<Record<string, string>>({})
  const [saved, setSaved] = useState<Record<string, string>>({})
  const [name, setName] = useState(patient.name)
  const [relation, setRelation] = useState<Relation>(patient.relation)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    api.profile(patient.id).then((p) => {
      setFields(p.fields)
      setValues(p.values)
      setSaved(p.values)
    })
  }, [patient.id])

  const factsDirty = Object.keys(fields).some((k) => (values[k] ?? '') !== (saved[k] ?? ''))
  const metaDirty = name.trim() !== patient.name || relation !== patient.relation
  const dirty = factsDirty || metaDirty

  const flash = (text: string) => {
    setMsg(text)
    setTimeout(() => setMsg(''), 2500)
  }

  const save = async () => {
    setError('')
    try {
      if (metaDirty) {
        if (!name.trim()) return setError('Tên hồ sơ không được để trống.')
        onChanged(await api.updatePatient(patient.id, { name: name.trim(), relation }))
      }
      if (factsDirty) {
        const changed = Object.fromEntries(Object.keys(fields).map((k) => [k, values[k] ?? '']))
        const r = await api.saveProfile(patient.id, changed)
        setValues(r.values)
        setSaved(r.values)
      }
      flash('Đã lưu thay đổi.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không lưu được')
    }
  }

  const remove = async () => {
    if (!confirm(`Xoá hồ sơ "${patient.name}"? Toàn bộ lịch sử trò chuyện và thông tin sức khoẻ của hồ sơ này sẽ bị xoá.`)) return
    await api.deletePatient(patient.id)
    onDeleted()
  }

  return (
    <div className="page">
      <h2>Thông tin hồ sơ</h2>
      <p className="muted">
        Đây là <b>bộ nhớ dài hạn</b> của trợ lý cho hồ sơ này: thông tin bạn nhập khi tạo hồ sơ, sửa ở đây hoặc chia sẻ
        khi trò chuyện được dùng để cá nhân hoá lời khuyên, ví dụ cảnh báo thuốc không hợp với bệnh nền hay dị ứng.
      </p>

      <div className="profile-grid">
        <label>
          <span>Tên hồ sơ</span>
          <input value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          <span>Quan hệ với bạn</span>
          <select value={relation} onChange={(e) => setRelation(e.target.value as Relation)}>
            {(Object.keys(RELATION_LABELS) as Relation[]).map((r) => (
              <option key={r} value={r}>
                {RELATION_LABELS[r]}
              </option>
            ))}
          </select>
        </label>
      </div>

      <h3 className="section-title">Thông tin sức khoẻ</h3>
      <div className="profile-grid">
        {Object.entries(fields).map(([k, label]) => (
          <label key={k} className={LONG.has(k) ? 'wide' : ''}>
            <span>{LABEL_OVERRIDE[k] ?? label}</span>
            {LONG.has(k) ? (
              <textarea
                rows={2}
                value={values[k] ?? ''}
                placeholder={PLACEHOLDERS[k]}
                onChange={(e) => setValues({ ...values, [k]: e.target.value })}
              />
            ) : (
              <input
                type={k === 'birth_date' ? 'date' : 'text'}
                max={k === 'birth_date' ? new Date().toISOString().slice(0, 10) : undefined}
                value={values[k] ?? ''}
                placeholder={PLACEHOLDERS[k]}
                onChange={(e) => setValues({ ...values, [k]: e.target.value })}
              />
            )}
          </label>
        ))}
      </div>
      <div className="actions">
        <button className="primary" disabled={!dirty} onClick={save}>
          Lưu thay đổi
        </button>
        <button className="danger" onClick={remove}>
          Xoá hồ sơ này
        </button>
        {msg && <span className="ok">{msg}</span>}
        {error && <span className="field-error">{error}</span>}
      </div>
    </div>
  )
}
