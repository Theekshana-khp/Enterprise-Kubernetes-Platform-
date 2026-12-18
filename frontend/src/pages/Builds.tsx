import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Editor from '@monaco-editor/react'
import { ArrowLeft, CheckCircle2, CircleAlert, ExternalLink, FileCode2, GitBranch, Package, Play, Search, Save, Terminal, X, XCircle } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, apiError } from '../services/api'
import type { DockerfileConfiguration, GitHubRepository, RepositoryAnalysis, RepositoryDetails as RepositoryDetailsType, RepositoryService } from '../types'

type RepositoryBuild = { repository: GitHubRepository; details: RepositoryDetailsType | null; files: DockerfileConfiguration[]; error?: string }
type DockerBuildJob = { id: number; repository_connection_id: number; dockerfile_configuration_id: number; image_tag: string; image_id: string | null; status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED'; logs: string; log_resync?: boolean; error_message: string | null; started_at: string | null; finished_at: string | null; created_at: string; updated_at: string }
const titleCase = (value: string) => value.toLowerCase().replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
const latestServiceDockerfile = (files: DockerfileConfiguration[], serviceId: number | null) => {
  const candidates = files.filter((file) => file.repository_service_id === serviceId)
  const preferredPath = candidates.find((file) => file.is_selected)?.dockerfile_path || candidates[0]?.dockerfile_path
  return candidates.filter((file) => file.dockerfile_path === preferredPath).reduce<DockerfileConfiguration | null>((latest, file) => !latest || file.version > latest.version ? file : latest, null)
}
const readiness = (files: DockerfileConfiguration[], scanKnown = false) => {
  if (!files.length) return scanKnown ? 'Dockerfile Not Found' : 'Dockerfile Needs Review'
  if (files.some((file) => file.is_selected)) return 'Dockerfile Selected'
  if (files.some((file) => file.status === 'STALE' || file.validation_status === 'FAILED')) return 'Dockerfile Needs Review'
  return 'Dockerfile Available'
}

export default function Builds() {
  const { repositoryId } = useParams()
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const [repositories, setRepositories] = useState<RepositoryBuild[]>([])
  const [details, setDetails] = useState<RepositoryDetailsType | null>(null)
  const [files, setFiles] = useState<DockerfileConfiguration[]>([])
  const [selectedServiceId, setSelectedServiceId] = useState<number | null>(null)
  const [active, setActive] = useState<DockerfileConfiguration | null>(null)
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState(false)
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [analysis, setAnalysis] = useState<RepositoryAnalysis | null>(null)
  const [buildJob, setBuildJob] = useState<DockerBuildJob | null>(null)
  const [buildLogOpen, setBuildLogOpen] = useState(false)
  const logRef = useRef<HTMLPreElement>(null)
  const logOffsetRef = useRef(0)

  const loadDashboard = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const { data } = await api.get<GitHubRepository[]>('/api/github/repositories')
      const connected = data.filter((repo) => repo.selected_branch)
      const rows = await Promise.all(connected.map(async (repository): Promise<RepositoryBuild> => {
        try {
          const [detailResponse, filesResponse] = await Promise.all([
            api.get<RepositoryDetailsType>(`/api/repositories/${repository.id}/details`),
            api.get<DockerfileConfiguration[]>(`/api/repositories/${repository.id}/dockerfiles`),
          ])
          return { repository, details: detailResponse.data, files: filesResponse.data }
        } catch (requestError) { return { repository, details: null, files: [], error: apiError(requestError) } }
      }))
      setRepositories(rows)
    } catch (requestError) { setError(apiError(requestError)) } finally { setLoading(false) }
  }, [])

  const loadDetails = useCallback(async () => {
    if (!repositoryId) return
    setLoading(true); setError(''); setNotice('')
    try {
      const [detailResponse, filesResponse] = await Promise.all([
        api.get<RepositoryDetailsType>(`/api/repositories/${repositoryId}/details`),
        api.get<DockerfileConfiguration[]>(`/api/repositories/${repositoryId}/dockerfiles`),
      ])
      setDetails(detailResponse.data); setAnalysis(detailResponse.data.latest_analysis); setFiles(filesResponse.data)
      const services = detailResponse.data.latest_analysis?.services || []
      const requestedService = Number(searchParams.get('serviceId')) || null
      const nextServiceId = requestedService && services.some((service) => service.id === requestedService) ? requestedService : selectedServiceId && services.some((service) => service.id === selectedServiceId) ? selectedServiceId : services[0]?.id ?? null
      setSelectedServiceId(nextServiceId)
      const requestedFile = Number(searchParams.get('dockerfileId')) || null
      const initialFile = filesResponse.data.find((file) => file.id === requestedFile) || latestServiceDockerfile(filesResponse.data, nextServiceId)
      setActive(initialFile || null); setDraft(initialFile?.dockerfile_content || ''); setEditing(false)
      if (initialFile) {
        try {
          const jobsResponse = await api.get<DockerBuildJob[]>(`/api/builds/repositories/${repositoryId}/jobs`, { params: { dockerfile_id: initialFile.id } })
          const latestJob = jobsResponse.data[0]
          if (latestJob) { logOffsetRef.current = Array.from(latestJob.logs).length; setBuildJob(latestJob); setBuildLogOpen(['QUEUED', 'RUNNING'].includes(latestJob.status)) }
        } catch { /* Build history is optional for opening repository details. */ }
      }
    } catch (requestError) { setError(apiError(requestError)) } finally { setLoading(false) }
  }, [repositoryId, searchParams])

  useEffect(() => { if (repositoryId) void loadDetails(); else void loadDashboard() }, [repositoryId, loadDetails, loadDashboard])
  useEffect(() => {
    const state = location.state as { notice?: string } | null
    if (state?.notice) setNotice(state.notice)
  }, [location.state])
  useEffect(() => {
    if (!buildJob || !['QUEUED', 'RUNNING'].includes(buildJob.status)) return
    let cancelled = false
    const poll = async () => {
      try {
        const { data } = await api.get<DockerBuildJob>(`/api/builds/jobs/${buildJob.id}`, { params: { after: logOffsetRef.current } })
        if (!cancelled) {
          logOffsetRef.current += Array.from(data.logs).length
          setBuildJob((current) => current?.id === data.id ? { ...data, logs: data.log_resync ? data.logs : current.logs + data.logs } : data)
        }
      } catch (requestError) { if (!cancelled) setError(apiError(requestError)) }
    }
    void poll()
    const timer = window.setInterval(poll, 1200)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [buildJob?.id, buildJob?.status])
  useEffect(() => { if (buildLogOpen && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight }, [buildJob?.logs, buildLogOpen])

  const services = analysis?.status === 'completed' ? analysis.services : []
  const serviceFiles = useMemo(() => files.filter((file) => file.repository_service_id === selectedServiceId), [files, selectedServiceId])
  const buildEligible = Boolean(active?.is_selected && active.status === 'APPROVED' && ['PASSED', 'WARNING'].includes(active.validation_status))
  const activeBuild = buildJob?.dockerfile_configuration_id === active?.id ? buildJob : null
  const filtered = repositories.filter((item) => item.repository.full_name.toLowerCase().includes(query.toLowerCase()) || item.repository.description?.toLowerCase().includes(query.toLowerCase()))

  const chooseService = (service: RepositoryService) => {
    setSelectedServiceId(service.id)
    const next = latestServiceDockerfile(files, service.id)
    setActive(next || null); setDraft(next?.dockerfile_content || ''); setEditing(false)
  }
  const chooseFile = (file: DockerfileConfiguration) => { setActive(file); setDraft(file.dockerfile_content); setEditing(false) }
  const save = async () => {
    if (!active || !repositoryId) return
    setSaving(true); setError(''); setNotice('')
    try {
      const { data } = await api.put<DockerfileConfiguration>(`/api/repositories/${repositoryId}/dockerfiles/${active.id}`, { content: draft })
      setFiles((current) => [...current.filter((item) => !(item.dockerfile_path === data.dockerfile_path && item.version === data.version)), data])
      setActive(data); setDraft(data.dockerfile_content); setEditing(false); setNotice(`Saved Dockerfile version ${data.version} as a draft. It will reopen in this editor; the repository copy remains unchanged.`)
    } catch (requestError) { setError(apiError(requestError)) } finally { setSaving(false) }
  }
  const startBuild = async () => {
    if (!repositoryId || !active) return
    setError('')
    try {
      const { data } = await api.post<DockerBuildJob>(`/api/builds/repositories/${repositoryId}/dockerfiles/${active.id}`)
      logOffsetRef.current = Array.from(data.logs).length; setBuildJob(data); setBuildLogOpen(true)
    } catch (requestError) { setError(apiError(requestError)) }
  }
  const stopBuild = async () => {
    if (!buildJob || !['QUEUED', 'RUNNING'].includes(buildJob.status)) return
    setError('')
    try {
      const { data } = await api.post<DockerBuildJob>(`/api/builds/jobs/${buildJob.id}/cancel`)
      logOffsetRef.current = Array.from(data.logs).length
      setBuildJob(data)
    } catch (requestError) { setError(apiError(requestError)) }
  }

  if (loading) return <div className="state">Loading {repositoryId ? 'repository build details' : 'connected repositories'}…</div>
  if (repositoryId) {
    if (!details) return <><div className="page-heading"><button className="back-link" onClick={() => navigate('/builds')}><ArrowLeft size={15}/>Builds</button><h1>Build details unavailable</h1></div><div className="repository-notice error"><XCircle size={16}/>{error || 'Repository could not be loaded.'}</div></>
    const repo = details.repository
    return <>
      <div className="page-heading"><div><button className="back-link" onClick={() => navigate('/builds')}><ArrowLeft size={15}/>Builds</button><p className="eyebrow">BUILD PREPARATION</p><h1>{repo.full_name}</h1><p className="page-description">{repo.description || 'Manage detected services and their Dockerfile versions.'}</p></div><div className="repository-actions">{repo.html_url && <a className="secondary-button" href={repo.html_url} target="_blank" rel="noreferrer"><ExternalLink size={15}/>GitHub</a>}</div></div>
      {error && <div className="repository-notice error"><XCircle size={16}/>{error}</div>}{notice && <div className="repository-notice success"><CheckCircle2 size={16}/>{notice}</div>}
      <section className="panel builds-repository-info"><div><small>Owner</small><strong>{repo.owner}</strong></div><div><small>Selected branch</small><strong><GitBranch size={14}/>{repo.selected_branch}</strong></div><div><small>Repository</small><strong>{repo.full_name}</strong></div><div><small>GitHub URL</small>{repo.html_url ? <a href={repo.html_url} target="_blank" rel="noreferrer">Open repository <ExternalLink size={13}/></a> : <strong>Unavailable</strong>}</div></section>
      {(!analysis || analysis.status !== 'completed') ? <section className="panel builds-empty"><Package size={24}/><h2>{analysis?.status === 'pending' || analysis?.status === 'running' ? 'Repository analysis is in progress' : 'No completed repository analysis'}</h2><p>Detected applications appear here after Repository Analysis completes. Builds uses only detected services.</p><button className="secondary-button" onClick={() => navigate(`/repositories/${repositoryId}`)}>Open repository details</button></section> : <section className="builds-details-grid">
        <article className="panel builds-services"><div className="panel-head"><div><p className="eyebrow">DETECTED APPLICATIONS</p><h2>{services.length} service{services.length === 1 ? '' : 's'}</h2></div></div>{services.length ? services.map((service) => <button className={`build-service ${selectedServiceId === service.id ? 'active' : ''}`} key={service.id} onClick={() => chooseService(service)}><span><strong>{service.service_name}</strong><small>{service.service_path}</small><small>{service.language || 'Language unknown'} · {service.framework || 'Framework unknown'} · {service.build_tool || 'Build tool unknown'}</small></span><em>{readiness(files.filter((file) => file.repository_service_id === service.id), !service.dockerfile_path)}</em></button>) : <div className="state">No independently deployable services were detected.</div>}</article>
        <section className="builds-editor-column">
          <article className="panel builds-file-panel"><div className="panel-head"><div><p className="eyebrow">SERVICE DOCKERFILES</p><h2>{services.find((service) => service.id === selectedServiceId)?.service_name || 'Select a service'}</h2></div><span className="muted">{serviceFiles.length} file{serviceFiles.length === 1 ? '' : 's'}</span></div>{serviceFiles.length ? <div className="build-file-list">{serviceFiles.map((file) => <button className={`build-file ${active?.id === file.id ? 'active' : ''}`} key={file.id} onClick={() => chooseFile(file)}><FileCode2 size={16}/><span><strong>{file.dockerfile_path}</strong><small>{file.source_type} · v{file.version} · {titleCase(file.status)}</small></span>{file.is_selected && <em>Selected for build</em>}</button>)}</div> : <div className="state">No Dockerfile is associated with this detected service.</div>}</article>
          <article className="panel dockerfile-editor-panel"><div className="dockerfile-editor-header"><div><p className="eyebrow">{active?.source_type || 'DOCKERFILE'}</p><h2>{active?.dockerfile_path || 'Select an available Dockerfile'}</h2><small>{active ? `Version ${active.version} · ${active.is_orbit_managed ? 'ORBIT managed' : 'Repository file'} · ${active.build_context_path}` : 'Review and edit a managed version.'}</small></div>{active && <div className="dockerfile-editor-actions"><button className="secondary-button" onClick={() => { setDraft(active.dockerfile_content); setEditing(false) }} disabled={!editing}>Cancel</button><button className="secondary-button" onClick={() => { setDraft(active.dockerfile_content); setEditing(true) }} disabled={editing || Boolean(activeBuild && ['QUEUED', 'RUNNING'].includes(activeBuild.status))}>Edit draft</button>{editing && <button className="primary-button" onClick={save} disabled={saving || draft.trim().length === 0}><Save size={14}/>{saving ? 'Saving…' : 'Save changes'}</button>}</div>}</div>{active ? <><div className="dockerfile-code-editor"><Editor height="420px" language="dockerfile" theme="vs-dark" value={draft} onChange={(value) => editing && setDraft(value || '')} options={{ readOnly: !editing, minimap: { enabled: false }, lineNumbers: 'on', scrollBeyondLastLine: false, fontSize: 13, wordWrap: 'on', padding: { top: 14 } }}/></div><div className="dockerfile-toolbar"><span className={`dockerfile-pill ${active.is_selected ? 'approved' : active.validation_status.toLowerCase()}`}>{active.is_selected ? 'Selected for next build stage' : `${titleCase(active.status)} · ${titleCase(active.validation_status)}`}</span>{activeBuild && ['QUEUED', 'RUNNING'].includes(activeBuild.status) ? <><button className="secondary-button" onClick={() => setBuildLogOpen(true)}><Terminal size={14}/>View live logs</button><button className="secondary-button" onClick={() => void stopBuild()}><XCircle size={14}/>Stop build</button></> : <button className="primary-button" onClick={startBuild} ><Play size={14}/>{activeBuild?.status === 'SUCCEEDED' ? 'Build again' : 'Run Docker Build'}</button>}{!buildEligible && <span className="muted">Select, validate, and approve this Dockerfile to build.</span>}</div></> : <div className="state">Choose a Dockerfile to view its content and metadata.</div>}</article>
        </section>
      </section>}
      <p className="builds-ready-note">Docker builds create a local image and show the build output. They do not start a container.</p>
      {buildJob && !buildLogOpen && <button className="build-log-reopen" onClick={() => setBuildLogOpen(true)}><Terminal size={15}/>{['QUEUED', 'RUNNING'].includes(buildJob.status) ? 'View live build logs' : `View ${buildJob.status.toLowerCase()} build logs`}</button>}
      {buildLogOpen && buildJob && <div className="build-log-backdrop" role="presentation"><section className="build-log-dialog" role="dialog" aria-modal="true" aria-labelledby="build-log-title"><header><div><p className="eyebrow">DOCKER BUILD</p><h2 id="build-log-title">{buildJob.status === 'SUCCEEDED' ? 'Build completed' : buildJob.status === 'FAILED' ? 'Build failed' : buildJob.status === 'CANCELLED' ? 'Build stopped' : 'Building image'}</h2><small>{buildJob.image_tag}</small></div><button className="icon-button" aria-label="Hide build logs" onClick={() => setBuildLogOpen(false)}><X size={17}/></button></header><div className="build-log-status"><span className={`build-job-status ${buildJob.status.toLowerCase()}`}>{buildJob.status === 'RUNNING' || buildJob.status === 'QUEUED' ? <span className="build-spinner"/> : buildJob.status === 'SUCCEEDED' ? <CheckCircle2 size={14}/> : <CircleAlert size={14}/>} {titleCase(buildJob.status)}</span>{buildJob.status === 'SUCCEEDED' && <span>Local image ready · {buildJob.image_id?.slice(0, 19) || 'image ID unavailable'}</span>}{['FAILED', 'CANCELLED'].includes(buildJob.status) && <span>{buildJob.error_message || (buildJob.status === 'CANCELLED' ? 'Build stopped by user' : 'Docker build failed')}</span>}</div><pre className="build-log-output" ref={logRef}>{buildJob.logs || 'Waiting for build output…'}</pre><footer><span className="muted">Live output from Docker image build. No container was started.</span>{['RUNNING', 'QUEUED'].includes(buildJob.status) && <button className="secondary-button" onClick={() => void stopBuild()}><XCircle size={14}/>Stop build</button>}<button className="secondary-button" onClick={() => setBuildLogOpen(false)}>{['RUNNING', 'QUEUED'].includes(buildJob.status) ? 'Hide logs' : 'Close'}</button></footer></section></div>}
    </>
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">PLATFORM</p><h1>Builds</h1><p className="page-description">Manage Dockerfiles and prepare your applications for container image building.</p></div></div>
    {error && <div className="repository-notice error"><XCircle size={16}/>{error}<button onClick={() => void loadDashboard()}>Retry</button></div>}
    <div className="builds-search"><Search size={16}/><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search repositories by name" aria-label="Search repositories by name"/></div>
    {repositories.length === 0 ? <section className="panel builds-empty"><Package size={25}/><h2>No connected repositories</h2><p>Connect and select a repository in Repositories to manage its Dockerfiles here.</p><button className="secondary-button" onClick={() => navigate('/repositories')}>Open repositories</button></section> : filtered.length === 0 ? <section className="panel builds-empty"><Search size={24}/><h2>No matching repositories</h2><p>Try another repository name.</p></section> : <section className="builds-repository-grid">{filtered.map(({ repository, details: repoDetails, files: repoFiles, error: rowError }) => {
      const repoAnalysis = repoDetails?.latest_analysis
      const serviceCount = repoAnalysis?.status === 'completed' ? repoAnalysis.services.length : 0
      const noDockerfileDetected = repoAnalysis?.status === 'completed' && !repoAnalysis.has_dockerfile
      const state = readiness(repoFiles, noDockerfileDetected)
      return <button className="panel builds-repository-card" key={repository.id} onClick={() => navigate(`/builds/${repository.id}`)}><div className="build-card-heading"><span className="build-card-icon"><Package size={19}/></span><span><strong>{repository.name}</strong><small>{repository.owner}</small></span><span className="build-card-arrow">→</span></div><p>{repository.description || 'No description provided.'}</p><div className="build-card-branch"><GitBranch size={14}/>{repository.selected_branch}</div><div className="build-card-meta"><span>{repoAnalysis?.detected_languages?.join(', ') || repository.language || 'Languages not detected'}</span><span>{serviceCount} detected service{serviceCount === 1 ? '' : 's'}</span></div><div className="build-card-footer"><span className={`dockerfile-pill ${state.includes('Selected') ? 'approved' : ''}`}>{rowError ? 'Status unavailable' : state}</span><small>{repoFiles.length} Dockerfile{repoFiles.length === 1 ? '' : 's'}</small></div></button>
    })}</section>}
  </>
}
