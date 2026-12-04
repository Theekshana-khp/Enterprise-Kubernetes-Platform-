import { useState } from 'react'
import { CheckCircle2, Cloud, GitBranch, LockKeyhole, Save, UserRound } from 'lucide-react'
import { useAuth } from '../context/AuthContext'

const tabs = ['Profile', 'Account', 'GitHub integration', 'AWS integration', 'Kubernetes', 'Notifications', 'Security']

export default function Settings() {
  const { user } = useAuth()
  const [tab, setTab] = useState('Profile')
  const [name, setName] = useState(user?.full_name || '')
  const [notice, setNotice] = useState('')
  const integration = tab.includes('integration') || tab === 'Kubernetes'
  return <>
    <div className="page-heading"><div><p className="eyebrow">MANAGEMENT</p><h1>Settings</h1><p className="page-description">Manage your workspace profile, integrations, notifications, and security preferences.</p></div></div>
    <div className="settings-layout"><nav className="settings-nav">{tabs.map((item) => <button className={tab === item ? 'active' : ''} key={item} onClick={() => { setTab(item); setNotice('') }}>{item}</button>)}</nav><section className="panel settings-content"><div className="settings-title"><div className="settings-icon">{integration ? <Cloud size={20} /> : tab === 'Security' ? <LockKeyhole size={20} /> : <UserRound size={20} />}</div><div><h2>{tab}</h2><p>{integration ? 'Secure connectivity is managed by the backend.' : 'Your ORBIT workspace preferences.'}</p></div></div>{integration ? <div className="setup-callout"><Cloud size={20} /><div><strong>{tab} is not configured</strong><p>This Milestone 1 backend does not expose a secure integration endpoint yet. No credentials are collected in the browser.</p></div></div> : tab === 'Profile' ? <div className="settings-form"><label>Full name<input value={name} onChange={(event) => setName(event.target.value)} /></label><label>Email address<input value={user?.email || ''} disabled /></label><button className="primary-button" onClick={() => setNotice('Profile changes are ready for backend persistence in a future milestone.')}><Save size={15} />Save changes</button></div> : <div className="settings-empty"><CheckCircle2 size={22} /><strong>{tab} preferences</strong><p>These settings are available as the corresponding backend service is implemented.</p>{tab === 'Security' && <GitBranch size={18} />}</div>}{notice && <p className="settings-notice">{notice}</p>}</section></div>
  </>
}
