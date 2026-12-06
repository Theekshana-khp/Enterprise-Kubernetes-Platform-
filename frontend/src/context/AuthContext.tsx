import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api } from '../services/api'
import type { User } from '../types'

type AuthContextValue = {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (fullName: string, email: string, password: string) => Promise<void>
  logout: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const token = localStorage.getItem('orbit_token')
    if (!token) { setLoading(false); return }
    api.get<User>('/api/auth/me').then(({ data }) => setUser(data)).catch(() => localStorage.removeItem('orbit_token')).finally(() => setLoading(false))
  }, [])

  const login = async (email: string, password: string) => {
    const form = new URLSearchParams({ username: email, password })
    const { data } = await api.post<{ access_token: string }>('/api/auth/login', form, { headers: { 'Content-Type': 'application/x-www-form-urlencoded' } })
    localStorage.setItem('orbit_token', data.access_token)
    const me = await api.get<User>('/api/auth/me')
    setUser(me.data)
  }

  const register = async (fullName: string, email: string, password: string) => {
    await api.post('/api/auth/register', { full_name: fullName, email, password })
  }

  const logout = () => { localStorage.removeItem('orbit_token'); setUser(null) }

  return <AuthContext.Provider value={{ user, loading, login, register, logout }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
