import { NavLink } from 'react-router-dom'
import { Home, BookOpen, Camera, MapPin, MessageSquare, User, Route, Bot, Award, Trophy, Shield, Search, LogOut, MoreHorizontal } from 'lucide-react'
import Logo from './illustrations/Logo'
import { useUserStore } from '../App'

const primaryLinks = [
  { to: '/', label: '校园首页', icon: Home },
  { to: '/collection', label: '猫猫图鉴', icon: BookOpen },
  { to: '/map', label: '猫猫地图', icon: MapPin },
  { to: '/routes', label: '寻猫路线', icon: Route },
  { to: '/community', label: '猫友社区', icon: MessageSquare },
  { to: '/profile', label: '个人中心', icon: User },
]

const featureLinks = [
  { to: '/intel', label: '猫情报 Agent', icon: Bot },
  { to: '/badges', label: '勋章护照', icon: Award },
  { to: '/league', label: '联赛季榜', icon: Trophy },
]

interface DesktopNavProps {
  onOpenSearch?: () => void
  onOpenMore?: () => void
  onLogout?: () => void
}

export default function DesktopNav({ onOpenSearch, onOpenMore, onLogout }: DesktopNavProps) {
  const user = useUserStore()
  const isStaff = user?.role === 'admin' || user?.role === 'reviewer'

  return (
    <aside className="desktop-rail">
      <NavLink to="/" className="rail-brand" aria-label="猫猫社区首页">
        <Logo size={38} />
        <span className="min-w-0">
          <strong className="block truncate tracking-tight">猫猫社区</strong>
          <span className="block truncate text-xs font-normal text-text-secondary">复旦校园猫数字档案</span>
        </span>
      </NavLink>

      <div className="mt-5 space-y-2">
        <NavLink to="/scan" className="btn btn-primary w-full shrink-0 gap-2 shadow-card hover:shadow-card-hover">
          <Camera size={18} aria-hidden="true" />
          拍照识猫
        </NavLink>

        {onOpenSearch && (
          <button
            type="button"
            onClick={onOpenSearch}
            className="flex min-h-10 w-full items-center justify-between gap-2 rounded-xl border border-border bg-surface-1 px-3 py-2 text-xs text-text-secondary transition-colors hover:border-primary/35 hover:text-text"
            aria-label="打开快捷搜索（Ctrl+K）"
          >
            <span className="inline-flex min-w-0 items-center gap-2">
              <Search className="h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
              <span className="truncate">搜索猫猫或功能…</span>
            </span>
            <kbd className="shrink-0 rounded border border-border bg-surface-2 px-1.5 py-0.5 font-specimen text-[10px] text-text-muted">⌘K</kbd>
          </button>
        )}
      </div>

      <nav aria-label="主要导航" className="mt-4 space-y-0.5">
        {primaryLinks.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => 'rail-link' + (isActive ? ' is-active' : '')}>
            <Icon size={18} aria-hidden="true" />
            <span className="truncate">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="mt-4 border-t border-border pt-3.5">
        <p className="px-3.5 pb-1 text-xs font-medium text-text-muted">校园探索</p>
        <nav aria-label="探索与服务" className="space-y-0.5">
          {featureLinks.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className={({ isActive }) => 'rail-link' + (isActive ? ' is-active' : '')}>
              <Icon size={18} aria-hidden="true" />
              <span className="truncate">{label}</span>
            </NavLink>
          ))}
          {isStaff && (
            <NavLink to="/admin" className={({ isActive }) => 'rail-link' + (isActive ? ' is-active' : '')}>
              <Shield size={18} aria-hidden="true" />
              <span className="truncate">猫协管理端</span>
            </NavLink>
          )}
        </nav>
      </div>

      <div className="mt-auto pt-5">
        <div className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface-1 p-2.5">
          <NavLink to="/profile" className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg p-1 hover:bg-surface-2 transition-colors">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-full bg-primary-light text-xs font-bold text-primary">
              {user?.avatar ? (
                <img src={user.avatar} alt={`${user?.nickname || '用户'}的头像`} className="h-full w-full object-cover" />
              ) : (
                (user?.nickname || '猫').slice(0, 1)
              )}
            </div>
            <div className="min-w-0">
              <p className="truncate text-xs font-semibold text-text">{user?.nickname || '校园猫友'}</p>
              <p className="truncate text-[11px] text-text-muted">
                {user?.role === 'admin' ? '管理员' : user?.role === 'reviewer' ? '猫协审核员' : '复旦猫友'}
              </p>
            </div>
          </NavLink>
          <div className="flex shrink-0 items-center gap-0.5">
            {onOpenMore && (
              <button
                type="button"
                onClick={onOpenMore}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-2 hover:text-text"
                aria-label="更多功能"
                title="更多功能"
              >
                <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
              </button>
            )}
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-2 hover:text-danger"
                aria-label="退出登录"
                title="退出登录"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </div>
    </aside>
  )
}
