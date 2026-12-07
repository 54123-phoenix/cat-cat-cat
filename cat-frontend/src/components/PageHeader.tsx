import { type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'

interface PageHeaderProps {
  title: string
  subtitle?: string
  action?: ReactNode
  onBack?: () => void
  compact?: boolean
}

export default function PageHeader({ title, subtitle, action, onBack, compact = false }: PageHeaderProps) {
  const navigate = useNavigate()

  return (
    <header className={compact
      ? 'flex items-center justify-between gap-3 pb-1'
      : `grid items-center gap-3 pb-4 ${action ? 'grid-cols-[2.75rem_minmax(0,1fr)_auto]' : 'grid-cols-[2.75rem_minmax(0,1fr)]'}`}
    >
      <button
        type="button"
        onClick={onBack || (() => navigate(-1))}
        className={`focus-ring flex h-11 items-center justify-center rounded-xl border border-border bg-surface-1 text-text transition-colors hover:bg-primary-light hover:border-primary/30 active:bg-surface-3 ${compact ? 'gap-2 px-3.5' : 'w-11'}`}
        aria-label="返回"
      >
        <ArrowLeft className="h-5 w-5" aria-hidden="true" />
        {compact && <span className="ui-meta font-medium text-text">返回</span>}
      </button>
      {!compact && (
        <div className="min-w-0">
          <h1 className="ui-title text-text [overflow-wrap:anywhere]">{title}</h1>
          {subtitle && <p className="ui-meta mt-0.5 text-text-secondary [overflow-wrap:anywhere]">{subtitle}</p>}
        </div>
      )}
      {action && (
        <div className="min-w-0 max-w-32 justify-self-end [overflow-wrap:anywhere] [&_a]:inline-flex [&_a]:min-h-11 [&_a]:items-center [&_a]:whitespace-normal [&_button]:min-h-11 [&_button]:whitespace-normal">
          {action}
        </div>
      )}
    </header>
  )
}
