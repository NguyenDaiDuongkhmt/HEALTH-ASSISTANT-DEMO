import { useEffect, useRef, useState } from 'react'
import { api, ApiError, streamChat, RELATION_LABELS, type ChatEvent, type Patient } from '../api'
import { MessageView, type UIMessage } from './Message'
import VoiceButton from './VoiceButton'
import WhaleMark from './WhaleMark'

const SUGGESTIONS = [
  'Dấu hiệu nào cho thấy sốt xuất huyết chuyển nặng?',
  'Con tôi 2 tuổi sốt 39 độ, tôi nên làm gì?',
  'Tôi cao 165 cm, nặng 68 kg thì BMI có ổn không?',
  'Uống ibuprofen khi đau dạ dày có sao không?',
  'Làm sao nhận biết sớm đột quỵ?',
  'Mẹo cải thiện giấc ngủ khi hay mất ngủ',
]

interface Props {
  patient: Patient
  sessionId: string | null
  onSessionChange: (id: string) => void
  onTurnFinished: () => void
}

export default function ChatView({ patient, sessionId, onSessionChange, onTurnFinished }: Props) {
  const [messages, setMessages] = useState<UIMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)
  const activeSession = useRef<string | null>(sessionId)
  const abortRef = useRef<AbortController | null>(null)

  // Tải lịch sử khi chọn phiên khác
  useEffect(() => {
    if (sessionId === activeSession.current && messages.length) return
    activeSession.current = sessionId
    if (!sessionId) {
      setMessages([])
      return
    }
    api
      .session(sessionId)
      .then((s) => setMessages(s.turns.map((t) => ({ ...t, tools: t.tools.map((x, i) => ({ ...x, id: String(i), running: false })) }))))
      .catch(() => setMessages([]))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  useEffect(() => {
    if (messages.length) bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  const update = (fn: (m: UIMessage) => UIMessage) =>
    setMessages((prev) => prev.map((m, i) => (i === prev.length - 1 ? fn(m) : m)))

  const handle = (ev: ChatEvent) => {
    switch (ev.type) {
      case 'session':
        activeSession.current = ev.session_id
        onSessionChange(ev.session_id)
        break
      case 'status':
        update((m) => ({ ...m, status: ev.message }))
        break
      case 'alert':
        update((m) => ({ ...m, alert: { level: ev.level, title: ev.title, message: ev.message, matched: ev.matched } }))
        break
      case 'text':
        update((m) => ({ ...m, answer: m.answer + ev.delta }))
        break
      case 'tool_start':
        update((m) => ({ ...m, tools: [...m.tools, { id: ev.id, name: ev.name, running: true }] }))
        break
      case 'tool_end':
        update((m) => ({
          ...m,
          tools: m.tools.map((t) =>
            t.id === ev.id ? { ...t, running: false, input: ev.input, summary: ev.summary, is_error: ev.is_error } : t,
          ),
        }))
        break
      case 'sources':
        update((m) => ({ ...m, sources: ev.sources }))
        break
      case 'checking':
        update((m) => ({ ...m, checking: true, status: 'Đang đối chiếu câu trả lời với tài liệu…' }))
        break
      case 'done':
        update((m) => ({ ...m, answer: ev.answer, sources: ev.sources, check: ev.check, streaming: false }))
        break
      case 'error':
        update((m) => ({ ...m, error: ev.message, streaming: false }))
        break
    }
  }

  const send = async (text: string) => {
    const q = text.trim()
    if (!q || busy) return
    setInput('')
    setBusy(true)
    setMessages((prev) => [...prev, { question: q, answer: '', sources: [], tools: [], alert: null, streaming: true }])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      await streamChat(q, patient.id, activeSession.current, handle, ctrl.signal)
    } catch (e) {
      if (!ctrl.signal.aborted) {
        const msg = e instanceof ApiError ? e.message : `Không kết nối được máy chủ: ${(e as Error).message}`
        update((m) => ({ ...m, error: msg, streaming: false }))
      }
    } finally {
      update((m) => ({ ...m, streaming: false }))
      setBusy(false)
      abortRef.current = null
      onTurnFinished()
    }
  }

  return (
    <div className="chat">
      <div className="chat-scroll">
        {messages.length === 0 ? (
          <div className="welcome">
            <div className="welcome-icon"><WhaleMark /></div>
            <h1>Xin chào! Tôi là OCEAN, trợ lý sức khoẻ của bạn</h1>
            <p className="welcome-patient">
              Đang trò chuyện cho hồ sơ <b>{patient.name}</b>
              {patient.relation !== 'self' && <> ({RELATION_LABELS[patient.relation].toLowerCase()} của bạn)</>}
            </p>
            <p>
              Hỏi tôi về triệu chứng, bệnh thường gặp, dinh dưỡng, thuốc, sơ cứu… Câu trả lời dựa trên tài liệu y khoa
              và có trích dẫn nguồn, điều chỉnh theo thông tin sức khoẻ trong hồ sơ.
            </p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, i) => <MessageView key={i} msg={m} />)
        )}
        <div ref={bottomRef} />
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          send(input)
        }}
      >
        <textarea
          value={input}
          placeholder="Nhập câu hỏi về sức khoẻ… (Enter để gửi, Shift+Enter xuống dòng)"
          rows={1}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              send(input)
            }
          }}
        />
        {!busy && (
          <VoiceButton onText={(t) => setInput((x) => (x ? x.trimEnd() + ' ' : '') + t)} onError={(m) => alert(m)} />
        )}
        {busy ? (
          <button type="button" className="send stop" onClick={() => abortRef.current?.abort()}>
            Dừng
          </button>
        ) : (
          <button type="submit" className="send" disabled={!input.trim()}>
            Gửi
          </button>
        )}
      </form>
      <p className="disclaimer">
        Thông tin chỉ mang tính tham khảo, không thay thế chẩn đoán và điều trị của nhân viên y tế. Trường hợp khẩn cấp
        hãy gọi <b>115</b>.
      </p>
    </div>
  )
}
