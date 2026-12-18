import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import MarketingPage from './MarketingPage.tsx'

const hostname = window.location.hostname
const pathname = window.location.pathname

const showMarketing =
  hostname === 'agentrouterhq.com' ||
  hostname === 'www.agentrouterhq.com' ||
  pathname === '/website' ||
  pathname === '/website/'

document.title = showMarketing
  ? 'Agent Router | Intelligent API Routing'
  : 'Agent Router | Customer Workspace'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {showMarketing ? <MarketingPage /> : <App />}
  </StrictMode>,
)
