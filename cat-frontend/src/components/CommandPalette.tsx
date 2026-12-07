import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search, Camera, Bot, MapPin, Route, BookOpen, MessageSquare, Award, Trophy, Sun, Moon, ArrowRight, X, Sparkles, Cat } from 'lucide-react'
import * as api from '../api'
import type { CatListItem } from '../types'
import ImageWithShimmer from './ImageWithShimmer'

interface CommandPaletteProps {
  isOpen: boolean
  onClose: () => void
  isDark: boolean
  onToggleTheme: () => void
}

interface QuickAction {
  id: string
  label: string
  hint: string
  icon: typeof Camera
  run: () => void
}

export default function CommandPalette({ isOpen, onClose, isDark, onToggleTheme }: CommandPaletteProps) {
  const navigate = useNavigate()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const [cats, setCats] = useState<CatListItem[]>([])
  const [loadedCats, setLoadedCats] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return undefined
    if (!isOpen) return undefined
    const previousOverflow = document.body.style.overflow
    dialog.showModal()
    document.body.style.overflow = 'hidden'
    setQuery('')
    setActiveIndex(0)
    const frame = requestAnimationFrame(() => inputRef.current?.focus())
    return () => {
      cancelAnimationFrame(frame)
      if (dialog.open) dialog.close()
      document.body.style.overflow = previousOverflow
    }
  }, [isOpen])

  useEffect(() => {
    if (!isOpen || loadedCats) return undefined
    let active = true
    try {
      const fetchCats = api.getCats
      if (typeof fetchCats === 'function') {
        Promise.resolve().then(() => fetchCats({ limit: 120 }))
          .then((items: unknown) => {
            if (active && Array.isArray(items)) {
              setCats(items as CatListItem[])
              setLoadedCats(true)
            }
          })
          .catch(() => {})
      }
    } catch {
      // Partial API mocks in unit tests may omit getCats.
    }
    return () => { active = false }
  }, [isOpen, loadedCats])

  const trimmed = query.trim()
  const lower = trimmed.toLowerCase()

  const matchedCats = useMemo(() => {
    if (!cats.length) return []
    if (!lower) return cats.slice(0, 5)
    return cats.filter((cat) => {
      const idStr = String(cat.id).padStart(3, '0')
      return [cat.name, cat.nickname, cat.location, cat.color, idStr, `#${idStr}`]
        .some((v) => (v || '').toLowerCase().includes(lower))
    }).slice(0, 6)
  }, [cats, lower])

  const quickActions = useMemo<QuickAction[]>(() => {
    const go = (path: string) => () => { onClose(); navigate(path) }
    const base: QuickAction[] = [
      { id: 'scan', label: '拍照识猫', hint: '端侧视觉识别与核对', icon: Camera, run: go('/scan') },
      { id: 'intel', label: '猫情报 Agent', hint: '询问猫猫去向与路线', icon: Bot, run: go('/intel') },
      { id: 'collection', label: '猫猫图鉴', hint: '浏览全部校园猫档案', icon: BookOpen, run: go('/collection') },
      { id: 'map', label: '猫猫地图', hint: '查看校园活跃点位', icon: MapPin, run: go('/map') },
      { id: 'routes', label: '寻猫路线', hint: '分时段推荐偶遇点', icon: Route, run: go('/routes') },
      { id: 'community', label: '猫友社区', hint: '校园日常与照护动态', icon: MessageSquare, run: go('/community') },
      { id: 'badges', label: '勋章护照', hint: '查看成就印章进度', icon: Award, run: go('/badges') },
      { id: 'league', label: '联赛季榜', hint: '校园猫友贡献榜', icon: Trophy, run: go('/league') },
      {
        id: 'theme',
        label: isDark ? '切换到浅色复旦蓝模式' : '切换到深色海军蓝模式',
        hint: '外观主题切换',
        icon: isDark ? Sun : Moon,
        run: () => { onToggleTheme(); onClose() },
      },
    ]
    if (!lower) return base.slice(0, 5)
    return base.filter((item) => item.label.toLowerCase().includes(lower) || item.hint.toLowerCase().includes(lower))
  }, [isDark, lower, navigate, onClose, onToggleTheme])

  const entries = useMemo(() => {
    const list: Array<{ key: string; run: () => void }> = []
    if (trimmed) {
      list.push({
        key: 'ask-intel',
        run: () => {
          onClose()
          navigate(`/intel?q=${encodeURIComponent(trimmed)}`)
        },
      })
    }
    matchedCats.forEach((cat) => {
      list.push({
        key: `cat-${cat.id}`,
        run: () => {
          onClose()
          navigate(`/cats/${cat.id}`)
        },
      })
    })
    quickActions.forEach((action) => {
      list.push({ key: `act-${action.id}`, run: action.run })
    })
    return list
  }, [matchedCats, navigate, onClose, quickActions, trimmed])

  const clampedIndex = entries.length > 0 ? Math.min(activeIndex, entries.length - 1) : 0

  function handleKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActiveIndex((prev) => (entries.length ? (prev + 1) % entries.length : 0))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveIndex((prev) => (entries.length ? (prev - 1 + entries.length) % entries.length : 0))
    } else if (event.key === 'Enter' && entries[clampedIndex]) {
      event.preventDefault()
      entries[clampedIndex].run()
    }
  }

  let runningIndex = 0

  return (
    <dialog
      ref={dialogRef}
      aria-label="快捷搜索与命令面板"
      className="command-dialog"
      onCancel={(event) => { event.preventDefault(); onClose() }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <div className="flex max-h-[min(76dvh,580px)] flex-col overflow-hidden bg-surface-1 text-text" onKeyDown={handleKeyDown}>
        <div className="flex items-center gap-3 border-b border-border px-4 py-3.5 focus-within:border-primary">
          <Search className="h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActiveIndex(0) }}
            placeholder="搜索 94 只校园猫（名字/编号/地点）、功能，或直接提问猫情报…"
            aria-label="搜索校园猫、功能或向猫情报提问"
            className="min-w-0 flex-1 bg-transparent text-sm text-text outline-none focus:outline-none focus-visible:outline-none placeholder:text-text-muted"
          />
          {query && (
            <button type="button" onClick={() => { setQuery(''); inputRef.current?.focus() }} aria-label="清空搜索" className="flex h-8 w-8 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-2">
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
          <kbd className="hidden rounded-md border border-border bg-surface-2 px-1.5 py-0.5 font-specimen text-[11px] text-text-muted sm:inline-block">ESC</kbd>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-2 space-y-3">
          {trimmed && (() => {
            const idx = runningIndex++
            const selected = idx === clampedIndex
            return (
              <div>
                <p className="px-2.5 pb-1 text-[11px] font-semibold text-text-muted">猫情报智能体</p>
                <button
                  type="button"
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={entries[idx]?.run}
                  className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2.5 text-left transition-colors ${selected ? 'bg-primary-light text-primary' : 'hover:bg-surface-2 text-text'}`}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-on-primary">
                      <Sparkles className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-semibold">向猫情报提问：“{trimmed}”</span>
                      <span className="block text-xs text-text-secondary">实时调用校园观测工具并溯源作答</span>
                    </span>
                  </span>
                  <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
                </button>
              </div>
            )
          })()}

          {matchedCats.length > 0 && (
            <div>
              <div className="flex items-center justify-between px-2.5 pb-1">
                <p className="text-[11px] font-semibold text-text-muted">{trimmed ? '匹配的校园猫档案' : '精选校园猫档案'}</p>
                <span className="font-specimen text-[11px] text-text-muted">{cats.length} 只建档</span>
              </div>
              <div className="space-y-0.5">
                {matchedCats.map((cat) => {
                  const idx = runningIndex++
                  const selected = idx === clampedIndex
                  const code = `#${String(cat.id).padStart(3, '0')}`
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={entries[idx]?.run}
                      className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left transition-colors ${selected ? 'bg-primary-light text-primary' : 'hover:bg-surface-2 text-text'}`}
                    >
                      <span className="flex min-w-0 items-center gap-3">
                        <span className="h-9 w-9 shrink-0 overflow-hidden rounded-lg bg-surface-2">
                          {cat.avatar ? (
                            <ImageWithShimmer src={cat.avatar} alt={cat.name} width={160} sizes="36px" className="h-full w-full" compact />
                          ) : (
                            <span className="flex h-full w-full items-center justify-center text-text-muted"><Cat className="h-4 w-4" /></span>
                          )}
                        </span>
                        <span className="min-w-0">
                          <span className="flex items-baseline gap-2">
                            <span className="truncate text-sm font-semibold">{cat.name}</span>
                            <span className="font-specimen text-[11px] text-text-muted">{code}</span>
                          </span>
                          <span className="block truncate text-xs text-text-secondary">
                            {[cat.location || '复旦校园', cat.color].filter(Boolean).join(' · ')}
                          </span>
                        </span>
                      </span>
                      <ArrowRight className="h-4 w-4 shrink-0 opacity-60" aria-hidden="true" />
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {quickActions.length > 0 && (
            <div>
              <p className="px-2.5 pb-1 text-[11px] font-semibold text-text-muted">快捷直达</p>
              <div className="space-y-0.5">
                {quickActions.map((action) => {
                  const idx = runningIndex++
                  const selected = idx === clampedIndex
                  const Icon = action.icon
                  return (
                    <button
                      key={action.id}
                      type="button"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={action.run}
                      className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left transition-colors ${selected ? 'bg-primary-light text-primary' : 'hover:bg-surface-2 text-text'}`}
                    >
                      <span className="flex min-w-0 items-center gap-2.5">
                        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span className="truncate text-sm font-medium">{action.label}</span>
                      </span>
                      <span className="shrink-0 text-xs text-text-muted">{action.hint}</span>
                    </button>
                  )
                })}
              </div>
            </div>
          )}
        </div>

        <footer className="flex items-center justify-between border-t border-border bg-surface-2/60 px-4 py-2 text-[11px] text-text-muted">
          <span>↑↓ 选择 · Enter 打开 · Esc 关闭</span>
          <span className="font-specimen">Ctrl/⌘ K</span>
        </footer>
      </div>
    </dialog>
  )
}
