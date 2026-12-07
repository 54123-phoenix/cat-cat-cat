import { FormEvent, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bot, LocateFixed, MapPin, Send, ShieldCheck, Sparkles, ArrowUpRight } from 'lucide-react'
import { askCatIntel } from '../api'
import MascotCat from '../components/MascotCat'

type AgentAction = { type: string; label: string; params?: Record<string, unknown> }
type AgentResult = {
  answer: string
  mode: 'agent' | 'fallback'
  confidence: string
  evidence: Array<{ label: string; source: string; observed_at?: string }>
  actions: AgentAction[]
  limitations: string[]
}
type ChatMessage = { id: number; role: 'user' | 'assistant'; text: string; result?: AgentResult }

const starters = ['现在去哪里更容易遇到猫？', '光草最近有哪些猫？', '帮我规划一条半小时寻猫路线']
const confidenceLabels: Record<string, string> = { high: '数据较充分', medium: '数据一般', low: '样本较少', none: '暂无数据' }

export default function CatIntel() {
  const navigate = useNavigate()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [location, setLocation] = useState<{ latitude: number; longitude: number } | null>(null)
  const [locationState, setLocationState] = useState<'idle' | 'loading' | 'ready' | 'denied'>('idle')
  const nextId = useRef(1)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const element = bottomRef.current
    if (element && typeof element.scrollIntoView === 'function') {
      element.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages, sending])

  function requestLocation() {
    if (!navigator.geolocation) return setLocationState('denied')
    setLocationState('loading')
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        setLocation({ latitude: coords.latitude, longitude: coords.longitude })
        setLocationState('ready')
      },
      () => setLocationState('denied'),
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 },
    )
  }

  async function send(text = input) {
    const question = text.trim()
    if (!question || sending) return
    setInput('')
    setMessages((items) => [...items, { id: nextId.current++, role: 'user', text: question }])
    setSending(true)
    try {
      const result = await askCatIntel(question, {
        ...location,
        client_time: new Date().toISOString(),
      }) as AgentResult
      setMessages((items) => [...items, { id: nextId.current++, role: 'assistant', text: result.answer, result }])
    } catch (error) {
      const fallbackText = error instanceof Error ? error.message : '猫情报暂时无法响应'
      setMessages((items) => [...items, { id: nextId.current++, role: 'assistant', text: fallbackText }])
    } finally {
      setSending(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void send()
  }

  function runAction(action: AgentAction) {
    const params = action.params || {}
    if (action.type === 'open_cat' && params.cat_id) navigate(`/cats/${params.cat_id}`)
    else if (action.type === 'start_route') navigate(`/routes?time_slot=${params.time_slot || 'anytime'}`)
    else if (action.type === 'open_scan') navigate('/scan')
    else {
      const query = params.location ? `?location=${encodeURIComponent(String(params.location))}` : ''
      navigate(`/map${query}`)
    }
  }

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-10rem)] max-w-3xl flex-col">
      {messages.length === 0 ? (
        <section className="flex flex-1 flex-col justify-center gap-6 py-4">
          <div className="flex flex-col gap-4 rounded-2xl border border-primary/15 bg-primary-light p-5 sm:flex-row sm:items-center sm:p-6">
            <MascotCat mood="curious" size={84} className="shrink-0" />
            <div className="min-w-0">
              <div className="inline-flex items-center gap-1.5 rounded-full bg-surface-1 px-2.5 py-1 text-xs font-semibold text-primary border border-primary/15">
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                运行时情报
              </div>
              <h2 className="ui-title mt-2.5 text-text">今天想了解哪只猫？</h2>
              <p className="mt-1 text-sm leading-6 text-text-secondary">
                基于猫猫档案与近期已审核偶遇实时查询，提供可溯源依据与跳转建议。
              </p>
            </div>
          </div>

          <div className="space-y-2.5">
            <p className="text-xs font-semibold text-text-muted">试试这样问</p>
            <div className="grid gap-2.5 sm:grid-cols-3">
              {starters.map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => void send(item)}
                  className="group flex min-h-14 flex-col justify-between gap-2 rounded-2xl border border-border bg-surface-1 p-4 text-left text-sm font-medium text-text transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/40 hover:bg-primary-light/40 hover:shadow-card motion-reduce:hover:translate-y-0"
                >
                  <span className="leading-6">{item}</span>
                  <span className="inline-flex items-center gap-1 text-xs font-semibold text-primary">
                    发起提问
                    <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" aria-hidden="true" />
                  </span>
                </button>
              ))}
            </div>
          </div>
        </section>
      ) : (
        <div className="flex-1 space-y-5 py-3">
          {messages.map((message) => (
            <article key={message.id} className={message.role === 'user' ? 'ml-8 sm:ml-16' : 'mr-2'}>
              <div className={`flex items-start gap-2.5 ${message.role === 'user' ? 'justify-end' : ''}`}>
                {message.role === 'assistant' && (
                  <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary text-on-primary shadow-card">
                    <Bot className="h-4 w-4" aria-hidden="true" />
                  </div>
                )}
                <div
                  className={
                    message.role === 'user'
                      ? 'rounded-2xl rounded-br-md bg-primary px-4 py-3 text-sm leading-6 text-on-primary shadow-card'
                      : 'min-w-0 flex-1 rounded-2xl border border-border bg-surface-1 px-4 py-3.5 text-sm leading-7 text-text whitespace-pre-wrap'
                  }
                >
                  {message.text}
                </div>
              </div>
              {message.result && (
                <div className="ml-11 mt-3 space-y-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="inline-flex items-center gap-1 rounded-full bg-surface-2 px-2.5 py-1 font-medium text-text-secondary">
                      <ShieldCheck className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                      {confidenceLabels[message.result.confidence] || message.result.confidence}
                    </span>
                    <span className="rounded-full border border-border bg-surface-1 px-2.5 py-1 text-text-secondary">
                      {message.result.mode === 'agent' ? '语言模型 + 工具' : '本地情报引擎'}
                    </span>
                  </div>
                  {message.result.evidence.length > 0 && (
                    <div className="space-y-1.5">
                      {message.result.evidence.map((item, index) => (
                        <p key={`${item.label}-${index}`} className="rounded-xl border border-border bg-surface-2 px-3 py-2 text-xs leading-5 text-text-secondary">
                          {item.label}
                        </p>
                      ))}
                    </div>
                  )}
                  {message.result.actions.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {message.result.actions.map((action) => (
                        <button
                          key={`${action.type}-${action.label}`}
                          type="button"
                          onClick={() => runAction(action)}
                          className="btn btn-ghost min-h-10 rounded-full border-primary/30 bg-surface-1 px-3.5 py-1.5 text-xs font-semibold text-primary hover:bg-primary-light"
                        >
                          {action.label}
                        </button>
                      ))}
                    </div>
                  )}
                  {message.result.limitations[0] && (
                    <p className="text-xs leading-5 text-text-muted">{message.result.limitations[0]}</p>
                  )}
                </div>
              )}
            </article>
          ))}
          {sending && (
            <div className="flex items-center gap-2.5 rounded-xl border border-border bg-surface-1 px-4 py-3 text-sm text-text-secondary">
              <Bot className="h-4 w-4 text-primary" aria-hidden="true" />
              <span className="animate-pulse">正在查询社区观测…</span>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      )}

      <div className="sticky bottom-[calc(var(--bottom-nav-height,0px)+8px)] bg-surface-0/95 pb-2 pt-3 backdrop-blur-sm">
        <div className="mb-2 flex items-center justify-between px-1">
          <button
            type="button"
            onClick={requestLocation}
            disabled={locationState === 'loading'}
            className={`inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2 text-xs font-medium transition-colors hover:bg-surface-2 ${locationState === 'ready' ? 'text-success' : 'text-text-secondary'}`}
          >
            {locationState === 'ready' ? <MapPin className="h-4 w-4" aria-hidden="true" /> : <LocateFixed className="h-4 w-4" aria-hidden="true" />}
            {locationState === 'loading' ? '正在定位' : locationState === 'ready' ? '已使用当前位置' : locationState === 'denied' ? '定位未授权' : '使用当前位置'}
          </button>
          <span className="text-xs text-text-muted">位置仅随本次问题发送</span>
        </div>
        <form onSubmit={submit} className="flex items-end gap-2 rounded-2xl border border-border bg-surface-1 p-2 shadow-card focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/15">
          <textarea
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                void send()
              }
            }}
            rows={1}
            maxLength={500}
            placeholder="问地点、猫或寻猫路线..."
            className="max-h-28 min-h-11 flex-1 resize-none bg-transparent px-2.5 py-2.5 text-sm text-text outline-none"
          />
          <button
            type="submit"
            disabled={!input.trim() || sending}
            aria-label="发送"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-on-primary transition-colors hover:bg-primary-hover disabled:opacity-40"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
          </button>
        </form>
      </div>
    </div>
  )
}
