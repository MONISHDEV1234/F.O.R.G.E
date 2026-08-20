// App.jsx — Root Router
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import Login from './pages/Login'
import EngineerDashboard from './pages/EngineerDashboard'
import OperatorDashboard from './pages/OperatorDashboard'
import Admin from './pages/Admin'
import ComponentsDashboard from './pages/ComponentsDashboard'
import ComponentDetail from './pages/ComponentDetail'
import NotFound from './pages/NotFound'
import { useEffect } from 'react'
import useAuthStore from './state/authStore'

function ProtectedRoute({ children, requiredRole, allowAll }) {
  const { token, user } = useAuthStore()
  if (!token) return <Navigate to="/login" replace />
  
  if (allowAll) return children
  
  // Admin has full bypass
  if (user?.role === 'admin') return children
  
  // If path has a required role, enforce it
  if (requiredRole && user?.role !== requiredRole) {
    if (user?.role === 'engineer') return <Navigate to="/engineer" replace />
    if (user?.role === 'operator') return <Navigate to="/operator" replace />
    return <Navigate to="/login" replace />
  }
  
  // If no required role is specified but it is a general protected route, restrict to admin
  if (!requiredRole) {
    if (user?.role === 'engineer') return <Navigate to="/engineer" replace />
    if (user?.role === 'operator') return <Navigate to="/operator" replace />
    return <Navigate to="/login" replace />
  }

  return children
}

export default function App() {
  useEffect(() => {
    const savedTheme = localStorage.getItem('forge_theme') || 'cyber-industrial'
    if (savedTheme === 'cyber-industrial') {
      document.documentElement.classList.add('theme-cyber-industrial')
    } else {
      document.documentElement.classList.remove('theme-cyber-industrial')
    }
  }, [])

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login"    element={<Login />} />
        <Route path="/engineer" element={
          <ProtectedRoute requiredRole="engineer">
            <EngineerDashboard />
          </ProtectedRoute>
        } />
        <Route path="/operator" element={
          <ProtectedRoute requiredRole="operator">
            <OperatorDashboard />
          </ProtectedRoute>
        } />
        <Route path="/admin" element={
          <ProtectedRoute requiredRole="admin">
            <Admin />
          </ProtectedRoute>
        } />
        
        {/* Component / Fleet Dashboard - Restricted to Admin */}
        <Route path="/components" element={
          <ProtectedRoute requiredRole="admin">
            <ComponentsDashboard />
          </ProtectedRoute>
        } />
        <Route path="/components/:id" element={
          <ProtectedRoute allowAll>
            <ComponentDetail />
          </ProtectedRoute>
        } />

        {/* Default redirect */}
        <Route path="/"  element={<Navigate to="/login" replace />} />
        <Route path="*"  element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  )
}
