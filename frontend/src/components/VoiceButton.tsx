import { useEffect, useRef, useState } from 'react'

// Nhận dạng giọng nói có sẵn trong trình duyệt (Web Speech API). Chrome và Edge hỗ trợ tiếng Việt;
// Firefox không có tính năng này nên nút micro được ẩn. Âm thanh được trình duyệt gửi lên máy chủ
// nhận dạng của hãng (Google / Microsoft), backend của ta chỉ nhận lại văn bản.

interface RecognitionResult {
  isFinal: boolean
  0: { transcript: string }
}
interface RecognitionEvent {
  resultIndex: number
  results: ArrayLike<RecognitionResult>
}
interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((e: RecognitionEvent) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
}
type RecognitionCtor = new () => Recognition

function getRecognition(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

export const voiceSupported = () => getRecognition() !== null

const ERRORS: Record<string, string> = {
  'not-allowed': 'Trình duyệt chưa cho phép dùng micro. Bấm biểu tượng ổ khoá trên thanh địa chỉ để cho phép.',
  'service-not-allowed': 'Trình duyệt chưa cho phép dùng micro.',
  'no-speech': 'Không nghe thấy gì, bạn thử nói lại nhé.',
  'audio-capture': 'Không tìm thấy micro trên máy.',
  network: 'Nhận dạng giọng nói cần kết nối mạng.',
}

interface Props {
  /** Gọi khi có câu nói hoàn chỉnh (đã chốt). */
  onText: (text: string) => void
  /** Chữ đang nghe dở (chưa chốt), để hiển thị cho người dùng thấy. */
  onInterim?: (text: string) => void
  onError?: (message: string) => void
  className?: string
  disabled?: boolean
}

export default function VoiceButton({ onText, onInterim, onError, className = '', disabled }: Props) {
  const [listening, setListening] = useState(false)
  const rec = useRef<Recognition | null>(null)
  const cbs = useRef({ onText, onInterim, onError })
  useEffect(() => {
    cbs.current = { onText, onInterim, onError }
  })

  useEffect(() => () => rec.current?.stop(), [])

  const Ctor = getRecognition()
  if (!Ctor) return null

  const toggle = () => {
    if (listening) {
      rec.current?.stop()
      return
    }
    const r = new Ctor()
    r.lang = 'vi-VN'
    r.continuous = true
    r.interimResults = true
    r.onresult = (e) => {
      let interim = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i]
        if (res.isFinal) cbs.current.onText(res[0].transcript.trim())
        else interim += res[0].transcript
      }
      cbs.current.onInterim?.(interim)
    }
    r.onerror = (e) => {
      if (e.error !== 'aborted') cbs.current.onError?.(ERRORS[e.error] ?? 'Không nhận dạng được giọng nói.')
    }
    r.onend = () => {
      setListening(false)
      cbs.current.onInterim?.('')
    }
    rec.current = r
    try {
      r.start()
      setListening(true)
    } catch {
      cbs.current.onError?.('Không bật được micro.')
    }
  }

  return (
    <button
      type="button"
      className={`voice-btn ${listening ? 'listening' : ''} ${className}`}
      onClick={toggle}
      disabled={disabled}
      aria-pressed={listening}
      aria-label={listening ? 'Dừng nghe' : 'Nói bằng giọng nói'}
      title={listening ? 'Đang nghe… bấm để dừng' : 'Nói bằng giọng nói'}
    >
      {listening ? (
        <span className="voice-dot" />
      ) : (
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden>
          <path
            fill="currentColor"
            d="M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a1 1 0 1 1 2 0 7 7 0 0 1-6 6.93V20h3a1 1 0 1 1 0 2H8a1 1 0 1 1 0-2h3v-2.07A7 7 0 0 1 5 11a1 1 0 1 1 2 0 5 5 0 0 0 10 0Z"
          />
        </svg>
      )}
    </button>
  )
}
