import { NavLink } from 'react-router-dom'
import { Home, BookOpen, Camera, MapPin, MessageSquare, User, Route, Bot, Award, Trophy, Shield } from 'lucide-react'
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

export default function DesktopNav() {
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

      <NavLink to="/scan" className="btn btn-primary mt-6 w-full shrink-0 gap-2 shadow-card hover:shadow-card-hover">
        <Camera size={18} aria-hidden="true" />
        拍照识猫
      </NavLink>

      <nav aria-label="主要导航" className="mt-5 space-y-1">
        {primaryLinks.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => 'rail-link' + (isActive ? ' is-active' : '')}>
            <Icon size={19} aria-hidden="true" />
            <span className="truncate">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="mt-5 border-t border-border pt-4">
        <p className="px-3.5 pb-1.5 text-xs font-medium text-text-muted">校园探索</p>
        <nav aria-label="探索与服务" className="space-y-1">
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

      <p className="mt-auto pt-6 text-xs leading-5 text-text-secondary">
        保持距离，温柔记录。<br />
        让每一次偶遇成为了解。
      </p>
    </aside>
  )
}
