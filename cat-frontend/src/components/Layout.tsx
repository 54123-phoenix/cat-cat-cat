import { lazy, Suspense, useState, useEffect, useCallback, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Outlet, useNavigate, useLocation } from 'react-router-dom'
import { Menu, Bell, Sun, Moon, Search } from 'lucide-react'
import { applyTheme, getStoredTheme } from './ThemeSwitcher'
import TabBar from './TabBar'
import DesktopNav from './DesktopNav'
import Sidebar from './Sidebar'
import CommandPalette from './CommandPalette'
import Toast, { toast } from './Toast'

const CelebrationOverlay = lazy(() => import('./CelebrationOverlay'))
import { useEventStream, type StreamEvent } from '../hooks/useEventStream'
import { LiveDataContext } from '../hooks/useLiveData'
import { ApiError, getUserProfile, getToken, clearToken, setToken, USER_AUTH_EXPIRED } from '../api'
import { useUserStore, updateUser } from '../App'
import Logo from './illustrations/Logo'

const routeTitles: Record<string, string> = {
  '/': '校园猫猫',
  '/map': '猫猫地图',
  '/scan': '拍照识猫',
  '/community': '猫猫社区',
  '/profile': '个人中心',
  '/feed': '偶遇动态',
  '/gallery': '猫猫图库',
  '/collection': '猫猫图鉴',
  '/league': '联赛季榜',
  '/intel': '猫情报 Agent',
  '/notifications': '通知中心',
  '/weekly-report': '校园周报',
  '/wrapped': '年度报告',
  '/routes': '寻猫路线',
  '/badges': '勋章墙',
}

// Routes that render their own prominent PageHeader or h1 hero; suppress duplicate desktop bar title.
const OWN_HEADING_ROUTES = new Set(['/', '/collection', '/scan', '/routes', '/badges', '/community', '/map', '/intel'])

export default function Layout() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [celebration, setCelebration] = useState(null)
  const [isDark, setIsDark] = useState(() => (document.documentElement.dataset.theme || getStoredTheme()) === 'dark')
  const [isDesktop, setIsDesktop] = useState(() => (
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(min-width: 1024px)').matches
      : true
  ))
  const user = useUserStore()
  const navigate = useNavigate()
  const location = useLocation()
  const hasOwnDesktopHeading = OWN_HEADING_ROUTES.has(location.pathname) || location.pathname.startsWith('/cats/') || location.pathname.startsWith('/posts/')
  const AppHeading = hasOwnDesktopHeading ? 'p' : 'h1'
  const queryClient = useQueryClient()
  const [revision, setRevision] = useState(0)
  const [event, setEvent] = useState<StreamEvent | null>(null)
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const refresh = useCallback(() => {
    if (refreshTimer.current) return
    refreshTimer.current = setTimeout(() => {
      refreshTimer.current = null
      if (!getToken()) return
      void queryClient.invalidateQueries()
      setRevision(value => value + 1)
    }, 200)
  }, [queryClient])
  useEffect(() => () => { if (refreshTimer.current) clearTimeout(refreshTimer.current) }, [])

  const getTitle = () => {
    const exact = routeTitles[location.pathname]
    if (exact) return exact
    if (location.pathname.startsWith('/cats/')) return '猫猫档案'
    if (location.pathname.startsWith('/posts/')) return '帖子详情'
    return '猫猫社区'
  }

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
    setSidebarOpen(false)
  }, [location.pathname])

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((open) => !open)
        return
      }
      if (e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const tag = (e.target as HTMLElement | null)?.tagName
        const editable = (e.target as HTMLElement | null)?.isContentEditable
        if (!editable && tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
          e.preventDefault()
          setPaletteOpen(true)
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    const token = getToken()
    if (!token) {
      navigate('/login')
      return undefined
    }
    let cancelled = false
    getUserProfile()
      .then((u) => {
        if (!cancelled && getToken() === token) {
          updateUser(u)
          setToken(token, u)
        }
      })
      .catch((error) => {
        if (!cancelled && error instanceof ApiError && error.status === 401 && (!getToken() || getToken() === token)) {
          clearToken()
          navigate('/login')
        } else if (!cancelled) {
          toast('个人资料暂时无法加载，请稍后重试')
        }
      })
    return () => { cancelled = true }
  }, [revision, navigate])

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined
    const media = window.matchMedia('(min-width: 1024px)')
    const syncDesktop = () => setIsDesktop(media.matches)
    syncDesktop()
    media.addEventListener('change', syncDesktop)
    return () => media.removeEventListener('change', syncDesktop)
  }, [])

  useEffect(() => {
    const syncTheme = () => setIsDark(document.documentElement.dataset.theme === 'dark')
    syncTheme()
    const observer = new MutationObserver(syncTheme)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => observer.disconnect()
  }, [])

  const toggleDarkMode = useCallback(() => {
    const next = isDark ? 'original' : 'dark'
    applyTheme(next, { persist: true })
    setIsDark(next === 'dark')
  }, [isDark])

  const handleLogout = useCallback(() => {
    clearToken()
    queryClient.clear()
    updateUser(null)
    navigate('/login')
  }, [queryClient, navigate])

  useEffect(() => {
    window.addEventListener(USER_AUTH_EXPIRED, handleLogout)
    return () => window.removeEventListener(USER_AUTH_EXPIRED, handleLogout)
  }, [handleLogout])

  const handleEvent = useCallback((payload) => {
    if (!payload || !payload.type) return
    setEvent(payload)
    refresh()
    const data = payload.data || {}
    const nick = data.user_nickname || '有人'
    switch (payload.type) {
      case 'post_new':
        toast(`${nick} 发布了新动态`, { type: 'post_new' })
        break
      case 'comment_new':
        toast(`${nick} 评论了动态`, { type: 'comment_new' })
        break
      case 'like_new':
        toast(`${nick} 赞了动态`, { type: 'like_new' })
        break
      case 'badge_unlock':
        toast(`解锁新勋章！`, { type: 'badge_unlock' })
        setCelebration({ name: data.badge_name || data.name || '新勋章' })
        break
      case 'sighting_confirmed':
        toast(`偶遇记录被确认，等级 ${data.grade || ''}`, { type: 'sighting_confirmed' })
        break
      case 'discovery_reviewed':
        toast(`发现线索已审核`, { type: 'discovery_reviewed' })
        break
      default:
        toast('收到新通知', {})
    }
  }, [refresh])

  useEventStream(handleEvent, { onOpen: refresh, onUnauthorized: handleLogout })

  return (
    <LiveDataContext.Provider value={{ revision, event }}>
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        跳到主要内容
      </a>
      {isDesktop && (
        <DesktopNav
          onOpenSearch={() => setPaletteOpen(true)}
          onOpenMore={() => setSidebarOpen(true)}
          onLogout={handleLogout}
        />
      )}
      <div className="app-column">
      <header className="app-header">
        <button
          type="button"
          onClick={() => setSidebarOpen(true)}
          className="icon-button shrink-0 lg:hidden"
          aria-label="打开菜单"
          aria-expanded={sidebarOpen}
          aria-controls="site-menu"
        >
          <div className="w-9 h-9 rounded-full bg-primary-light flex items-center justify-center overflow-hidden">
            {user?.avatar ? (
              <img src={user.avatar} alt={`${user?.nickname || '用户'}的头像`} className="w-full h-full object-cover" />
            ) : (
              <Menu className="w-5 h-5 text-primary" />
            )}
          </div>
        </button>

        <div className={`flex min-w-0 items-center gap-2 ${hasOwnDesktopHeading ? 'lg:hidden' : ''}`}>
          <span className="shrink-0 lg:hidden"><Logo size={28} /></span>
          <AppHeading className="ui-section-title truncate text-text">{getTitle()}</AppHeading>
        </div>

        {hasOwnDesktopHeading && (
          <div className="hidden lg:flex items-center gap-2 text-xs text-text-muted">
            <span className="font-medium text-text-secondary">复旦校园猫数字档案</span>
            <span aria-hidden="true">/</span>
            <span>{getTitle()}</span>
          </div>
        )}

        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            className="icon-button shrink-0 lg:hidden"
            aria-label="快捷搜索"
            title="快捷搜索"
          >
            <Search className="h-5 w-5 text-text-secondary" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={toggleDarkMode}
            className="icon-button shrink-0"
            aria-label={isDark ? '切换到浅色模式' : '切换到深色模式'}
            title={isDark ? '切换到浅色模式' : '切换到深色模式'}
          >
            {isDark ? <Sun className="h-5 w-5 text-text-secondary" aria-hidden="true" /> : <Moon className="h-5 w-5 text-text-secondary" aria-hidden="true" />}
          </button>
          <button
            type="button"
            onClick={() => navigate('/notifications')}
            className="icon-button shrink-0"
            aria-label="通知中心"
          >
            <Bell className="h-5 w-5 text-text-secondary" aria-hidden="true" />
          </button>
        </div>
      </header>

      {/* Main content */}
      <main id="main-content" tabIndex={-1} className="app-main">
        <Outlet />
      </main>

      <TabBar />
      </div>
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} user={user} onLogout={handleLogout} />
      <CommandPalette
        isOpen={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        isDark={isDark}
        onToggleTheme={toggleDarkMode}
      />
      <Toast />
      {celebration && (
        <Suspense fallback={null}>
          <CelebrationOverlay
            badgeName={celebration.name}
            onClose={() => setCelebration(null)}
          />
        </Suspense>
      )}
    </div>
    </LiveDataContext.Provider>
  )
}
