import { Navigate, Route, Routes } from 'react-router-dom'
import DashboardLayout from './layouts/DashboardLayout'
import { useAuth } from './context/AuthContext'
import Login from './pages/Login/Login'
import Register from './pages/Register/Register'
import Overview from './pages/Dashboard/Overview'
import Projects from './pages/Projects'
import Settings from './pages/Settings'
import PlatformPage from './pages/PlatformPage'
import Repositories from './pages/Repositories'
import RepositoryDetails from './pages/RepositoryDetails'
import DockerfileManagement from './pages/DockerfileManagement'
import Builds from './pages/Builds'
import Deployments from './pages/Deployments'
import Kubernetes from './pages/Kubernetes'

function Protected({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="state app-loading">Loading ORBIT…</div>
  return user ? <DashboardLayout>{children}</DashboardLayout> : <Navigate to="/login" replace />
}

const pages = [
  ['repositories', 'Repositories'], ['pipelines', 'Pipelines'], ['monitoring', 'Monitoring'], ['logs', 'Logs'], ['incidents', 'Incidents'],
] as const

export default function App() {
  const { user, loading } = useAuth()
  return <Routes>
    <Route path="/login" element={loading ? null : user ? <Navigate to="/dashboard" /> : <Login />} />
    <Route path="/register" element={loading ? null : user ? <Navigate to="/dashboard" /> : <Register />} />
    <Route path="/dashboard" element={<Protected><Overview /></Protected>} />
    <Route path="/projects" element={<Protected><Projects /></Protected>} />
    <Route path="/repositories" element={<Protected><Repositories /></Protected>} />
    <Route path="/repositories/:repositoryId" element={<Protected><RepositoryDetails /></Protected>} />
    <Route path="/repositories/:repositoryId/dockerfiles" element={<Protected><DockerfileManagement /></Protected>} />
    <Route path="/builds" element={<Protected><Builds /></Protected>} />
    <Route path="/builds/:repositoryId" element={<Protected><Builds /></Protected>} />
    <Route path="/deployments" element={<Protected><Deployments /></Protected>} />
    <Route path="/kubernetes" element={<Protected><Kubernetes /></Protected>} />
    <Route path="/settings" element={<Protected><Settings /></Protected>} />
    {pages.map(([path, title]) => <Route key={path} path={`/${path}`} element={<Protected><PlatformPage title={title} /></Protected>} />)}
    <Route path="*" element={<Navigate to="/dashboard" replace />} />
  </Routes>
}
