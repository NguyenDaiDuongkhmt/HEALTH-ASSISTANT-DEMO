import { useEffect, useState } from 'react'
import { api } from '../api'

const PLACEHOLDERS: Record<string, string> = {
  age: 'VD: 35',
  sex: 'Nam / Nữ',
  weight_kg: 'VD: 60',
  height_cm: 'VD: 165',
  conditions: 'VD: tăng huyết áp, đái tháo đường týp 2',
  allergies: 'VD: penicillin, tôm cua',
  medications: 'VD: amlodipine 5 mg mỗi sáng',
  pregnancy: 'VD: đang mang thai 20 tuần',
  lifestyle: 'VD: không hút thuốc, đi bộ 30 phút/ngày',
  notes: '',
}
const LONG = new Set(['conditions', 'allergies', 'medications', 'lifestyle', 'notes'])

export default function ProfileView() {
  const [fields, setFields] = useState<Record<string, string>>({})
  const [values, setValues] = useState<Record<string, string>>({})
  const [saved, setSaved] = useState<Record<string, string>>({})
  const [msg, setMsg] = useState('')

  const load = () =>
    api.profile().then((p) => {
      setFields(p.fields)
      setValues(p.values)
      setSaved(p.values)
    })

  useEffect(() => {
    load()
  }, [])

  const dirty = Object.keys(fields).some((k) => (values[k] ?? '') !== (saved[k] ?? ''))

  const save = async () => {
    const changed = Object.fromEntries(Object.keys(fields).map((k) => [k, values[k] ?? '']))
    const r = await api.saveProfile(changed)
    setValues(r.values)
    setSaved(r.values)
    setMsg('Đã lưu hồ sơ.')
    setTimeout(() => setMsg(''), 2500)
  }

  const clear = async () => {
    if (!confirm('Xoá toàn bộ hồ sơ sức khoẻ đã lưu?')) return
    await api.clearProfile()
    await load()
    setMsg('Đã xoá hồ sơ.')
  }

  return (
    <div className="page">
      <h2>Hồ sơ sức khoẻ</h2>
      <p className="muted">
        Đây là <b>bộ nhớ dài hạn</b> của trợ lý: những thông tin bạn chia sẻ (khi trò chuyện hoặc nhập ở đây) được dùng
        để cá nhân hoá lời khuyên trong mọi cuộc trò chuyện, ví dụ cảnh báo thuốc không hợp với bệnh nền hay dị ứng. Bạn
        có thể sửa hoặc xoá bất cứ lúc nào. Không bắt buộc điền.
      </p>
      <div className="profile-grid">
        {Object.entries(fields).map(([k, label]) => (
          <label key={k} className={LONG.has(k) ? 'wide' : ''}>
            <span>{label}</span>
            {LONG.has(k) ? (
              <textarea
                rows={2}
                value={values[k] ?? ''}
                placeholder={PLACEHOLDERS[k]}
                onChange={(e) => setValues({ ...values, [k]: e.target.value })}
              />
            ) : (
              <input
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
        <button className="danger" onClick={clear}>
          Xoá toàn bộ hồ sơ
        </button>
        {msg && <span className="ok">{msg}</span>}
      </div>
    </div>
  )
}
