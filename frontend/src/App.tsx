import { Routes, Route, Navigate } from 'react-router-dom'
import SessionList from './pages/SessionList'
import SessionChat from './pages/SessionChat'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<SessionList />} />
      <Route path="/session/:sessionId" element={<SessionChat />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
