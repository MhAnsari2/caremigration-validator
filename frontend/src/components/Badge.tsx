type BadgeTone = 'neutral' | 'success' | 'danger' | 'warning' | 'info'

interface BadgeProps {
  tone: BadgeTone
  children: string
}

function Badge({ tone, children }: BadgeProps) {
  return <span className={`badge badge--${tone}`}>{children}</span>
}

export default Badge
