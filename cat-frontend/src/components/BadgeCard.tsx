import BadgeIcon from './BadgeIcon'

interface BadgeCardProps {
  badge?: any
  earned?: boolean
  size?: string
  className?: string
}

export default function BadgeCard({ badge = {}, earned, size = 'sm' }: BadgeCardProps) {
  const sm = size === 'sm'

  return (
    <div
      className={`flex-shrink-0 rounded-2xl border text-center transition-all ${
        earned
          ? 'bg-primary-light border-border shadow-card'
          : 'bg-surface-2 border-border'
      } ${sm ? 'w-20 p-2' : 'w-24 p-3'}`}
    >
      <div className={`${
        sm ? 'w-14 h-14' : 'w-18 h-18'
      } mx-auto rounded-2xl ${
        earned ? 'bg-surface-1 text-primary ring-1 ring-border' : 'bg-surface-1 text-text-muted ring-1 ring-border'
      } flex items-center justify-center`}>
        <BadgeIcon series={badge.series || badge.type || badge.category || 'default'} size={sm ? 44 : 56} earned={earned} />
      </div>
      <div className={`mt-1.5 text-xs font-semibold leading-tight truncate ${earned ? 'text-text' : 'text-text-secondary'}`}>
        {badge.name}
      </div>
      {!earned && (
        <div className="mt-0.5 text-[10px] font-medium text-text-secondary">未获得</div>
      )}
    </div>
  )
}
