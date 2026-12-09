import { FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Bot, LocateFixed, MapPin, Send, ShieldCheck, Sparkles, ArrowUpRight, Database, Compass, Route as RouteIcon, Cat, Camera, CheckCircle2, Clock } from 'lucide-react'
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
type ChatMessage = { id: number; role: 'user' | 'assistant'; text: string; result?: AgentResult; latencyMs?: number }

const starters = [
  { text: '现在去哪里更容易遇到猫？', tag: '热点检索', icon: MapPin },
  { text: '光草最近有哪些猫？', tag: '区域档案', icon: Cat },
  { text: '帮我规划一条半小时寻猫路线', tag: '路线规划', icon: RouteIcon },
]
const capabilities = [
  { label: '校园热点检索', icon: MapPin },
  { label: '个体活动档案', icon: Cat },
  { label: '附近观测查询', icon: Compass },
  { label: '时段寻猫路线', icon: RouteIcon },
]
const confidenceLabels: Record<string, string> = { high: '数据较充分', medium: '数据一般', low: '样本较少', none: '暂无数据' }
const sourceLabels: Record<string, string> = {
  approved_sightings: '已审核观测库',
  cat_profiles: '校园猫档案库',
  route_recommendations: '路线热度引擎',
}

const nowMs = () => performance.now()

function formatObservedAt(value?: string) {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return ''
  return parsed.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

function actionIcon(type: string) {
  if (type === 'open_cat') return Cat
  if (type === 'start_route') return RouteIcon
  if (type === 'open_scan') return Camera
  return MapPin
}

export default function CatIntel() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [location, setLocation] = useState<{ latitude: number; longitude: number } | null>(null)
  const [locationState, setLocationState] = useState<'idle' | 'loading' | 'ready' | 'denied'>('idle')
  const nextId = useRef(1)
  const bottomRef = useRef<HTMLDivElement>(null)
  const initialQuerySent = useRef('')
  const sendingRef = useRef(false)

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

  const sendQuestion = useCallback(async (text: string) => {
    const question = text.trim()
    if (!question || sendingRef.current) return
    sendingRef.current = true
    setInput('')
    setMessages((items) => [...items, { id: nextId.current++, role: 'user', text: question }])
    setSending(true)
    const started = nowMs()
    try {
      const result = await askCatIntel(question, {
        ...location,
        client_time: new Date().toISOString(),
      }) as AgentResult
      const latencyMs = Math.max(1, Math.round(nowMs() - started))
      setMessages((items) => [...items, { id: nextId.current++, role: 'assistant', text: result.answer, result, latencyMs }])
    } catch (error) {
      const fallbackText = error instanceof Error ? error.message : '猫情报暂时无法响应'
      setMessages((items) => [...items, { id: nextId.current++, role: 'assistant', text: fallbackText }])
    } finally {
      sendingRef.current = false
      setSending(false)
    }
  }, [location])

  function send(text = input) {
    return sendQuestion(text)
  }

  useEffect(() => {
    const q = searchParams.get('q')?.trim()
    if (!q || initialQuerySent.current === q) return
    initialQuerySent.current = q
    setSearchParams({}, { replace: true })
    void sendQuestion(q)
  }, [searchParams, setSearchParams, sendQuestion])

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
          <div className="hero-fudan-surface rounded-2xl p-6">
            <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 space-y-2.5">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white border border-white/15">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  可溯源校园猫情报智能体
                </div>
                <h2 className="text-2xl font-bold tracking-tight text-white">今天想了解哪只猫？</h2>
                <p className="max-w-lg text-sm leading-6 text-white/85">
                  实时调用校园猫档案与近 14 天已审核观测工具，给出带数据置信度、可溯源依据与一键跳转的回答。
                </p>
              </div>
              <MascotCat mood="curious" size={88} className="shrink-0 drop-shadow-md" />
            </div>

            <div className="mt-5 flex flex-wrap gap-2 border-t border-white/15 pt-4">
              {capabilities.map(({ label, icon: Icon }) => (
                <span key={label} className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-3 py-1 text-xs font-medium text-white/95 border border-white/15">
                  <Icon className="h-3.5 w-3.5 text-white/85" aria-hidden="true" />
                  {label}
                </span>
              ))}
            </div>
          </div>

          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-text-muted">快捷提问</p>
              <span className="font-specimen text-xs text-text-muted">工具调用 · 离线兜底</span>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              {starters.map(({ text, tag, icon: Icon }) => (
                <button
                  key={text}
                  type="button"
                  onClick={() => void send(text)}
                  className="group flex min-h-24 flex-col justify-between gap-3 rounded-2xl tactile-card p-4 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/45 hover:bg-primary-light/35 hover:shadow-card-hover motion-reduce:hover:translate-y-0"
                >
                  <div className="space-y-2">
                    <span className="inline-flex items-center gap-1 rounded-full bg-primary-light px-2 py-0.5 text-[11px] font-semibold text-primary">
                      <Icon className="h-3 w-3" aria-hidden="true" />
                      {tag}
                    </span>
                    <p className="text-sm font-medium leading-6 text-text">{text}</p>
                  </div>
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
            <article key={message.id} className={message.role === 'user' ? 'ml-8 sm:ml-16' : 'mr-1'}>
              <div className={`flex items-start gap-2.5 ${message.role === 'user' ? 'justify-end' : ''}`}>
                {message.role === 'assistant' && (
                  <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary text-on-primary shadow-card">
                    <Bot className="h-4 w-4" aria-hidden="true" />
                  </div>
                )}
                {message.role === 'user' ? (
                  <div className="rounded-2xl rounded-br-md bg-primary px-4 py-3 text-sm leading-6 text-on-primary shadow-card">
                    {message.text}
                  </div>
                ) : (
                  <div className="min-w-0 flex-1 space-y-3">
                    {message.result && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-1 px-2.5 py-1 font-medium text-text">
                          <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                          已核查社区观测
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full bg-primary-light px-2.5 py-1 font-medium text-primary">
                          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                          {confidenceLabels[message.result.confidence] || message.result.confidence}
                        </span>
                        <span className="rounded-full border border-border bg-surface-2 px-2.5 py-1 text-text-secondary">
                          {message.result.mode === 'agent' ? '语言模型 + 工具' : '本地情报引擎'}
                        </span>
                        {message.latencyMs != null && (
                          <span className="inline-flex items-center gap-1 font-specimen text-text-muted">
                            <Clock className="h-3 w-3" aria-hidden="true" />
                            {message.latencyMs}ms
                          </span>
                        )}
                      </div>
                    )}

                    <div className="rounded-2xl tactile-card px-4 py-3.5 text-sm leading-7 text-text whitespace-pre-wrap">
                      {message.text}
                    </div>

                    {message.result && (
                      <div className="space-y-3">
                        {message.result.evidence.length > 0 && (
                          <div className="space-y-1.5">
                            <p className="flex items-center gap-1.5 text-xs font-semibold text-text-muted">
                              <Database className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                              数据溯源依据
                            </p>
                            <div className="grid gap-2 sm:grid-cols-2">
                              {message.result.evidence.map((item, index) => {
                                const observedLabel = formatObservedAt(item.observed_at)
                                return (
                                  <div key={`${item.label}-${index}`} className="flex items-start justify-between gap-2 rounded-xl border border-border bg-surface-2 px-3 py-2 text-xs">
                                    <div className="min-w-0 space-y-0.5">
                                      <p className="font-medium text-text">{item.label}</p>
                                      {observedLabel && (
                                        <p className="font-specimen text-[11px] text-text-secondary">
                                          最近观测 {observedLabel}
                                        </p>
                                      )}
                                    </div>
                                    <span className="shrink-0 rounded-md bg-surface-1 px-1.5 py-0.5 text-[11px] text-text-secondary border border-border">
                                      {sourceLabels[item.source] || item.source}
                                    </span>
                                  </div>
                                )
                              })}
                            </div>
                          </div>
                        )}

                        {message.result.actions.length > 0 && (
                          <div className="flex flex-wrap gap-2">
                            {message.result.actions.map((action) => {
                              const ActionIcon = actionIcon(action.type)
                              return (
                                <button
                                  key={`${action.type}-${action.label}`}
                                  type="button"
                                  onClick={() => runAction(action)}
                                  className="btn btn-ghost min-h-10 rounded-full border-primary/30 bg-surface-1 px-3.5 py-1.5 text-xs font-semibold text-primary hover:bg-primary-light hover:border-primary/50"
                                >
                                  <ActionIcon className="h-3.5 w-3.5" aria-hidden="true" />
                                  {action.label}
                                </button>
                              )
                            })}
                          </div>
                        )}

                        {message.result.limitations[0] && (
                          <p className="text-xs leading-5 text-text-muted">{message.result.limitations[0]}</p>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </article>
          ))}
          {sending && (
            <div className="ml-11 space-y-2 rounded-2xl tactile-card p-4 text-xs">
              <div className="flex items-center gap-2 font-medium text-text">
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-primary border-t-transparent motion-reduce:animate-none" aria-hidden="true" />
                <span>正在检索近 14 天已审核校园观测与猫猫档案…</span>
              </div>
              <div className="flex items-center gap-2 text-text-muted pl-5">
                <span>汇总证据来源与可执行行动建议</span>
              </div>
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
        <form onSubmit={submit} className="flex items-end gap-2 rounded-2xl tactile-card p-2 focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/15">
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
