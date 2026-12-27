/**
 * Shared navigation destinations. Labels change with the presentation.
 * Summary and issue review need an open run; they are not separate apps.
 */
export const WORKSPACE_DESTINATIONS = [
  {
    id: 'runs',
    guided: 'Migrations',
    professional: 'Migration runs',
    requiresRun: false,
  },
  {
    id: 'new-run',
    guided: 'New migration',
    professional: 'New migration run',
    requiresRun: false,
  },
  {
    id: 'summary',
    guided: 'Migration summary',
    professional: 'Migration summary',
    requiresRun: true,
  },
  {
    id: 'issues',
    guided: 'Review issues',
    professional: 'Exception explorer',
    requiresRun: true,
  },
] as const

export type DestinationId = (typeof WORKSPACE_DESTINATIONS)[number]['id']
