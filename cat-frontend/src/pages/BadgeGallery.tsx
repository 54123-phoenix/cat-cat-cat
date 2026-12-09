import { useEffect, useState } from 'react'
import { useLiveData } from '../hooks/useLiveData'
import PageHeader from '../components/PageHeader'
import EmptyState from '../components/EmptyState'
import BadgeIcon from '../components/BadgeIcon'
import CatPassport from '../components/CatPassport'
import { getBadges } from '../api'
import { Medal, RefreshCw } from 'lucide-react'
import { SERIES_LABEL } from '../constants/badges'

export default function BadgeGallery() {
  const { revision } = useLiveData()
  const [badges, setBadges] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError('')
    getBadges()
      .then((data) => {
        if (!cancelled && Array.isArray(data)) setBadges(data)
      })
      .catch((error) => {
        if (!cancelled) setLoadError(error instanceof Error ? error.message : '勋章数据暂时无法加载，请稍后重试。')
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [revision, attempt])

  const grouped: Record<string, any[]> = {}
  badges.forEach((b) => {
    const series = b.series || 'special'
    if (!grouped[series]) grouped[series] = []
    grouped[series].push(b)
  })

  const earned = badges.filter((b) => b.earned).length
  const total = badges.length

  return (
    <div className="space-y-5">
      <PageHeader
        title="勋章库"
        subtitle={loading ? '加载中…' : loadError && badges.length === 0 ? '加载失败' : `已获得 ${earned}/${total}`}
      />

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

      {loading ? (
        <div className="space-y-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="space-y-2">
              <div className="h-5 w-24 skeleton" />
              {[1, 2, 3].map((j) => (
                <div key={j} className="h-16 skeleton" />
              ))}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-6">
          {Object.entries(grouped).map(([seriesKey, items]) => {
            const info = SERIES_LABEL[seriesKey] || { name: seriesKey, Icon: Medal }
            const SeriesIcon = info.Icon
            return (
              <section key={seriesKey} className="space-y-3">
                <h2 className="font-bold text-text flex items-center gap-2">
                  <span className="w-7 h-7 rounded-full bg-primary-light flex items-center justify-center">
                    <SeriesIcon className="w-4 h-4 text-primary" />
                  </span>
                  {info.name}
                </h2>
                <div className="space-y-2.5">
                  {items.map((badge) => {
                    const isEarned = badge.earned
                    const pct = badge.progress_total > 0
                      ? Math.round((badge.progress_current / badge.progress_total) * 100)
                      : 0

                    return (
                      <div
                        key={badge.badge_key}
                        className={`rounded-2xl border p-4 flex items-center gap-4 transition-all ${
                          isEarned
                            ? 'bg-primary-light border-border shadow-card'
                            : 'bg-surface-1 border-border'
                        }`}
                      >
                        <div className={`w-16 h-16 rounded-2xl flex items-center justify-center shrink-0 ring-1 ${
                          isEarned ? 'bg-surface-1 text-primary ring-border' : 'bg-surface-2 text-text-muted ring-border'
                        }`}>
                          <BadgeIcon series={badge.series || badge.type || badge.category || 'default'} size={54} earned={isEarned} />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-sm text-text">
                              {badge.name}
                            </span>
                            {isEarned ? (
                              <span className="text-xs text-success font-semibold shrink-0">已获得</span>
                            ) : (
                              <span className="rounded-full border border-border bg-surface-2 px-2 py-0.5 text-xs font-medium text-text-secondary shrink-0">未获得</span>
                            )}
                          </div>
                          <p className="text-xs text-text-secondary mt-0.5">
                            {badge.condition_text}
                          </p>
                          {!isEarned && badge.progress_total > 1 && (
                            <div className="mt-1.5 flex items-center gap-2">
                              <div className="flex-1 h-2 bg-surface-3 rounded-full overflow-hidden">
                                <div
                                  className="h-full bg-primary rounded-full transition-all duration-700"
                                  style={{ width: `${pct}%` }}
                                />
                              </div>
                              <span className="text-xs font-specimen text-text-secondary shrink-0">
                                {badge.progress_current}/{badge.progress_total}
                              </span>
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </section>
            )
          })}

          {!loadError && badges.length === 0 && (
            <EmptyState icon={Medal} title="暂无勋章数据" />
          )}

          {badges.length > 0 && (
            <CatPassport badges={badges} />
          )}
        </div>
      )}
    </div>
  )
}
