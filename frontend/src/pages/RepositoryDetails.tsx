import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, CheckCircle2, ExternalLink, FileCode2, GitBranch, RefreshCw, RotateCw, Server, XCircle } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, apiError } from '../services/api'
import type { RepositoryDetails as RepositoryDetailsType } from '../types'

const list = (items: string[]) => items.length ? items.map((item) => <span className="analysis-chip" key={item}>{item}</span>) : <span className="muted">None detected</span>
const statusLabel = (status?: string) => status ? `${status[0].toUpperCase()}${status.slice(1)}` : 'Not analysed'

export default function RepositoryDetails() {
  const { repositoryId } = useParams(); const navigate = useNavigate()
  const [details, setDetails] = useState<RepositoryDetailsType | null>(null)
  const [branches, setBranches] = useState<{ branch_name: string; is_default: boolean; last_commit_sha: string }[]>([])
  const [loading, setLoading] = useState(true); const [working, setWorking] = useState(false); const [error, setError] = useState(''); const [notice, setNotice] = useState('')
  const [dockerfileStatus, setDockerfileStatus] = useState('Checking Dockerfiles…')
  const [selectedDockerfile, setSelectedDockerfile] = useState<{ id: number; repository_service_id: number | null } | null>(null)
  const analysis = details?.latest_analysis

  const load = useCallback(async () => {
    if (!repositoryId) return
    setLoading(true); setError('')
    try { const detailResponse = await api.get<RepositoryDetailsType>(`/api/repositories/${repositoryId}/details`); setDetails(detailResponse.data); try { const branchResponse = await api.get<typeof branches>(`/api/repositories/${repositoryId}/branches`); setBranches(branchResponse.data) } catch (branchError) { setError(apiError(branchError)) } } catch (requestError) { setError(apiError(requestError)) } finally { setLoading(false) }
  }, [repositoryId])

  useEffect(() => { load() }, [load])
  useEffect(() => { if (!analysis || !['pending', 'running'].includes(analysis.status)) return; const timer = window.setInterval(load, 2500); return () => window.clearInterval(timer) }, [analysis, load])
  useEffect(() => {
    if (!repositoryId || !analysis || analysis.status !== 'completed') return
    let cancelled = false
    api.post<{ id: number; status: string; is_selected: boolean; repository_service_id: number | null }[]>(`/api/repositories/${repositoryId}/dockerfiles/scan`).then(({ data }) => {
      if (cancelled) return
      const selected = data.find((item) => item.is_selected)
      setSelectedDockerfile(selected ? { id: selected.id, repository_service_id: selected.repository_service_id } : null)
      if (!data.length) setDockerfileStatus('No Dockerfiles found · generation required')
      else if (data.some((item) => item.status === 'APPROVED' && item.is_selected)) setDockerfileStatus('Dockerfiles ready')
      else setDockerfileStatus('Dockerfiles found · validation required')
    }).catch(() => { if (!cancelled) setDockerfileStatus('Dockerfile status unavailable · manage to rescan') })
    return () => { cancelled = true }
  }, [repositoryId, details?.repository.selected_branch, analysis?.status])

  const analyze = async () => { if (!repositoryId) return; setWorking(true); setError(''); setNotice('Analysis started. ORBIT is scanning the selected branch.'); try { await api.post(`/api/repositories/${repositoryId}/analyze`); await load() } catch (requestError) { setError(apiError(requestError)) } finally { setWorking(false) } }
  const changeBranch = async (branch_name: string) => { if (!repositoryId || !branch_name) return; try { await api.patch(`/api/repositories/${repositoryId}/branch`, { branch_name }); setNotice('Branch changed. Run a new analysis to refresh results.'); await load() } catch (requestError) { setError(apiError(requestError)) } }

  if (loading && !details) return <div className="state">Loading repository details…</div>
  if (!details) return <div className="repository-notice error">{error || 'Repository details could not be loaded.'}</div>
  const repo = details.repository; const result = analysis?.analysis_result || {}
  return <>
    <div className="page-heading"><div><button className="back-link" onClick={() => navigate('/repositories')}><ArrowLeft size={15} />Repositories</button><p className="eyebrow">REPOSITORY ANALYSIS</p><h1>{repo.full_name}</h1><p className="page-description">Inspect the selected branch, detected technologies, and independently deployable services.</p></div><div className="repository-actions"><button className="secondary-button" onClick={load}><RefreshCw size={15} />Refresh</button><button className="secondary-button" onClick={() => navigate(`/repositories/${repositoryId}/dockerfiles`)}><FileCode2 size={15} />Manage Dockerfiles</button><button className="primary-button" disabled={working || analysis?.status === 'running' || analysis?.status === 'pending'} onClick={analyze}>{analysis ? <RotateCw size={15} /> : <Server size={15} />}{analysis ? 'Re-analyse repository' : 'Analyse repository'}</button></div></div>
    {error && <div className="repository-notice error"><XCircle size={16} />{error}</div>}{notice && <div className="repository-notice success"><CheckCircle2 size={16} />{notice}</div>}
    <section className="details-grid"><article className="panel details-overview"><div className="panel-head"><div><p className="eyebrow">OVERVIEW</p><h2>{repo.name}</h2></div><span className="status-pill">{repo.selected_branch ? 'Connected' : 'Not linked'}</span></div><div className="overview-fields"><div><small>Owner</small><strong>{repo.owner}</strong></div><div><small>Visibility</small><strong>{repo.private ? 'Private' : 'Public'}</strong></div><div><small>Default branch</small><strong>{repo.default_branch}</strong></div><div><small>Language</small><strong>{repo.language || 'Unknown'}</strong></div><div><small>Last updated</small><strong>{repo.updated_at ? new Date(repo.updated_at).toLocaleDateString() : 'Unknown'}</strong></div><div><small>GitHub</small>{repo.html_url ? <a href={repo.html_url} target="_blank" rel="noreferrer">Open repository <ExternalLink size={13} /></a> : <strong>Unavailable</strong>}</div></div><p className="details-description">{repo.description || 'No description provided.'}</p><label className="branch-picker">Analysis branch<select value={repo.selected_branch || ''} onChange={(event) => changeBranch(event.target.value)}>{branches.map((branch) => <option key={branch.branch_name} value={branch.branch_name}>{branch.branch_name}{branch.is_default ? ' · default' : ''}</option>)}</select></label></article>
      <article className="panel"><div className="panel-head"><div><p className="eyebrow">ANALYSIS STATUS</p><h2>{statusLabel(analysis?.status)}</h2></div>{analysis?.status === 'completed' ? <CheckCircle2 className="status-icon success-icon" /> : analysis?.status === 'failed' ? <XCircle className="status-icon error-icon" /> : <GitBranch className="status-icon" />}</div><p className="status-copy">{analysis?.status === 'completed' ? `Last analysed ${analysis.analyzed_at ? new Date(analysis.analyzed_at).toLocaleString() : 'recently'}.` : analysis?.status === 'failed' ? analysis.error_message : 'Run an analysis to inspect this repository.'}</p></article></section>
    {analysis?.status === 'completed' && <><section className="panel analysis-summary"><div className="panel-head"><div><p className="eyebrow">TECHNOLOGY DETECTION</p><h2>Analysis summary</h2></div></div><div className="summary-columns"><div><small>Languages</small><div>{list(analysis.detected_languages)}</div></div><div><small>Frameworks</small><div>{list(analysis.detected_frameworks)}</div></div><div><small>Build tools</small><div>{list(analysis.build_tools)}</div></div></div><div className="capability-row"><span className={analysis.has_dockerfile ? 'capability on' : 'capability'}>Dockerfile {analysis.has_dockerfile ? 'detected' : 'not detected'}</span><span className={analysis.has_docker_compose ? 'capability on' : 'capability'}>Compose {analysis.has_docker_compose ? 'detected' : 'not detected'}</span><span className={analysis.has_github_actions ? 'capability on' : 'capability'}>GitHub Actions {analysis.has_github_actions ? 'detected' : 'not detected'}</span><span className={result.has_kubernetes ? 'capability on' : 'capability'}>Kubernetes {result.has_kubernetes ? 'detected' : 'not detected'}</span><span className={result.has_terraform ? 'capability on' : 'capability'}>Terraform {result.has_terraform ? 'detected' : 'not detected'}</span></div></section><section className="details-two-column"><article className="panel"><div className="panel-head"><div><p className="eyebrow">PROJECT STRUCTURE</p><h2>Repository tree</h2></div></div><div className="structure-tree">{analysis.project_structure.map((item) => <div key={item.path} className={item.type === 'directory' ? 'tree-directory' : ''}>{item.type === 'directory' ? '▾' : '·'} {item.path}</div>)}</div></article><article className="panel"><div className="panel-head"><div><p className="eyebrow">DEPLOYABLE UNITS</p><h2>{analysis.services.length} detected service{analysis.services.length === 1 ? '' : 's'}</h2></div></div><div className="service-list">{analysis.services.length ? analysis.services.map((service) => <div className="service-card" key={service.id}><div className="service-card-head"><strong>{service.service_name}</strong><span>{Math.round(service.detection_confidence * 100)}% confidence</span></div><small>{service.service_path}</small><div className="service-meta">{service.language || 'Unknown'} · {service.framework || 'Framework unknown'} · {service.build_tool || 'Build tool unknown'}</div><p>Dockerfile: {service.dockerfile_path || 'Not detected'}<br />Entry point: {service.entry_point || 'Unknown'}{service.port ? ` · Port ${service.port}` : ''}</p></div>) : <div className="state">No independently deployable application roots were detected.</div>}</div></article></section></>}
    {analysis?.status === 'completed' && <section className="panel dockerfile-status-summary"><div><p className="eyebrow">DOCKERFILE MANAGEMENT</p><strong>{dockerfileStatus}</strong><small>Inspect, validate, approve, and select Dockerfiles for the next build stage.</small></div><button className="secondary-button" onClick={() => navigate(`/repositories/${repositoryId}/dockerfiles`)}><FileCode2 size={15} />Manage Dockerfiles</button>{selectedDockerfile && <button className="primary-button" onClick={() => navigate(`/builds/${repositoryId}?serviceId=${selectedDockerfile.repository_service_id || ''}&dockerfileId=${selectedDockerfile.id}`)}><FileCode2 size={15} />Selected for Build</button>}</section>}
  </>
}
