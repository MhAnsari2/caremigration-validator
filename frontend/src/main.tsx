import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './presentation/tokens.css'
import './presentation/shell.css'
import './presentation/dashboard.css'
import './presentation/newMigration.css'
import './presentation/results.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
