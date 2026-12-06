import { useEffect, useMemo, useState } from 'react'
import { CheckCircle2, ExternalLink, GitBranch, RefreshCw, Search, Unplug, X } from 'lucide-react'
import { api, apiError } from '../services/api'
import type { GitHubBranch, GitHubRepository, GitHubStatus, Project } from '../types'
import { useNavigate } from 'react-router-dom'

export default function Repositories() {
  const navigate = useNavigate()
  const [status, setStatus] = useState<GitHubStatus | null>(null)
  const [repositories, setRepositories] = useState<GitHubRepository[]>([])
  const [projects, setProjects] = useState<Project[]>([])
  const [search, setSearch] = useState('')
  const [language, setLanguage] = useState('All languages')
  const [visibility, setVisibility] = useState('All repositories')
  const [selected, setSelected] = useState<GitHubRepository | null>(null)
  const [branches, setBranches] = useState<GitHubBranch[]>([])
  const [selectedBranch, setSelectedBranch] = useState('')
  const [projectId, setProjectId] = useState('')
  const [loading, setLoading] = useState(true)
  const [branchLoading, setBranchLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = async () => {
    setLoading(true); setError('')
    try {
      const [statusResponse, repositoriesResponse, projectsResponse] = await Promise.all([api.get<GitHubStatus>('/api/github/status'), api.get<GitHubRepository[]>('/api/github/repositories'), api.get<Project[]>('/api/projects')])
      setStatus(statusResponse.data); setRepositories(repositoriesResponse.data); setProjects(projectsResponse.data)
    } catch (requestError) { setError(apiError(requestError)) } finally { setLoading(false) }
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (params.get('github') === 'connected') setNotice('GitHub connected successfully.')
    if (params.get('github') === 'error') setError(params.get('message') || 'GitHub authorization failed.')
    load()
  }, [])

  const connectGitHub = async () => {
    setError('')
    try {
      const response = await api.get<{ authorization_url: string }>('/api/github/connect')
      if (!response.data.authorization_url) {
        throw new Error('GitHub authorization URL was not returned by the backend')
      }
      window.location.href = response.data.authorization_url
    } catch (requestError) {
      setError(apiError(requestError))
    }
  }

  const openRepository = async (repository: GitHubRepository) => {
    setSelected(repository); setSelectedBranch(repository.selected_branch || repository.default_branch); setProjectId(repository.project_id ? String(repository.project_id) : ''); setBranchLoading(true); setError('')
    try { const { data } = await api.get<GitHubBranch[]>(`/api/github/repositories/${encodeURIComponent(repository.owner)}/${encodeURIComponent(repository.name)}/branches`); setBranches(data) } catch (requestError) { setError(apiError(requestError)) } finally { setBranchLoading(false) }
  }

  const saveRepository = async () => {
    if (!selected || !selectedBranch) return
    setSaving(true); setError('')
    try { await api.post('/api/github/repositories/connect', { owner: selected.owner, name: selected.name, selected_branch: selectedBranch, project_id: projectId ? Number(projectId) : null }); setNotice(`${selected.full_name} is connected to ORBIT.`); setSelected(null); await load() } catch (requestError) { setError(apiError(requestError)) } finally { setSaving(false) }
  }

  const disconnect = async () => {
    if (!window.confirm('Disconnect GitHub? Saved repository links will be removed from ORBIT.')) return
    try { await api.delete('/api/github/disconnect'); setRepositories([]); setStatus((current) => current ? { ...current, connected: false, github_username: null, repository_count: 0 } : current); setNotice('GitHub disconnected.') } catch (requestError) { setError(apiError(requestError)) }
  }

  const languages = useMemo(() => ['All languages', ...Array.from(new Set(repositories.map((repository) => repository.language).filter(Boolean) as string[])).sort()], [repositories])
  const filtered = repositories.filter((repository) => `${repository.full_name} ${repository.description || ''}`.toLowerCase().includes(search.toLowerCase())).filter((repository) => language === 'All languages' || repository.language === language).filter((repository) => visibility === 'All repositories' || (visibility === 'Private' ? repository.private : !repository.private))

  return <>
    <div className="page-heading"><div><p className="eyebrow">SOURCE CONTROL</p><h1>Repositories</h1><p className="page-description">Connect GitHub repositories to projects and choose the branch ORBIT should deploy.</p></div><div className="repository-actions">{status?.connected && <button className="secondary-button" onClick={disconnect}><Unplug size={15} />Disconnect</button>}<button className="primary-button" onClick={connectGitHub}><GitBranch size={16} />{status?.connected ? 'Reconnect GitHub' : 'Connect GitHub'}</button></div></div>
    {notice && <div className="repository-notice success"><CheckCircle2 size={16} />{notice}<button onClick={() => setNotice('')}><X size={14} /></button></div>}
    {error && <div className="repository-notice error"><span>{error}</span><button onClick={() => setError('')}><X size={14} /></button></div>}
    {!status?.configured && !loading && <section className="github-setup-banner"><div className="github-setup-icon"><GitBranch size={22} /></div><div><strong>GitHub App integration is not configured</strong><p>Add the GitHub App environment variables and private key to the backend. ORBIT will not simulate a connection.</p></div><button className="secondary-button" onClick={() => setError('Configure GITHUB_APP_ID, GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, GITHUB_PRIVATE_KEY_PATH, and GITHUB_CALLBACK_URL on the backend.')}>View setup</button></section>}
    {status?.connected && <section className="github-account"><div className="github-account-avatar"><GitBranch size={19} /></div><div><small>CONNECTED GITHUB ACCOUNT</small><strong>@{status.github_username}</strong></div><span><CheckCircle2 size={15} />Authorized</span><em>{status.repository_count} saved link{status.repository_count === 1 ? '' : 's'}</em></section>}
    <div className="repository-toolbar"><div className="search-box"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search repositories" /></div><select value={language} onChange={(event) => setLanguage(event.target.value)}>{languages.map((item) => <option key={item}>{item}</option>)}</select><select value={visibility} onChange={(event) => setVisibility(event.target.value)}><option>All repositories</option><option>Private</option><option>Public</option></select><button className="secondary-button" onClick={load}><RefreshCw size={15} />Refresh</button></div>
    <section className="panel repositories-panel"><div className="panel-head"><div><p className="eyebrow">GITHUB INSTALLATION</p><h2>{loading ? 'Loading repositories…' : `${filtered.length} accessible repositories`}</h2></div></div>{loading ? <div className="state">Loading GitHub repositories…</div> : !status?.connected ? <div className="repository-empty"><GitBranch size={25} /><strong>Connect GitHub to view repositories</strong><p>Repositories are retrieved from the authorized GitHub App installation.</p><button className="primary-button" onClick={connectGitHub}><GitBranch size={15} />Connect GitHub</button></div> : filtered.length === 0 ? <div className="repository-empty"><Search size={25} /><strong>No repositories found</strong><p>Try a different search or filter.</p></div> : <div className="github-repository-list">{filtered.map((repository) => <article className="github-repository-row" key={repository.id}><div className="repo-icon"><GitBranch size={18} /></div><div className="repo-main"><button className="repo-name-link" disabled={!repository.selected_branch} onClick={() => navigate(`/repositories/${repository.id}`)}>{repository.full_name}</button><p>{repository.description || 'No description provided'}</p><small><span className={`visibility-dot ${repository.private ? 'private' : ''}`} />{repository.private ? 'Private' : 'Public'}{repository.language && <> · {repository.language}</>} · Updated {repository.updated_at ? new Date(repository.updated_at).toLocaleDateString() : 'recently'}</small></div><div className="repo-branch"><GitBranch size={14} />{repository.selected_branch || repository.default_branch}</div><div className="repo-status">{repository.selected_branch ? <span><CheckCircle2 size={14} />Connected</span> : <span>Not linked</span>}</div><button className="secondary-button repo-select" onClick={() => openRepository(repository)}>{repository.selected_branch ? 'Configure' : 'Select'}</button>{repository.html_url && <a className="icon-button" href={repository.html_url} target="_blank" rel="noreferrer" aria-label={`Open ${repository.full_name} on GitHub`}><ExternalLink size={16} /></a>}</article>)}</div>}</section>
    {selected && <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setSelected(null)}><div className="modal-card repository-modal"><div className="modal-head"><div><p className="eyebrow">REPOSITORY SETUP</p><h2>{selected.full_name}</h2></div><button className="icon-button" onClick={() => setSelected(null)}><X size={18} /></button></div><p className="modal-description">Choose the branch ORBIT should associate with this repository and optionally attach it to a project.</p><label className="modal-label">Deployment branch{branchLoading ? <span className="modal-loading">Loading branches…</span> : <select value={selectedBranch} onChange={(event) => setSelectedBranch(event.target.value)}>{branches.map((branch) => <option value={branch.name} key={branch.name}>{branch.name}{branch.protected ? ' · protected' : ''}</option>)}</select>}</label><label className="modal-label">ORBIT project <select value={projectId} onChange={(event) => setProjectId(event.target.value)}><option value="">No project yet</option>{projects.map((project) => <option value={project.id} key={project.id}>{project.name}</option>)}</select></label><div className="modal-actions"><button className="secondary-button" onClick={() => setSelected(null)}>Cancel</button><button className="primary-button" disabled={branchLoading || saving || !selectedBranch} onClick={saveRepository}>{saving ? 'Saving…' : 'Save repository'}</button></div></div></div>}
  </>
}
