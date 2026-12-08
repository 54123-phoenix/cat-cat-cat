import { useEffect, useState } from 'react'
import { useLiveData } from '../hooks/useLiveData'
import { CheckCheck, Heart, MessageCircle, PawPrint, Award } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import EmptyState from '../components/EmptyState'
import { getNotifications, markNotificationRead, markAllNotificationsRead } from '../api'

const TYPE_ICONS = {
  post_like: Heart,
  post_comment: MessageCircle,
  discovery: PawPrint,
  badge: Award,
  cat_update: PawPrint,
}

export default function Notifications() {
  const { revision } = useLiveData()
  const [notifications, setNotifications] = useState([])
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let cancelled = false
    getNotifications({ limit: 50 })
      .then((data) => {
        if (cancelled) return
        setNotifications(Array.isArray(data) ? data : [])
        setLoadState('ready')
      })
      .catch(() => { if (!cancelled) setLoadState('error') })
    return () => { cancelled = true }
  }, [revision, retry])

  async function handleMarkRead(id) {
    try {
      await markNotificationRead(id)
      setNotifications((prev) => prev.map((n) => n.id === id ? { ...n, is_read: true } : n))
    } catch (e) { console.error(e) }
  }

  async function handleMarkAllRead() {
    try {
      await markAllNotificationsRead()
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
    } catch (e) { console.error(e) }
  }

  function isUnread(notification) {
    return notification.is_read === false || notification.is_read === 'no'
  }

  const unreadCount = notifications.filter(isUnread).length

  return (
    <div className="min-h-screen bg-warm-50">
      <PageHeader
        title="通知"
        subtitle={loadState === 'ready' ? (unreadCount > 0 ? `${unreadCount} 条未读` : '全部已读') : undefined}
        action={unreadCount > 0 ? (
          <button onClick={handleMarkAllRead} className="text-xs text-primary font-medium flex items-center gap-1">
            <CheckCheck className="w-3.5 h-3.5" />
            全部已读
          </button>
        ) : null}
      />

      <div className="p-4 space-y-2">
        {loadState === 'loading' && (
          <div role="status" className="space-y-2">
            <span className={notifications.length ? 'text-sm text-text-secondary' : 'sr-only'}>正在加载通知…</span>
            {notifications.length === 0 && [1, 2, 3].map((i) => <div key={i} className="h-16 skeleton" />)}
          </div>
        )}
        {loadState === 'error' && (
          <EmptyState
            title="通知加载失败"
            onRetry={() => {
              setLoadState('loading')
              setRetry(value => value + 1)
            }}
          />
        )}
        {notifications.length > 0 ? (
          notifications.map((n) => {
            const IconComp = TYPE_ICONS[n.type] || Heart
            return (
            <div
              key={n.id}
              onClick={() => isUnread(n) && handleMarkRead(n.id)}
              className={`card flex items-start gap-3 cursor-pointer transition-opacity ${
                isUnread(n) ? 'bg-primary-light/50 border-primary-light' : 'opacity-60'
              }`}
            >
              <div className="w-8 h-8 rounded-full bg-primary-light/60 flex items-center justify-center shrink-0 mt-0.5">
                <IconComp className="w-4 h-4 text-primary" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-text">{n.title}</p>
                {n.content && <p className="text-xs text-text-secondary mt-0.5">{n.content}</p>}
                <p className="text-xs text-text-muted mt-1">{n.created_at || ''}</p>
              </div>
            </div>
          )
          })
        ) : loadState === 'ready' && (
          <EmptyState
            icon={MessageCircle}
            title="还没有通知"
            description="当有人点赞或评论你的帖子时会通知你"
          />
        )}
      </div>
    </div>
  )
}
