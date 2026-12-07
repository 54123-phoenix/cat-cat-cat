import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Camera, BookOpen, Bot } from 'lucide-react'
import { login, register, setToken } from '../api'
import Logo from '../components/illustrations/Logo'
import Wordmark from '../components/illustrations/Wordmark'
import MascotCat from '../components/MascotCat'

const HIGHLIGHTS = [
  { icon: Camera, title: '拍照识猫 · 透明核对', desc: 'YOLO 检测与 DINOv3 特征检索，人工核对后再记录偶遇。' },
  { icon: BookOpen, title: '数字档案 · 图鉴追踪', desc: '聚合校园猫档案、出没时段、照片墙与猫协健康记录。' },
  { icon: Bot, title: '猫情报与校园地图', desc: '基于已审核观测回答寻猫路线与出没点位问题。' },
]

export default function Login({ onLogin }) {
  const navigate = useNavigate()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [form, setForm] = useState({ username: '', password: '', nickname: '' })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const fn = mode === 'login' ? login : register
      const data = mode === 'login'
        ? { username: form.username, password: form.password }
        : { username: form.username, password: form.password, nickname: form.nickname }
      const res = await fn(data)
      setToken(res.token, res.user)
      onLogin(res.user)
      navigate('/')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const switchMode = (next: 'login' | 'register') => {
    setMode(next)
    setError('')
  }

  return (
    <div className="min-h-dvh bg-surface-2 flex items-center justify-center px-4 py-6 sm:px-6 lg:px-10">
      <div className="w-full max-w-[460px] lg:max-w-5xl lg:grid lg:grid-cols-[1.08fr_0.92fr] overflow-hidden rounded-2xl border border-border bg-surface-1 shadow-e3">
        {/* Brand showcase panel */}
        <section className="relative overflow-hidden bg-gradient-to-br from-[#0E419C] via-[#0B3580] to-[#08255C] px-6 py-8 text-white sm:px-8 lg:flex lg:flex-col lg:justify-between lg:p-10">
          <div className="relative z-10 space-y-6">
            <div className="flex items-center gap-3.5">
              <Logo size={54} />
              <div className="min-w-0">
                <Wordmark size={24} className="block" />
                <h1 className="mt-1 text-2xl font-bold tracking-tight text-white lg:text-3xl">复旦猫猫社区</h1>
              </div>
            </div>

            <p className="max-w-md text-sm leading-6 text-white/85 lg:text-base lg:leading-7">
              {mode === 'login'
                ? '校园猫猫的数字档案、偶遇记录与交流社区。让每一只校园猫被温柔看见。'
                : '加入复旦猫猫社区，一起完善校园猫数字档案与偶遇地图。'}
            </p>

            <ul className="hidden space-y-3.5 pt-2 lg:block">
              {HIGHLIGHTS.map(({ icon: Icon, title, desc }) => (
                <li key={title} className="flex items-start gap-3 rounded-xl border border-white/15 bg-white/10 px-4 py-3">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/15 text-white">
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-white">{title}</p>
                    <p className="mt-0.5 text-xs leading-5 text-white/80">{desc}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <div className="relative z-10 mt-6 hidden items-end justify-between border-t border-white/15 pt-5 lg:flex">
            <p className="text-xs leading-5 text-white/75">
              保持距离，温柔记录。<br />
              复旦校园猫数字档案与社区
            </p>
            <MascotCat size={96} className="shrink-0 drop-shadow-md" />
          </div>
        </section>

        {/* Auth form panel */}
        <section className="flex flex-col justify-center bg-surface-1 p-6 sm:p-8 lg:p-10">
          <div className="mx-auto w-full max-w-sm space-y-6">
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-1 rounded-xl bg-surface-2 p-1 border border-border" role="tablist" aria-label="登录或注册">
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'login'}
                  onClick={() => switchMode('login')}
                  className={`min-h-11 rounded-lg text-sm font-semibold transition-colors ${mode === 'login' ? 'bg-surface-1 text-primary shadow-card' : 'text-text-secondary hover:text-text'}`}
                >
                  账号登录
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'register'}
                  onClick={() => switchMode('register')}
                  className={`min-h-11 rounded-lg text-sm font-semibold transition-colors ${mode === 'register' ? 'bg-surface-1 text-primary shadow-card' : 'text-text-secondary hover:text-text'}`}
                >
                  注册账号
                </button>
              </div>

              <div className="space-y-1">
                <h2 className="text-xl font-bold text-text">
                  {mode === 'login' ? '欢迎回来' : '创建新账号'}
                </h2>
                <p className="text-sm text-text-secondary">
                  {mode === 'login' ? '登录后可拍照识猫、收藏图鉴与发帖交流' : '填写基础信息，立即加入校园猫友社区'}
                </p>
              </div>
            </div>

            {error && (
              <div role="alert" className="rounded-xl border border-danger bg-danger/5 px-4 py-3 text-sm font-medium text-danger">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <label className="block space-y-1.5">
                <span className="block text-sm font-medium text-text">用户名</span>
                <input
                  type="text"
                  autoComplete="username"
                  placeholder="请输入用户名"
                  value={form.username}
                  onChange={(e) => setForm({ ...form, username: e.target.value })}
                  className="ui-input"
                  required
                />
              </label>

              <label className="block space-y-1.5">
                <span className="block text-sm font-medium text-text">密码</span>
                <input
                  type="password"
                  autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                  placeholder="请输入密码"
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  className="ui-input"
                  required
                />
              </label>

              {mode === 'register' && (
                <label className="block space-y-1.5">
                  <span className="block text-sm font-medium text-text">昵称</span>
                  <input
                    type="text"
                    autoComplete="nickname"
                    placeholder="希望猫友如何称呼你"
                    value={form.nickname}
                    onChange={(e) => setForm({ ...form, nickname: e.target.value })}
                    className="ui-input"
                    required
                  />
                </label>
              )}

              <button type="submit" disabled={loading} className="btn btn-primary w-full min-h-12 text-base font-semibold shadow-card hover:shadow-card-hover">
                {loading ? '处理中…' : mode === 'login' ? '登录社区' : '完成注册'}
              </button>
            </form>

            <p className="text-center text-sm text-text-secondary">
              {mode === 'login' ? '还没有账号？' : '已有账号？'}
              <button
                type="button"
                onClick={() => switchMode(mode === 'login' ? 'register' : 'login')}
                className="ml-1 font-semibold text-primary hover:underline"
              >
                {mode === 'login' ? '去注册' : '去登录'}
              </button>
            </p>
          </div>
        </section>
      </div>
    </div>
  )
}
