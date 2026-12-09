import { useEffect, useState } from 'react'
import { useLiveData } from '../hooks/useLiveData'
import { useNavigate } from 'react-router-dom'
import { User, Award, MapPin, Cat, PawPrint, Heart, Sparkles, Camera, Compass, CheckCircle2, ShieldCheck, Pencil, RefreshCw } from 'lucide-react'
import CatCard from '../components/CatCard'
import BadgeCard from '../components/BadgeCard'
import EmptyState from '../components/EmptyState'
import ThemeSwitcher from '../components/ThemeSwitcher'
import { getUserProfile, getCats, getFollowedCats, getEncounteredCatIds, getStoredUser, setStoredUser, getMyStats, getCollectibles, updateUserProfile, uploadUserAvatar } from '../api'
import { BADGE_DISPLAY } from '../constants/badges'
import StreakBadge from '../components/StreakBadge'
import ContributionTitles from '../components/ContributionTitles'
import ImageWithShimmer from '../components/ImageWithShimmer'
import type { Collectible } from '../types'

export default function Profile() {
  const { revision } = useLiveData()
  const [user, setUser] = useState(null)
  const [cats, setCats] = useState([])
  const [encounteredIds, setEncounteredIds] = useState<number[] | null>(null)
  const [followedCats, setFollowedCats] = useState([])
  const [badges, setBadges] = useState([])
  const [myStats, setMyStats] = useState(null)
  const [collectibles, setCollectibles] = useState<Collectible[]>([])
  const [loading, setLoading] = useState(true)
  const [authError, setAuthError] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [editingProfile, setEditingProfile] = useState(false)
  const [draftNickname, setDraftNickname] = useState('')
  const [avatarFile, setAvatarFile] = useState(null)
  const [avatarPreview, setAvatarPreview] = useState('')
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileMessage, setProfileMessage] = useState('')
  const navigate = useNavigate()

  useEffect(() => {
    let cancelled = false
    const storedUser = getStoredUser()
    if (!storedUser) {
      setAuthError(true)
      setLoading(false)
      return undefined
    }
    setLoadError('')
    Promise.all([
      getUserProfile(),
      getCats().catch(() => []),
      getFollowedCats().catch(() => []),
      getMyStats().catch(() => null),
      getCollectibles().catch(() => ({ collectibles: [], total: 0 })),
      getEncounteredCatIds().catch(() => null),
    ])
      .then(([userData, catsData, followedData, statsData, collData, encounteredData]) => {
        if (cancelled) return
        setUser(userData)
        setCats(Array.isArray(catsData) ? catsData : [])
        setFollowedCats(Array.isArray(followedData) ? followedData : [])
        setBadges(userData.badges || [])
        setMyStats(statsData)
        setCollectibles(collData.collectibles || [])
        setEncounteredIds(Array.isArray(encounteredData) ? encounteredData : null)
      })
      .catch((err) => {
        if (cancelled) return
        if (err.status === 401 || err.message?.includes('401') || err.message?.includes('Not authenticated')) {
          setAuthError(true)
        } else {
          setLoadError(err?.message || '个人资料暂时无法加载，请稍后重试。')
        }
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [revision, attempt])

  useEffect(() => {
    return () => {
      if (avatarPreview?.startsWith('blob:')) URL.revokeObjectURL(avatarPreview)
    }
  }, [avatarPreview])

  function openProfileEditor() {
    setDraftNickname(user?.nickname || '')
    setAvatarFile(null)
    setAvatarPreview(user?.avatar || '')
    setProfileMessage('')
    setEditingProfile(true)
  }

  function handleAvatarChange(event) {
    const file = event.target.files?.[0]
    if (!file) return
    setAvatarFile(file)
    setAvatarPreview(URL.createObjectURL(file))
  }

  async function saveProfile() {
    const nickname = draftNickname.trim()
    if (!nickname) {
      setProfileMessage('昵称不能为空')
      return
    }
    setProfileSaving(true)
    setProfileMessage('')
    try {
      let nextUser = user
      if (avatarFile) {
        nextUser = await uploadUserAvatar(avatarFile)
      }
      if (nickname !== nextUser?.nickname) {
        nextUser = await updateUserProfile({ nickname })
      }
      setUser(nextUser)
      setStoredUser(nextUser)
      setEditingProfile(false)
    } catch (error) {
      setProfileMessage(error.message || '资料保存失败，请稍后重试')
    } finally {
      setProfileSaving(false)
    }
  }

  if (authError) {
    return (
      <div className="space-y-5 p-4">
        <div className="card p-8 text-center space-y-4">
          <div className="w-16 h-16 mx-auto rounded-full bg-primary-light flex items-center justify-center">
            <User className="w-8 h-8 text-primary" />
          </div>
          <h2 className="text-lg font-bold text-text">请先登录</h2>
          <p className="text-sm text-text-secondary">登录后查看个人资料、勋章和猫档案</p>
          <button
            onClick={() => navigate('/login')}
            className="px-6 py-2.5 rounded-full bg-primary text-on-primary font-medium"
          >
            去登录
          </button>
        </div>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="space-y-4 p-4">
        <div className="card p-6 space-y-4">
          <div className="flex items-center gap-4">
            <div className="w-16 h-16 rounded-full skeleton" />
            <div className="space-y-2 flex-1">
              <div className="h-5 w-32 skeleton" />
              <div className="h-4 w-24 skeleton" />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4 pt-4 border-t border-border">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-16 skeleton" />
            ))}
          </div>
        </div>
        <div className="h-24 skeleton" />
        <div className="grid grid-cols-2 gap-4">
          {[1, 2].map((i) => (
            <div key={i} className="h-40 skeleton" />
          ))}
        </div>
      </div>
    )
  }

  const encounteredCount = encounteredIds !== null ? encounteredIds.length : null
  const earnedBadges = badges.filter((b) => b.earned)
  const badgeStats = user?.stats || {}
  const totalBadges = badgeStats.total_badges || 12
  const contributionBreakdown = badgeStats.contribution_breakdown || myStats?.contribution_breakdown || []
  const contributionScore = badgeStats.contribution_score || myStats?.contribution_score || 0
  const primaryContribution = contributionBreakdown.find((item) => item.key === (badgeStats.primary_contribution || myStats?.primary_contribution))
  const contributionIcons = {
    photography: Camera,
    discovery: Compass,
    map: MapPin,
    confirmation: CheckCircle2,
    guardian: ShieldCheck,
  }

  function badgeSummary() {
    const count = earnedBadges.length
    if (count === 0) return '快去完成任务获得勋章吧'
    if (count === totalBadges) return '全部收集完成！'
    return `已获得 ${count}/${totalBadges}`
  }

  return (
    <div className="space-y-5">
      {loadError && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface-2 p-4 text-sm text-text">
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
            className="btn btn-ghost min-h-11 shrink-0 gap-1.5"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            重试加载
          </button>
        </div>
      )}
      {/* User Info */}
      <div className="card p-0 overflow-hidden relative">
        <button
          type="button"
          onClick={openProfileEditor}
          className="absolute right-3 top-3 inline-flex min-h-11 items-center gap-1.5 rounded-full bg-surface-1 px-3.5 text-xs font-semibold text-primary shadow-card border border-border"
        >
          <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
          编辑资料
        </button>
        <div className="h-28 bg-gradient-to-r from-primary to-primary-hover rounded-b-3xl" />
        <div className="px-5 pb-5">
          <div className="flex items-start gap-4">
            <div className="-mt-10 w-20 h-20 rounded-full bg-primary-light flex items-center justify-center shrink-0 overflow-hidden ring-4 ring-card shadow-md">
              {user?.avatar ? (
                <ImageWithShimmer src={user.avatar} alt={`${user?.nickname || '用户'}的头像`} className="w-full h-full" loading="lazy" compact />
              ) : (
                <User className="w-8 h-8 text-primary" />
              )}
            </div>
            <div className="min-w-0 flex-1 pt-3 pb-1">
              <h2 className="text-2xl font-extrabold text-text truncate">
                {user?.nickname || '猫猫爱好者'}
              </h2>
              <p className="text-text-secondary text-sm">
                {encounteredCount !== null
                  ? cats.length > 0
                    ? `已相遇 ${encounteredCount} / ${cats.length} 只校园猫猫`
                    : `已相遇 ${encounteredCount} 只校园猫猫`
                  : cats.length > 0
                    ? `校园图鉴共收录 ${cats.length} 只猫猫`
                    : '还没有认识的猫猫'}
              </p>
              {myStats && (
                <div className="mt-1.5">
                  <StreakBadge streak={myStats.streak || 0} />
                </div>
              )}
            </div>
          </div>

          {/* Stats */}
          <div className="grid grid-cols-3 gap-3 mt-4 pt-4 border-t border-border">
            <div className="text-center">
              <div className="flex justify-center mb-1">
                <Award className="w-4 h-4 text-primary" />
              </div>
              <p className="font-bold text-text text-display-lg">{badgeStats.sightings || 0}</p>
              <p className="text-caption text-text-muted">偶遇次数</p>
            </div>
            <div className="text-center">
              <div className="flex justify-center mb-1">
                <MapPin className="w-4 h-4 text-primary" />
              </div>
              <p className="font-bold text-text text-display-lg">{badgeStats.locations_count || 0}</p>
              <p className="text-caption text-text-muted">出没地点</p>
            </div>
            <div className="text-center">
              <div className="flex justify-center mb-1">
                <Award className="w-4 h-4 text-primary" />
              </div>
              <p className="font-bold text-text text-display-lg">{badgeStats.badges_count || 0}</p>
              <p className="text-caption text-text-muted">勋章</p>
            </div>
          </div>
        </div>
      </div>

      {editingProfile && (
        <div className="card p-4 space-y-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-bold text-text">编辑个人资料</h3>
              <p className="text-xs text-text-secondary mt-1">换一张头像，或调整社区里显示的昵称</p>
            </div>
            <button onClick={() => setEditingProfile(false)} className="text-sm font-medium text-text-secondary">
              取消
            </button>
          </div>

          <div className="flex items-center gap-4">
            <label className="relative block h-20 w-20 shrink-0 cursor-pointer overflow-hidden rounded-full bg-primary-light ring-1 ring-border">
              {avatarPreview ? (
                <img src={avatarPreview} alt="头像预览" className="h-full w-full object-cover" />
              ) : (
                <span className="flex h-full w-full items-center justify-center">
                  <User className="h-8 w-8 text-primary" />
                </span>
              )}
              <span className="absolute inset-x-0 bottom-0 bg-stone-950/60 py-1 text-center text-[10px] font-medium text-white">
                更换
              </span>
              <input type="file" accept="image/*" className="hidden" onChange={handleAvatarChange} />
            </label>

            <label className="block min-w-0 flex-1">
              <span className="text-xs font-medium text-text-secondary">昵称</span>
              <input
                value={draftNickname}
                maxLength={50}
                onChange={(event) => setDraftNickname(event.target.value)}
                className="ui-input mt-1"
                placeholder="输入你的昵称"
              />
            </label>
          </div>

          {profileMessage && (
            <p className="rounded-xl border border-danger bg-surface-2 px-3 py-2 text-xs font-medium text-danger">{profileMessage}</p>
          )}

          <button
            onClick={saveProfile}
            disabled={profileSaving}
            className="w-full rounded-full bg-primary px-4 py-3 text-sm font-semibold text-on-primary disabled:opacity-60"
          >
            {profileSaving ? '保存中...' : '保存资料'}
          </button>
        </div>
      )}

      {/* Settings: theme */}
      <div className="card p-4">
        <ThemeSwitcher />
      </div>

      <ContributionTitles variant="full" />

      {collectibles.length > 0 && (
        <div className="card p-4">
          <h3 className="text-lg font-bold text-text mb-3 flex items-center gap-2">
            🎁 我的收藏品 <span className="text-sm text-text-secondary font-normal">({collectibles.length})</span>
          </h3>
          <div className="grid grid-cols-2 gap-2">
            {collectibles.map((c) => (
              <div key={c.id} className="rounded-xl border border-border bg-surface-2 p-3">
                <div className="text-2xl text-center mb-1">{c.emoji || '🎁'}</div>
                <div className="text-xs font-medium text-center text-text">{c.display_name}</div>
                <div className="text-[10px] text-text-secondary text-center mt-0.5">
                  {new Date(c.created_at).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {contributionBreakdown.length > 0 && (
        <div className="card p-4 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs text-text-muted font-medium">猫猫贡献画像</p>
              <h3 className="text-lg font-bold text-text mt-1">
                {primaryContribution ? `${primaryContribution.label}型贡献者` : '校园猫猫贡献者'}
              </h3>
              <p className="text-xs text-text-secondary mt-1">
                {primaryContribution?.description || '记录、确认、分享与守护都会变成可见贡献'}
              </p>
            </div>
            <div className="text-right shrink-0">
              <p className="text-2xl font-extrabold text-primary">{contributionScore}</p>
              <p className="text-[11px] text-text-muted">贡献分</p>
            </div>
          </div>

          <div className="space-y-3">
            {contributionBreakdown.map((item) => {
              const Icon = contributionIcons[item.key] || Award
              const progress = Math.min(100, Math.round(((item.current || 0) / Math.max(item.target || 1, 1)) * 100))
              return (
                <div key={item.key} className="space-y-1.5">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <Icon className="w-4 h-4 text-primary shrink-0" />
                      <span className="text-sm font-medium text-text truncate">{item.label}</span>
                    </div>
                    <span className="text-xs font-bold text-text-secondary shrink-0">{item.score} 分</span>
                  </div>
                  <div className="h-2 rounded-full bg-stone-100 overflow-hidden">
                    <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${progress}%` }} />
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      <button
        onClick={() => navigate('/wrapped')}
        className="w-full card p-4 flex items-center gap-3 active:scale-95 transition-transform"
      >
        <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-primary to-primary-hover flex items-center justify-center">
          <Sparkles className="w-6 h-6 text-on-primary" />
        </div>
        <div className="flex-1 text-left">
          <p className="font-bold text-text">年度猫猫报告</p>
          <p className="text-xs text-text-secondary">查看你的年度寻猫总结</p>
        </div>
        <span className="text-primary">›</span>
      </button>

      {/* Badge Wall */}
      <div className="space-y-3">
        <button
          type="button"
          onClick={() => navigate('/badges')}
          className="w-full min-h-11 flex items-center justify-between rounded-xl px-1 hover:bg-surface-2 transition-colors"
        >
          <h3 className="text-lg font-bold text-text flex items-center gap-2">
            <Award className="w-5 h-5 text-primary" />
            勋章墙
          </h3>
          <span className="text-sm text-primary font-medium">
            {badgeSummary()} ›
          </span>
        </button>

        {earnedBadges.length > 0 ? (
          <div className="flex gap-2 overflow-x-auto scrollbar-none pb-1">
            {earnedBadges.slice(0, 8).map((b) => {
              const def = BADGE_DISPLAY[b.badge_key] || { name: b.badge_key }
              return (
                <BadgeCard
                  key={b.badge_key}
                  badge={def}
                  earned={true}
                  size="sm"
                />
              )
            })}
            {earnedBadges.length > 8 && (
              <button
                type="button"
                onClick={() => navigate('/badges')}
                className="flex-shrink-0 w-16 h-16 rounded-xl bg-surface-2 border border-border flex items-center justify-center text-xs text-text-secondary font-medium"
              >
                +{earnedBadges.length - 8}
              </button>
            )}
          </div>
        ) : (
          <EmptyState
            icon={PawPrint}
            title="还没有获得勋章"
            description="去社区发帖或记录偶遇来获取吧"
          />
        )}

        {/* Unearned preview */}
        {earnedBadges.length > 0 && earnedBadges.length < totalBadges && (
          <div className="flex gap-2 overflow-x-auto scrollbar-none pb-1">
            {badges.filter((b) => !b.earned).slice(0, 4).map((b) => {
              const def = BADGE_DISPLAY[b.badge_key] || { name: b.badge_key }
              return (
                <BadgeCard
                  key={b.badge_key}
                  badge={def}
                  earned={false}
                  size="sm"
                />
              )
            })}
          </div>
        )}
      </div>

      {/* Cat Collection */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-bold text-text">
            我的猫档案
          </h3>
          <span className="text-sm text-text-secondary font-medium">
            {cats.length}
          </span>
        </div>

        {cats.length > 0 ? (
          <div className="grid grid-cols-2 gap-4">
            {cats.map((cat) => (
              <CatCard key={cat.id} cat={cat} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={Cat}
            title="还没有解锁猫猫"
            description="去首页拍照，发现校园里的猫吧！"
          />
        )}
      </div>

      {/* Followed Cats */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-bold text-text">
            关注的猫猫
          </h3>
          <span className="text-sm text-text-secondary font-medium">
            {followedCats.length}
          </span>
        </div>

        {followedCats.length > 0 ? (
          <div className="flex gap-3 overflow-x-auto scrollbar-none -mx-4 px-4 pb-2">
            {followedCats.map((cat) => (
              <button
                key={cat.id}
                onClick={() => navigate(`/cats/${cat.cat_id}`)}
                className="flex-shrink-0 w-20 text-center space-y-2"
              >
                <div className="w-20 h-20 rounded-2xl bg-primary-light flex items-center justify-center overflow-hidden mx-auto">
                  {cat.cat_avatar ? (
                    <ImageWithShimmer src={cat.cat_avatar} alt={cat.cat_name || '猫猫'} loading="lazy" className="w-full h-full" compact />
                  ) : (
                    <Cat className="w-6 h-6 text-primary/30" />
                  )}
                </div>
                <p className="text-xs font-medium text-text truncate">{cat.cat_name}</p>
              </button>
            ))}
          </div>
        ) : (
          <EmptyState
            icon={Heart}
            title="还没有关注的猫猫"
            description="去猫猫档案页关注你喜欢的猫吧"
          />
        )}
      </div>
    </div>
  )
}
