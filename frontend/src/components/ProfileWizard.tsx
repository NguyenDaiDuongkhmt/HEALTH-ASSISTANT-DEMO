// Tạo hồ sơ theo từng bước: mỗi màn hình một câu hỏi, có nút Quay lại.
// Câu hỏi tiếp theo phụ thuộc câu trả lời trước (VD: chỉ hỏi mang thai với nữ 12–55 tuổi).
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api, RELATION_LABELS, type Patient, type Relation } from '../api'

type StepId =
  | 'who'
  | 'relation'
  | 'name'
  | 'sex'
  | 'birth'
  | 'pregnancy'
  | 'smoking'
  | 'bp'
  | 'diabetes'
  | 'conditions'
  | 'allergies'
  | 'medications'
  | 'done'

interface Answers {
  who?: 'self' | 'other'
  relation?: Relation
  name?: string
  sex?: string
  birth?: string // YYYY-MM-DD
  pregnancy?: string
  smoking?: string
  bp?: string
  diabetes?: string
  conditions?: string
  allergies?: string
  medications?: string
}

type Option = { value: string; label: string }

const YES_NO_UNSURE: Option[] = [
  { value: 'yes', label: 'Có' },
  { value: 'no', label: 'Không' },
  { value: 'unsure', label: 'Không chắc' },
]

/** "dương văn a" -> "Dương Văn A": viết hoa chữ đầu mỗi từ, giữ nguyên phần còn lại. */
function capitalizeName(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .map((w) => w.charAt(0).toLocaleUpperCase('vi') + w.slice(1))
    .join(' ')
}

function ageInYears(iso?: string): number | null {
  if (!iso) return null
  const b = new Date(iso + 'T00:00:00')
  const now = new Date()
  let age = now.getFullYear() - b.getFullYear()
  if (now.getMonth() < b.getMonth() || (now.getMonth() === b.getMonth() && now.getDate() < b.getDate())) age--
  return age
}

function stepsFor(a: Answers): StepId[] {
  const age = ageInYears(a.birth)
  const steps: StepId[] = ['who']
  if (a.who === 'other') steps.push('relation')
  steps.push('name', 'sex', 'birth')
  if (age !== null) {
    if (a.sex === 'Nữ' && age >= 12 && age <= 55) steps.push('pregnancy')
    if (age >= 12) steps.push('smoking')
    if (age >= 18) steps.push('bp', 'diabetes')
  }
  steps.push('conditions', 'allergies', 'medications', 'done')
  return steps
}

/** Chuyển câu trả lời thành các trường thông tin sức khoẻ lưu ở backend. */
function toProfileValues(a: Answers): Record<string, string> {
  const v: Record<string, string> = {}
  if (a.sex) v.sex = a.sex
  if (a.birth) v.birth_date = a.birth
  if (a.pregnancy && a.pregnancy !== 'skip') v.pregnancy = a.pregnancy === 'no' ? 'Không mang thai, không cho con bú' : a.pregnancy
  if (a.smoking === 'yes') v.smoking = 'Có hút thuốc lá'
  if (a.smoking === 'no') v.smoking = 'Không hút thuốc'
  const cond: string[] = []
  if (a.bp === 'yes') cond.push('Tăng huyết áp')
  if (a.bp === 'unsure') cond.push('Chưa rõ có tăng huyết áp không')
  if (a.diabetes === 'yes') cond.push('Đái tháo đường')
  if (a.diabetes === 'unsure') cond.push('Chưa rõ có đái tháo đường không')
  if (a.conditions?.trim()) cond.push(a.conditions.trim())
  if (cond.length) v.conditions = cond.join('; ')
  if (a.allergies?.trim()) v.allergies = a.allergies.trim()
  if (a.medications?.trim()) v.medications = a.medications.trim()
  return v
}

interface Props {
  /** Chưa có hồ sơ nào: hiện lời giới thiệu "Tạo hồ sơ đầu tiên" */
  first: boolean
  onClose: () => void
  onCreated: (p: Patient) => void
}

export default function ProfileWizard({ first, onClose, onCreated }: Props) {
  const [answers, setAnswers] = useState<Answers>({})
  const [history, setHistory] = useState<StepId[]>(['who'])
  const [text, setText] = useState('')
  const [dob, setDob] = useState({ d: '', m: '', y: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmClose, setConfirmClose] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const step = history[history.length - 1]
  const steps = stepsFor(answers)
  const progress = Math.min(1, steps.indexOf(step) / (steps.length - 1))

  const self = answers.who === 'self'
  const name = answers.name?.trim() || ''
  const Subj = self ? 'Bạn' : name || 'Người đó'
  const subj = self ? 'bạn' : name || 'người đó'

  // Khi tới một bước nhập chữ: điền lại câu trả lời cũ (nếu quay lại) và đặt con trỏ vào ô nhập
  useEffect(() => {
    setError('')
    if (step === 'name' || step === 'conditions' || step === 'allergies' || step === 'medications') {
      setText((answers[step] as string | undefined) ?? '')
    }
    if (step === 'birth' && answers.birth) {
      const [y, m, d] = answers.birth.split('-')
      setDob({ d: String(+d), m: String(+m), y })
    }
    setTimeout(() => inputRef.current?.focus(), 0)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step])

  const goNext = (updated: Answers) => {
    setAnswers(updated)
    const list = stepsFor(updated)
    setHistory((h) => [...h, list[list.indexOf(step) + 1]])
  }
  const choose = (value: string) => goNext({ ...answers, [step]: value })
  const back = () => setHistory((h) => (h.length > 1 ? h.slice(0, -1) : h))

  const submitText = (skip = false) => {
    let value = skip ? '' : text.trim()
    if (step === 'name') {
      if (!value) return setError('Vui lòng nhập tên.')
      value = capitalizeName(value)
    }
    goNext({ ...answers, [step]: value })
  }

  const submitDob = () => {
    const d = +dob.d, m = +dob.m, y = +dob.y
    const date = new Date(y, m - 1, d)
    const valid = y >= 1900 && date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d
    if (!valid) return setError('Ngày sinh chưa hợp lệ. Ví dụ: 22 01 1990')
    if (date > new Date()) return setError('Ngày sinh không thể ở tương lai.')
    const iso = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    goNext({ ...answers, birth: iso })
  }

  const finish = async () => {
    setBusy(true)
    setError('')
    try {
      const relation: Relation = answers.who === 'self' ? 'self' : answers.relation ?? 'other'
      onCreated(await api.createPatient(name, relation, toProfileValues(answers)))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không tạo được hồ sơ')
      setBusy(false)
    }
  }

  // Đã trả lời hoặc đang gõ dở thì hỏi lại trước khi thoát, tránh lỡ tay mất thông tin
  const dirty = Object.keys(answers).length > 0 || text.trim() !== '' || !!(dob.d || dob.m || dob.y)
  const requestClose = () => (dirty ? setConfirmClose(true) : onClose())

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== 'Escape' || busy) return
      if (confirmClose) setConfirmClose(false)
      else requestClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const onEnter = (e: KeyboardEvent, fn: () => void) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      fn()
    }
  }

  // ------------------------------------------------------------ nội dung từng bước
  let title = ''
  let hint = ''
  let options: Option[] | null = null
  let textStep: { placeholder: string; optional: boolean } | null = null

  switch (step) {
    case 'who':
      title = 'Hồ sơ này dành cho ai?'
      hint = 'Mỗi hồ sơ có lịch sử trò chuyện và thông tin sức khoẻ riêng.'
      options = [
        { value: 'self', label: 'Cho bản thân tôi' },
        { value: 'other', label: 'Cho người thân' },
      ]
      break
    case 'relation':
      title = 'Người đó là gì của bạn?'
      options = (Object.keys(RELATION_LABELS) as Relation[])
        .filter((r) => r !== 'self')
        .map((r) => ({ value: r, label: RELATION_LABELS[r] }))
      break
    case 'name':
      title = self ? 'Tên của bạn là gì?' : 'Người đó tên là gì?'
      textStep = { placeholder: self ? 'Nhập tên của bạn' : 'VD: Bé Na, Bố, Mẹ…', optional: false }
      break
    case 'sex':
      title = 'Giới tính?'
      hint = 'Một số bệnh có nguy cơ khác nhau giữa nam và nữ, nên thông tin này giúp tư vấn chính xác hơn.'
      options = [
        { value: 'Nữ', label: 'Nữ' },
        { value: 'Nam', label: 'Nam' },
      ]
      break
    case 'birth':
      title = 'Ngày sinh?'
      hint = 'Ví dụ: 22 01 1990. Tuổi ảnh hưởng nhiều đến lời khuyên, nhất là với trẻ nhỏ và người cao tuổi.'
      break
    case 'pregnancy':
      title = `${Subj} có đang mang thai hoặc cho con bú không?`
      hint = 'Nhiều loại thuốc cần tránh hoặc thận trọng khi mang thai và cho con bú.'
      options = [
        { value: 'Đang mang thai', label: 'Đang mang thai' },
        { value: 'Đang cho con bú', label: 'Đang cho con bú' },
        { value: 'no', label: 'Không' },
        { value: 'skip', label: 'Không muốn trả lời' },
      ]
      break
    case 'smoking':
      title = `${Subj} có hút thuốc lá không?`
      hint = 'Tính cả thuốc lá điện tử.'
      options = [
        { value: 'yes', label: 'Có' },
        { value: 'no', label: 'Không' },
        { value: 'skip', label: 'Không muốn trả lời' },
      ]
      break
    case 'bp':
      title = `${Subj} có tiền sử bị cao huyết áp không?`
      options = YES_NO_UNSURE
      break
    case 'diabetes':
      title = `${Subj} có tiền sử bị tiểu đường không?`
      options = YES_NO_UNSURE
      break
    case 'conditions':
      title = `${Subj} có bệnh nền hoặc bệnh mạn tính nào khác không?`
      hint = 'Ví dụ: hen phế quản, bệnh tim, bệnh thận, tim bẩm sinh… Có thể bỏ qua.'
      textStep = { placeholder: 'Nhập bệnh nền (nếu có)', optional: true }
      break
    case 'allergies':
      title = `${Subj} có bị dị ứng thuốc hay thức ăn nào không?`
      hint = 'Ví dụ: penicillin, tôm cua. Có thể bỏ qua.'
      textStep = { placeholder: 'Nhập dị ứng (nếu có)', optional: true }
      break
    case 'medications':
      title = `${Subj} có đang dùng thuốc nào thường xuyên không?`
      hint = 'Ví dụ: amlodipine 5 mg mỗi sáng. Có thể bỏ qua.'
      textStep = { placeholder: 'Nhập thuốc đang dùng (nếu có)', optional: true }
      break
    case 'done':
      title = `Cảm ơn! Mình đã có đủ thông tin cho hồ sơ của ${self ? 'bạn' : name}.`
      hint = `Hãy bắt đầu trò chuyện để mình giúp tìm hiểu vấn đề sức khoẻ của ${subj}. Bạn có thể xem và sửa thông tin này bất cứ lúc nào trong mục "Thông tin hồ sơ".`
      break
  }

  const chosen = answers[step as keyof Answers]

  return (
    <div className="wizard">
      <div className="wizard-top">
        <div className="wizard-progress" aria-hidden>
          <span style={{ width: `${Math.max(4, progress * 100)}%` }} />
        </div>
        <button className="wizard-close" onClick={requestClose} disabled={busy} aria-label="Đóng" title="Đóng">
          ×
        </button>
      </div>

      <div className="wizard-body">
        {history.length > 1 && (
          <button className="wizard-back" onClick={back} disabled={busy}>
            ↑ Quay lại
          </button>
        )}
        {history.length === 1 && first && <p className="wizard-intro">Tạo hồ sơ đầu tiên để bắt đầu</p>}

        <h2 className="wizard-title">{title}</h2>
        {hint && <p className="wizard-hint">{hint}</p>}

        {options && (
          <div className="wizard-options">
            {options.map((o) => (
              <button key={o.value} className={chosen === o.value ? 'chosen' : ''} onClick={() => choose(o.value)}>
                {o.label}
              </button>
            ))}
          </div>
        )}

        {textStep && (
          <div className="wizard-form">
            <input
              ref={inputRef}
              value={text}
              maxLength={step === 'name' ? 60 : 300}
              placeholder={textStep.placeholder}
              onChange={(e) => {
                setText(e.target.value)
                setError('')
              }}
              onKeyDown={(e) => onEnter(e, () => submitText())}
            />
            <div className="wizard-actions">
              {textStep.optional && (
                <button className="ghost" onClick={() => submitText(true)}>
                  Bỏ qua
                </button>
              )}
              <button className="primary" onClick={() => submitText()}>
                Tiếp tục
              </button>
            </div>
          </div>
        )}

        {step === 'birth' && (
          <div className="wizard-form">
            <div className="dob">
              {(
                [
                  ['d', 'Ngày', 'DD', 2],
                  ['m', 'Tháng', 'MM', 2],
                  ['y', 'Năm', 'YYYY', 4],
                ] as const
              ).map(([k, label, ph, len], i) => (
                <label key={k} className={k === 'y' ? 'year' : ''}>
                  {label}
                  <input
                    ref={i === 0 ? inputRef : undefined}
                    inputMode="numeric"
                    placeholder={ph}
                    maxLength={len}
                    value={dob[k]}
                    onChange={(e) => {
                      setDob({ ...dob, [k]: e.target.value.replace(/\D/g, '') })
                      setError('')
                    }}
                    onKeyDown={(e) => onEnter(e, submitDob)}
                  />
                </label>
              ))}
            </div>
            <div className="wizard-actions">
              <button className="primary" onClick={submitDob} disabled={!dob.d || !dob.m || dob.y.length < 4}>
                Tiếp tục
              </button>
            </div>
          </div>
        )}

        {step === 'done' && (
          <div className="wizard-actions">
            <button className="primary big" onClick={finish} disabled={busy}>
              {busy ? 'Đang tạo hồ sơ…' : 'Bắt đầu trò chuyện'}
            </button>
          </div>
        )}

        {error && <div className="field-error wizard-error">{error}</div>}
      </div>

      <p className="wizard-foot">Thông tin chỉ dùng để cá nhân hoá lời khuyên và được lưu trong tài khoản của bạn.</p>

      {confirmClose && (
        <div className="modal-backdrop" onClick={() => setConfirmClose(false)}>
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="close-title" onClick={(e) => e.stopPropagation()}>
            <h3 id="close-title">Thoát tạo hồ sơ?</h3>
            <p>Những thông tin bạn vừa nhập sẽ không được lưu.</p>
            <div className="modal-actions">
              <button className="primary" autoFocus onClick={() => setConfirmClose(false)}>
                Tiếp tục tạo hồ sơ
              </button>
              <button className="ghost danger" onClick={onClose}>
                Thoát
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
