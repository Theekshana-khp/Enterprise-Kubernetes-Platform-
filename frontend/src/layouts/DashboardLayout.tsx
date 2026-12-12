import { useState, type ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { Activity, Bell, Boxes, ChevronDown, Code2, FileText, FolderKanban, GitBranch, Globe2, HelpCircle, LayoutDashboard, LogOut, Menu, Moon, Package, Rocket, Search, Settings, ShieldAlert, Sun, X } from 'lucide-react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

type NavItem = readonly [string, string, LucideIcon]
type NavGroup = { label: string; items: NavItem[] }
const groups: NavGroup[] = [
  { label: 'PLATFORM', items: [['Overview', '/dashboard', LayoutDashboard], ['Projects', '/projects', FolderKanban], ['Repositories', '/repositories', GitBranch], ['Pipelines', '/pipelines', Code2], ['Builds', '/builds', Package], ['Deployments', '/deployments', Rocket], ['Kubernetes', '/kubernetes', Boxes]] },
  { label: 'OBSERVABILITY', items: [['Monitoring', '/monitoring', Activity], ['Logs', '/logs', FileText], ['Incidents', '/incidents', ShieldAlert]] },
  { label: 'MANAGEMENT', items: [['Settings', '/settings', Settings]] },
]

export default function DashboardLayout({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [menu, setMenu] = useState<'notifications' | 'profile' | null>(null)
  const [dark, setDark] = useState(() => localStorage.getItem('orbit_theme') === 'dark')
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const current = groups.flatMap((group) => group.items).find(([, path]) => location.pathname.startsWith(path))
  const title = current?.[0] || 'Overview'
  const doLogout = () => { logout(); navigate('/login') }
  const toggleTheme = () => { const next = !dark; setDark(next); localStorage.setItem('orbit_theme', next ? 'dark' : 'light') }

  return <div className={`app-shell ${collapsed ? 'sidebar-collapsed' : ''} ${dark ? 'theme-dark' : ''}`}>
    <aside className={`sidebar ${mobileOpen ? 'mobile-open' : ''}`}>
      <div className="sidebar-brand"><span className="brand-mark"><Globe2 size={19} /></span><span className="brand-copy"><strong>ORBIT</strong><small>Cloud platform</small></span><button className="mobile-close" onClick={() => setMobileOpen(false)}><X size={18} /></button></div>
      <div className="workspace-switcher"><span className="workspace-avatar">AC</span><span className="brand-copy"><strong>Acme Cloud</strong><small>Production workspace</small></span><ChevronDown size={14} /></div>
      <nav className="sidebar-nav">{groups.map((group) => <div className="nav-group" key={group.label}><small className="nav-label">{group.label}</small>{group.items.map(([label, path, Icon]) => <NavLink key={path} to={path} title={collapsed ? label : undefined} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`} onClick={() => setMobileOpen(false)}><Icon size={17} /><span>{label}</span>{label === 'Incidents' && <em>0</em>}</NavLink>)}</div>)}</nav>
      <div className="sidebar-footer"><button className="nav-item" onClick={doLogout}><LogOut size={17} /><span>Log out</span></button><div className="sidebar-version">ORBIT v0.1 · Milestone 1</div></div>
    </aside>
    {mobileOpen && <button className="mobile-backdrop" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <section className="workspace"><header className="topbar"><button className="icon-button menu-toggle" onClick={() => window.innerWidth < 800 ? setMobileOpen(true) : setCollapsed(!collapsed)} aria-label="Toggle sidebar"><Menu size={19} /></button><div className="breadcrumbs"><span>ORBIT</span><b>/</b><strong>{title}</strong></div><div className="topbar-actions"><button className="selector-button"><span className="status-dot healthy" />Production<ChevronDown size={14} /></button><button className="topbar-icon" aria-label="Search"><Search size={17} /></button><button className="topbar-icon" aria-label="Toggle color theme" onClick={toggleTheme}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button><button className="topbar-icon" aria-label="Help"><HelpCircle size={17} /></button><div className="menu-wrap"><button className="topbar-icon notification-button" onClick={() => setMenu(menu === 'notifications' ? null : 'notifications')} aria-label="Notifications"><Bell size={17} /><i /></button>{menu === 'notifications' && <div className="popover notification-popover"><strong>Notifications</strong><p className="muted">No new notifications</p></div>}</div><div className="menu-wrap"><button className="profile-button" onClick={() => setMenu(menu === 'profile' ? null : 'profile')}><span className="avatar">{user?.full_name?.slice(0, 2).toUpperCase() || 'OR'}</span><span className="profile-copy"><strong>{user?.full_name || 'Operator'}</strong><small>{user?.email || 'operator@orbit.local'}</small></span><ChevronDown size={14} /></button>{menu === 'profile' && <div className="popover profile-popover"><button onClick={() => navigate('/settings')}><Settings size={15} />Account settings</button><button onClick={doLogout}><LogOut size={15} />Log out</button></div>}</div></div></header><main className="content">{children}</main></section>
  </div>
}
