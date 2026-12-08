import React from 'react'
import ReactDOM from 'react-dom/client'

import App from './App'
import { AuthProvider } from './context/AuthContext'
import { captureSource } from './source'
import './index.css'

captureSource(window.location.search)

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AuthProvider>
      <App />
    </AuthProvider>
  </React.StrictMode>,
)
