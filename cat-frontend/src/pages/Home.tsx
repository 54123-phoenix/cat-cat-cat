import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { MapPin, Camera, Cat, ChevronRight, RefreshCw, Route as RouteIcon, Bot, ArrowUpRight, Cpu } from 'lucide-react'
import * as api from '../api'
import { getCats, getPostsPage, getSightings, getUserProfile, getWeeklyReport, getMyStats } from '../api'
import ImageWithShimmer from '../components/ImageWithShimmer'
import DailyQuestCard from '../components/DailyQuestCard'
import CatGachaCard from '../components/CatGachaCard'
import StreakBadge from '../components/StreakBadge'
import Avatar from '../components/Avatar'
import MascotCat from '../components/MascotCat'
import { getPrefs } from '../components/Onboarding'
import { useLiveData } from '../hooks/useLiveData'
import type { SystemHealth } from '../types'

type Section = 'cats' | 'sightings' | 'posts' | 'profile' | 'weekly' | 'stats'
const SECTIONS: Section[] = ['cats', 'sightings', 'posts', 'profile', 'weekly', 'stats']
const LABELS: Record<Section, string> = { cats: '猫猫档案', sightings: '最近偶遇', posts: '社区动态', profile: '个人资料', weekly: '本周记录', stats: '连续打卡' }

function greeting() {
  const hour = new Date().getHours()
  return hour < 6 ? '夜深了' : hour < 12 ? '上午好' : hour < 18 ? '下午好' : '晚上好'
}

function list(value: unknown): any[] {
  if (!Array.isArray(value)) throw new Error('列表暂时无法读取')
  return value
}

function specimenCode(id: unknown) {
  const n = Number(id)
  return Number.isFinite(n) && n > 0 ? `#${String(n).padStart(3, '0')}` : ''
}

export default function Home() {
  const { revision, event } = useLiveData()
  const [data, setData] = useState<Record<Section, any>>({ cats: null, sightings: null, posts: null, profile: null, weekly: null, stats: null })
  const [loading, setLoading] = useState(new Set<Section>(SECTIONS))
  const [failed, setFailed] = useState<Section[]>([])
  const [attempt, setAttempt] = useState(0)
  const [extrasOpen, setExtrasOpen] = useState(false)
  const [liveSighting, setLiveSighting] = useState<any>(null)
  const [health, setHealth] = useState<SystemHealth | null>(null)
  const navigate = useNavigate()

  useEffect(() => {
    let cancelled = false
    setLoading(new Set(SECTIONS))
    setFailed([])
    const requests: [Section, () => Promise<any>][] = [
      ['cats', () => getCats().then(list)],
      ['sightings', () => getSightings({ limit: 5 }).then(list)],
      ['posts', () => getPostsPage({ limit: 3 }).then(page => list(page.items))],
      ['profile', getUserProfile], ['weekly', getWeeklyReport], ['stats', getMyStats],
    ]
    requests.forEach(([section, request]) => {
      Promise.resolve().then(request)
        .then(value => { if (!cancelled) setData(previous => ({ ...previous, [section]: value })) })
        .catch(() => { if (!cancelled) setFailed(previous => [...previous, section]) })
        .finally(() => {
          if (!cancelled) setLoading(previous => { const next = new Set(previous); next.delete(section); return next })
        })
    })
    try {
      const checkHealth = api.getSystemHealth
      if (typeof checkHealth === 'function') {
        Promise.resolve().then(() => checkHealth())
          .then((value: SystemHealth) => { if (!cancelled && value?.model) setHealth(value) })
          .catch(() => {})
      }
    } catch {
      // Optional health telemetry may be omitted in partial API mocks.
    }
    return () => { cancelled = true }
  }, [revision, attempt])

  useEffect(() => {
    if (event?.type !== 'sighting_confirmed') {
      setLiveSighting(null)
      return undefined
    }
    setLiveSighting(event.data)
    const timer = setTimeout(() => setLiveSighting(null), 4000)
    return () => clearTimeout(timer)
  }, [event])

  function feedback(section: Section) {
    if (failed.includes(section)) return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-surface-2 p-3 text-sm text-text-secondary">
        <span>{LABELS[section]}暂时无法{data[section] === null ? '加载' : '更新'}。{data[section] !== null && '下方保留上次读取的内容。'}</span>
        <button type="button" onClick={() => setAttempt(value => value + 1)} className="btn btn-ghost min-h-11 shrink-0 gap-1.5" aria-label={`重试加载${LABELS[section]}`}>
          <RefreshCw className="h-4 w-4" aria-hidden="true" />重试
        </button>
      </div>
    )
    if (loading.has(section)) return <p role="status" className="text-sm text-text-secondary">{data[section] === null ? '正在加载' : '正在更新'}{LABELS[section]}…</p>
    return null
  }

  const cats: any[] = data.cats || []
  const prefs = getPrefs()
  const prefColors = prefs?.colors || []
  const prefLocations = prefs?.locations || []
  const hasPreferences = prefColors.length > 0 || prefLocations.length > 0
  const recommended = hasPreferences ? cats.filter(cat => {
    const text = [cat.name, cat.color, cat.description, cat.location].filter(Boolean).join(' ')
    return (!prefColors.length || prefColors.some(color => text.includes(color)))
      && (!prefLocations.length || prefLocations.some(location => text.includes(location)))
  }) : cats
  const displayCats = (recommended.length ? recommended : cats).slice(0, 6)
  const personalized = hasPreferences && recommended.length > 0
  const sightings: any[] = data.sightings || []
  const posts: any[] = data.posts || []
  const knownStreak = Number.isFinite(data.stats?.streak)
  const knownWeekly = Number.isFinite(data.weekly?.total_sightings) && Number.isFinite(data.weekly?.unique_cats)
  const modelReady = health?.model?.status === 'healthy'
  const refCount = health?.model?.reference_cat_count ?? 0

  const useBento = displayCats.length >= 3
  const leadCat = useBento ? displayCats[0] : null
  const sideCat = useBento ? displayCats[1] : null
  const gridCats = useBento ? displayCats.slice(2) : displayCats

  return (
    <div className="min-w-0 space-y-7">
      <header className="home-welcome hero-fudan-surface rounded-2xl p-5 sm:p-7">
        <div className="home-welcome-copy min-w-0 space-y-2.5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-sm font-medium text-white/85">
              {greeting()}{data.profile?.nickname && <>，<span>{data.profile.nickname}</span></>}
            </span>
            {cats.length > 0 && (
              <span className="inline-flex items-center rounded-full border border-white/20 bg-white/12 px-2.5 py-0.5 font-medium text-white font-specimen">
                {cats.length} 只建档
              </span>
            )}
            {modelReady && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-white/12 px-2.5 py-0.5 font-medium text-white font-specimen">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" aria-hidden="true" />
                <Cpu className="h-3 w-3 text-white/85" aria-hidden="true" />
                视觉引擎就绪 · {refCount}
              </span>
            )}
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-white">在校园，遇见猫猫</h1>
          <p className="max-w-md text-sm leading-6 text-white/85">拍照认一认，查阅校园猫数字档案，或问问猫情报智能体它们最近在哪里晒太阳。</p>
        </div>
        <div className="home-welcome-mascot" aria-hidden="true"><MascotCat size={132} className="drop-shadow-md" /></div>
        <div className="home-welcome-action flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => navigate('/scan')}
            className="btn min-h-11 shrink-0 gap-2 bg-white px-5 font-semibold text-[#0E419C] shadow-card hover:bg-[#EFF4FC] active:scale-[0.985]"
          >
            <Camera className="h-5 w-5" aria-hidden="true" />拍照识猫
          </button>
          <button
            type="button"
            onClick={() => navigate('/intel')}
            className="btn min-h-11 shrink-0 gap-1.5 border border-white/25 bg-white/12 px-4 font-medium text-white hover:bg-white/20 active:scale-[0.985]"
          >
            <Bot className="h-4 w-4" aria-hidden="true" />问问猫情报
          </button>
        </div>
      </header>
      {failed.includes('profile') && feedback('profile')}
      {liveSighting && <p role="status" className="rounded-xl border border-primary/20 bg-primary-light px-4 py-2.5 text-sm text-text">
        新的偶遇已确认：{liveSighting.cat_name || '校园猫猫'}{liveSighting.location ? ` · ${liveSighting.location}` : ''}
      </p>}

      <section aria-labelledby="home-cats-title" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 id="home-cats-title" className="ui-section-title">{personalized ? '你可能想认识' : '校园猫猫'}</h2>
            <p className="mt-0.5 text-xs text-text-secondary">点击任意档案卡查看照片墙、出没时段与猫协照护记录</p>
          </div>
          <button type="button" onClick={() => navigate('/collection')} className="btn btn-ghost min-h-11 gap-1" aria-label="打开完整猫猫图鉴">打开图鉴<ChevronRight className="h-4 w-4" aria-hidden="true" /></button>
        </div>
        {feedback('cats')}
        {data.cats === null && loading.has('cats') && <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3" aria-hidden="true">
          {[0, 1, 2].map(item => <div key={item} className="aspect-[4/3] rounded-2xl bg-surface-2 skeleton" />)}
        </div>}
        {data.cats !== null && cats.length === 0 && <p className="rounded-2xl border border-border bg-surface-2 p-5 text-sm leading-6 text-text-secondary">还没有校园猫猫档案，等猫协录入后就能在这里认识它们。</p>}

        {useBento && leadCat && sideCat && (
          <div className="grid gap-3.5 sm:grid-cols-3 sm:items-stretch">
            <button
              type="button"
              onClick={() => navigate(`/cats/${leadCat.id}`)}
              aria-label={`查看${leadCat.name}的档案`}
              className="group sm:col-span-2 grid sm:grid-cols-[1.15fr_0.85fr] sm:h-[252px] overflow-hidden rounded-2xl tactile-card text-left hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-card-hover motion-reduce:hover:translate-y-0 focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="aspect-[4/3] sm:aspect-auto sm:h-full overflow-hidden bg-surface-2">
                <ImageWithShimmer src={leadCat.avatar} alt={leadCat.name} loading="eager" sizes="(min-width: 1024px) 420px, 100vw" className="h-full w-full transition-transform duration-300 group-hover:scale-[1.03] motion-reduce:group-hover:scale-100" compact />
              </div>
              <div className="flex flex-col justify-between gap-3 p-4 sm:p-5">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded-full bg-primary-light px-2.5 py-0.5 text-xs font-semibold text-primary">校园焦点</span>
                    <span className="font-specimen text-xs text-text-muted">{specimenCode(leadCat.id)}</span>
                  </div>
                  <p className="text-xl font-bold text-text">{leadCat.name}</p>
                  <p className="inline-flex items-center gap-1 text-xs font-medium text-text-secondary">
                    <MapPin className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                    {leadCat.location || '地点待补充'}
                  </p>
                  {(leadCat.color || leadCat.personality) && (
                    <p className="line-clamp-2 text-xs leading-5 text-text-secondary">
                      {[leadCat.color, leadCat.personality].filter(Boolean).join(' · ')}
                    </p>
                  )}
                </div>
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-primary">
                  进入完整档案
                  <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" aria-hidden="true" />
                </span>
              </div>
            </button>

            <button
              type="button"
              onClick={() => navigate(`/cats/${sideCat.id}`)}
              aria-label={`查看${sideCat.name}的档案`}
              className="group flex flex-col sm:h-[252px] min-w-0 overflow-hidden rounded-2xl tactile-card text-left hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-card-hover motion-reduce:hover:translate-y-0 focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="aspect-[4/3] sm:aspect-auto sm:flex-1 sm:min-h-0 w-full overflow-hidden bg-surface-2">
                <ImageWithShimmer src={sideCat.avatar} alt={sideCat.name} loading="eager" sizes="(min-width: 1024px) 260px, 50vw" className="h-full w-full transition-transform duration-300 group-hover:scale-[1.03] motion-reduce:group-hover:scale-100" compact />
              </div>
              <div className="w-full shrink-0 px-3.5 py-3">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="truncate text-base font-semibold text-text">{sideCat.name}</p>
                  <span className="shrink-0 font-specimen text-[11px] text-text-muted">{specimenCode(sideCat.id)}</span>
                </div>
                <p className="mt-0.5 truncate text-sm text-text-secondary">{sideCat.location || '地点待补充'}</p>
              </div>
            </button>
          </div>
        )}

        {gridCats.length > 0 && <div className={`grid gap-3.5 ${useBento ? 'grid-cols-2 sm:grid-cols-4' : 'grid-cols-2 sm:grid-cols-3'}`}>
          {gridCats.map((cat, index) => <button key={cat.id} type="button" onClick={() => navigate(`/cats/${cat.id}`)} aria-label={`查看${cat.name}的档案`} className="group min-w-0 overflow-hidden rounded-2xl tactile-card text-left hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-card-hover motion-reduce:hover:translate-y-0 focus-visible:ring-2 focus-visible:ring-primary">
            <div className="aspect-[4/3] overflow-hidden bg-surface-2">
              <ImageWithShimmer src={cat.avatar} alt={cat.name} loading={index < 2 ? 'eager' : 'lazy'} sizes="(min-width: 1024px) 220px, 50vw" className="h-full w-full transition-transform duration-300 group-hover:scale-[1.03] motion-reduce:group-hover:scale-100" compact />
            </div>
            <div className="px-3 py-2.5">
              <div className="flex items-baseline justify-between gap-1.5">
                <p className="truncate text-sm font-semibold text-text">{cat.name}</p>
                <span className="shrink-0 font-specimen text-[11px] text-text-muted">{specimenCode(cat.id)}</span>
              </div>
              <p className="mt-0.5 truncate text-xs text-text-secondary">{cat.location || '地点待补充'}</p>
            </div>
          </button>)}
        </div>}
      </section>

      <nav aria-label="校园探索" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <button type="button" onClick={() => navigate('/map')} className="group flex items-center gap-3 rounded-2xl tactile-card px-4 py-3.5 text-left hover:border-primary/40 hover:bg-primary-light/35">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-light text-primary"><MapPin className="h-5 w-5" aria-hidden="true" /></span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-semibold text-text">查看猫猫地图</span>
            <span className="block truncate text-xs text-text-secondary">出没点位与热度</span>
          </span>
        </button>
        <button type="button" onClick={() => navigate('/routes')} className="group flex items-center gap-3 rounded-2xl tactile-card px-4 py-3.5 text-left hover:border-primary/40 hover:bg-primary-light/35">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-light text-primary"><RouteIcon className="h-5 w-5" aria-hidden="true" /></span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-semibold text-text">寻猫路线</span>
            <span className="block truncate text-xs text-text-secondary">分时段推荐打卡</span>
          </span>
        </button>
        <button type="button" onClick={() => navigate('/intel')} className="group col-span-2 sm:col-span-1 flex items-center gap-3 rounded-2xl tactile-card px-4 py-3.5 text-left hover:border-primary/40 hover:bg-primary-light/35">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-light text-primary"><Bot className="h-5 w-5" aria-hidden="true" /></span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-semibold text-text">猫情报 Agent</span>
            <span className="block truncate text-xs text-text-secondary">可溯源实时问答</span>
          </span>
        </button>
      </nav>

      <div className="grid gap-5 md:grid-cols-2">
        <section aria-labelledby="home-sightings-title" className="min-w-0 space-y-3 rounded-2xl tactile-card p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 id="home-sightings-title" className="ui-section-title">最近的校园偶遇</h2>
            <button type="button" onClick={() => navigate('/map')} className="min-h-11 px-2 text-sm font-medium text-primary hover:underline">地图<ChevronRight className="ml-0.5 inline h-4 w-4" aria-hidden="true" /></button>
          </div>
          {feedback('sightings')}
          {data.sightings !== null && sightings.length === 0 && <p className="text-sm leading-6 text-text-secondary">还没有公开的偶遇记录，新的记录通过审核后会出现在这里。</p>}
          <div className="divide-y divide-border">
            {sightings.slice(0, 3).map(sighting => <button key={sighting.id} type="button" disabled={!sighting.cat_id} onClick={() => navigate(`/cats/${sighting.cat_id}`)} className="flex min-h-16 w-full items-center gap-3 rounded-xl px-2 -mx-2 py-2.5 text-left transition-colors hover:bg-surface-2">
              <div className="h-12 w-12 shrink-0 overflow-hidden rounded-xl bg-surface-2">
                {sighting.image_path || sighting.cat?.avatar || sighting.cat_avatar ? <ImageWithShimmer src={sighting.image_path || sighting.cat?.avatar || sighting.cat_avatar} alt={sighting.cat_name || sighting.cat?.name || '偶遇照片'} width={160} sizes="48px" className="h-full w-full" compact /> : <Cat className="m-3 h-6 w-6 text-text-secondary" aria-hidden="true" />}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-text">{sighting.cat_name || sighting.cat?.name || '校园猫猫'}</p>
                <p className="mt-0.5 truncate text-xs text-text-secondary">{sighting.location_name || sighting.location || '地点待补充'}</p>
              </div>
              {sighting.created_at && <time dateTime={sighting.created_at} className="shrink-0 font-specimen text-xs text-text-muted">{sighting.created_at.substring(5, 10)}</time>}
            </button>)}
          </div>
        </section>
        <section aria-labelledby="home-posts-title" className="min-w-0 space-y-3 rounded-2xl tactile-card p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 id="home-posts-title" className="ui-section-title">社区新动态</h2>
            <button type="button" onClick={() => navigate('/community')} className="min-h-11 px-2 text-sm font-medium text-primary hover:underline">去社区<ChevronRight className="ml-0.5 inline h-4 w-4" aria-hidden="true" /></button>
          </div>
          {feedback('posts')}
          {data.posts !== null && posts.length === 0 && <p className="text-sm leading-6 text-text-secondary">这里还没有动态，去社区分享一张猫照吧。</p>}
          <div className="divide-y divide-border">
            {posts.slice(0, 3).map(post => <button key={post.id} type="button" onClick={() => navigate(`/posts/${post.id}`)} className="flex min-h-16 w-full items-start gap-3 rounded-xl px-2 -mx-2 py-2.5 text-left transition-colors hover:bg-surface-2">
              <Avatar user={post.user} size="xs" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-text">{post.user?.nickname || '猫友'}</p>
                <p className="mt-0.5 line-clamp-2 break-words text-sm leading-5 text-text-secondary">{post.content}</p>
              </div>
            </button>)}
          </div>
        </section>
      </div>

      <details className="rounded-2xl tactile-card" onToggle={event => setExtrasOpen(event.currentTarget.open)}>
        <summary className="ui-disclosure px-5"><span><span className="font-semibold text-text">今日任务与猫缘签</span><span className="ml-2 font-normal text-text-secondary">闲暇时来看看</span></span></summary>
        {extrasOpen && <div className="space-y-4 border-t border-border p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-text-secondary">
            {knownStreak && <div className="flex items-center gap-2">连续打卡<StreakBadge streak={data.stats.streak} /></div>}
            <button type="button" onClick={() => navigate('/weekly-report')} className="min-h-11 text-left font-medium text-primary hover:underline">{knownWeekly ? `本周 ${data.weekly.total_sightings} 次偶遇 · ${data.weekly.unique_cats} 只猫` : '查看本周记录'}<ChevronRight className="ml-1 inline h-4 w-4" aria-hidden="true" /></button>
          </div>
          {feedback('stats')}{feedback('weekly')}
          <DailyQuestCard />
          <CatGachaCard onViewCat={catId => navigate(`/cats/${catId}`)} />
        </div>}
      </details>
    </div>
  )
}
