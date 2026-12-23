import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Alert, Source, ToolRecord } from '../api'
import WhaleMark from './WhaleMark'

export const TOOL_LABELS: Record<string, string> = {
  search_health_knowledge: 'Tra cứu tài liệu y khoa',
  calculate_bmi: 'Tính chỉ số BMI',
  estimate_daily_energy: 'Ước tính nhu cầu năng lượng',
  assess_symptom_urgency: 'Đánh giá mức độ khẩn cấp',
  lookup_drug_info: 'Tra cứu thông tin thuốc',
  save_user_profile: 'Ghi nhớ hồ sơ sức khoẻ',
  get_care_records: 'Đọc sổ khám bệnh',
  web_search: 'Tra cứu các trang y tế',
}

export interface UITool extends Partial<ToolRecord> {
  id: string
  name: string
  running: boolean
}

export interface UIMessage {
  question: string
  answer: string
  sources: Source[]
  tools: UITool[]
  alert: Alert | null
  status?: string
  error?: string
  streaming?: boolean
}

function withCitationLinks(answer: string, n: number) {
  // [1] -> [1](#cite-1) để render thành chip trích dẫn (chỉ với số nguồn hợp lệ)
  return answer.replace(/\[(\d{1,2})\](?!\()/g, (m, d) => (Number(d) >= 1 && Number(d) <= n ? `[${d}](#cite-${d})` : m))
}

export function AlertBanner({ alert }: { alert: Alert }) {
  return (
    <div className={`alert alert-${alert.level}`} role="alert">
      <div>
        <strong>{alert.title}</strong>
        <p>{alert.message}</p>
        {alert.level === 'emergency' && (
          <a className="call-btn" href="tel:115">
            Gọi 115
          </a>
        )}
      </div>
    </div>
  )
}

export function MessageView({ msg }: { msg: UIMessage }) {
  const [openSource, setOpenSource] = useState<number | null>(null)
  const [showTools, setShowTools] = useState(false)

  return (
    <div className="turn">
      <div className="bubble user">{msg.question}</div>
      <div className="assistant">
        <div className="avatar" aria-hidden>
          <WhaleMark />
        </div>
        <div className="assistant-body">
          {msg.alert && <AlertBanner alert={msg.alert} />}

          {msg.tools.length > 0 && (
            <div className="tools">
              <button className="tools-toggle" onClick={() => setShowTools((v) => !v)}>
                {msg.tools.some((t) => t.running) ? <span className="spinner" /> : '✓'} Đã thực hiện {msg.tools.length} bước
                <span className="chev">{showTools ? '▴' : '▾'}</span>
              </button>
              {showTools && (
                <ul>
                  {msg.tools.map((t) => (
                    <li key={t.id} className={t.is_error ? 'err' : ''}>
                      <b>{TOOL_LABELS[t.name] ?? t.name}</b>
                      {t.input && <code>{JSON.stringify(t.input)}</code>}
                      <span>{t.running ? 'đang chạy…' : t.summary}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {msg.answer ? (
            <div className="markdown">
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  a: ({ href, children }) => {
                    if (href?.startsWith('#cite-')) {
                      const n = Number(href.slice(6))
                      return (
                        <button
                          className={`cite ${openSource === n ? 'active' : ''}`}
                          onClick={() => setOpenSource(openSource === n ? null : n)}
                          title={msg.sources[n - 1]?.title}
                        >
                          {n}
                        </button>
                      )
                    }
                    return (
                      <a href={href} target="_blank" rel="noreferrer">
                        {children}
                      </a>
                    )
                  },
                }}
              >
                {withCitationLinks(msg.answer, msg.sources.length)}
              </ReactMarkdown>
              {msg.streaming && <span className="caret" />}
            </div>
          ) : (
            msg.streaming && (
              <div className="status">
                <span className="dots">
                  <i />
                  <i />
                  <i />
                </span>
                {msg.status ?? 'Đang suy nghĩ…'}
              </div>
            )
          )}

          {msg.error && <div className="error">{msg.error}</div>}

          {msg.sources.length > 0 && (
            <div className="sources">
              <div className="sources-title">Nguồn tham khảo</div>
              {msg.sources.map((s, i) => (
                <div key={s.uri} className={`source ${openSource === i + 1 ? 'open' : ''}`}>
                  <button onClick={() => setOpenSource(openSource === i + 1 ? null : i + 1)}>
                    <span className="num">{i + 1}</span>
                    <span className="stitle">{s.title}</span>
                    <span className="ssection">{s.section}</span>
                  </button>
                  {openSource === i + 1 && (
                    <div className="source-body">
                      <p>{s.text}</p>
                      {s.url ? (
                        <a className="source-link" href={s.url} target="_blank" rel="noreferrer">
                          Đọc bài gốc trên {s.source}
                        </a>
                      ) : (
                        s.source && <small>Nguồn gốc tài liệu: {s.source}</small>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
