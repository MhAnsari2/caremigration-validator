import type { PresentationMode } from '../presentation/mode'
import GuidedHistory from './GuidedHistory'
import type { HistoryViewProps } from './GuidedHistory'
import ProfessionalHistory from './ProfessionalHistory'

interface RunsListViewProps extends HistoryViewProps {
  mode: PresentationMode
}

function RunsListView({ mode, ...props }: RunsListViewProps) {
  if (mode === 'professional') {
    return <ProfessionalHistory {...props} />
  }
  return <GuidedHistory {...props} />
}

export default RunsListView
