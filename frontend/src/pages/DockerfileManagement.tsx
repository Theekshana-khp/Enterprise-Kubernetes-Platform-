import { useCallback, useEffect, useMemo, useState } from 'react'
import Editor, { DiffEditor } from '@monaco-editor/react'
import { ArrowLeft, Check, CheckCircle2, ClipboardCheck, Code2, ExternalLink, FileCode2, Play, RefreshCw, Save, Sparkles, WandSparkles, XCircle } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, apiError } from '../services/api'
import type { DockerfileConfiguration, RepositoryAnalysis, RepositoryDetails as RepositoryDetailsType } from '../types'

const stateClass = (state: string) => state.toLowerCase().replaceAll('_', '-')
const titleCase = (value: string) => value.toLowerCase().replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())

export default function DockerfileManagement() {
  const { repositoryId } = useParams()
  const navigate = useNavigate()
  const [details, setDetails] = useState<RepositoryDetailsType | null>(null)
  const [files, setFiles] = useState<DockerfileConfiguration[]>([])
  const [analysis, setAnalysis] = useState<RepositoryAnalysis | null>(null)
  const [active, setActive] = useState<DockerfileConfiguration | null>(null)
  const [versions, setVersions] = useState<DockerfileConfiguration[]>([])
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState(false)
  const [comparing, setComparing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [scanComplete, setScanComplete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [serviceId, setServiceId] = useState('')

  const load = useCallback(async (scan = false) => {
    if (!repositoryId) return
    setLoading(true); setError('')
    try {
      const detailResponse = await api.get<RepositoryDetailsType>(`/api/repositories/${repositoryId}/details`)
      setDetails(detailResponse.data); setAnalysis(detailResponse.data.latest_analysis)
      if (scan) {
        setScanComplete(false)
        try { await api.post(`/api/repositories/${repositoryId}/dockerfiles/scan`); setScanComplete(true) } catch (scanError) { setError(apiError(scanError)) }
      }
      const response = await api.get<DockerfileConfiguration[]>(`/api/repositories/${repositoryId}/dockerfiles`)
      setFiles(response.data)
      if (active) {
        const updated = response.data.find((item) => item.id === active.id)
        if (updated) { setActive(updated); setDraft(updated.dockerfile_content) }
      }
    } catch (requestError) { setError(apiError(requestError)) } finally { setLoading(false) }
  }, [repositoryId, active])

  useEffect(() => { load(true) }, [repositoryId])

  const open = async (item: DockerfileConfiguration) => {
    setActive(item); setDraft(item.dockerfile_content); setEditing(false); setComparing(false)
    try { const { data } = await api.get<DockerfileConfiguration[]>(`/api/repositories/${repositoryId}/dockerfiles/${item.id}/versions`); setVersions(data) } catch { setVersions([item]) }
  }

  const runAction = async (action: () => Promise<unknown>, message: string) => {
    setBusy(true); setError(''); setNotice('')
    try { await action(); setNotice(message); await load(false) } catch (requestError) { setError(apiError(requestError)) } finally { setBusy(false) }
  }

  const validate = (item: DockerfileConfiguration) => runAction(async () => {
    const { data } = await api.post<DockerfileConfiguration>(`/api/repositories/${repositoryId}/dockerfiles/${item.id}/validate`)
    setActive(data); setDraft(data.dockerfile_content); setVersions((current) => current.map((version) => version.id === data.id ? data : version))
  }, 'Static Dockerfile validation completed. No Docker build was run.')

  const acknowledge = (item: DockerfileConfiguration) => {
    const warnings = item.validation_result?.warnings || []
    return !warnings.length || window.confirm(`Review these validation warnings before continuing:\n\n${warnings.map((warning) => `• ${warning}`).join('\n')}\n\nContinue and acknowledge these warnings?`)
  }

  const selectExisting = (item: DockerfileConfiguration) => {
    if (item.validation_status === 'NOT_VALIDATED') { setError('Validate the Dockerfile before using it.'); return }
    if (item.validation_status === 'FAILED') { setError('Resolve validation errors before using this Dockerfile.'); return }
    if (!acknowledge(item)) return
    if (!item.is_selected && item.status !== 'APPROVED') { setError('Approve this Dockerfile version before selecting it for the next build stage.'); return }
    if (item.is_selected) { navigate(`/builds/${repositoryId}?serviceId=${item.repository_service_id || ''}&dockerfileId=${item.id}`); return }
    setBusy(true); setError(''); setNotice('')
    void api.post(`/api/repositories/${repositoryId}/dockerfiles/${item.id}/select`, { acknowledge_warnings: true }).then(() => {
      navigate(`/builds/${repositoryId}?serviceId=${item.repository_service_id || ''}&dockerfileId=${item.id}`, { state: { notice: 'Selected Dockerfile is ready for the next build stage.' } })
    }).catch((requestError) => setError(apiError(requestError))).finally(() => setBusy(false))
  }

  const approve = (item: DockerfileConfiguration) => {
    if (item.validation_status === 'NOT_VALIDATED') { setError('Validate the Dockerfile before approving it.'); return }
    if (item.validation_status === 'FAILED') { setError('Resolve validation errors before approval.'); return }
    if (!acknowledge(item)) return
    void runAction(() => api.post(`/api/repositories/${repositoryId}/dockerfiles/${item.id}/approve`, { acknowledge_warnings: true }), 'Dockerfile version approved.')
  }

  const save = async () => {
    if (!active || !repositoryId) return
    await runAction(async () => {
      const { data } = await api.put<DockerfileConfiguration>(`/api/repositories/${repositoryId}/dockerfiles/${active.id}`, { content: draft })
      setActive(data); setDraft(data.dockerfile_content); setEditing(false); setVersions((current) => [...current, data])
    }, 'Saved as a new draft version. The original remains unchanged.')
  }

  const generate = async (startupCommand?: string) => {
    if (!repositoryId) return
    setBusy(true); setError(''); setNotice('')
    try {
      const selectedServiceId = serviceId || (services.length === 1 ? String(services[0].id) : '')
      const { data } = await api.post<DockerfileConfiguration>(`/api/repositories/${repositoryId}/dockerfiles/generate`, { service_id: selectedServiceId ? Number(selectedServiceId) : null, ...(startupCommand ? { startup_command: startupCommand } : {}) })
      setNotice('Dockerfile draft generated from repository analysis. Review and validate it before approval.')
      await load(false); await open(data)
    } catch (requestError) {
      const detail = (requestError as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      const message = typeof detail === 'object' && detail && 'confirmation_required' in detail ? String((detail as { confirmation_required: string }).confirmation_required) : ''
      if (message && !startupCommand) {
        const command = window.prompt(`${message}\n\nEnter the production startup command to continue:`)
        if (command?.trim()) { setBusy(false); await generate(command.trim()); return }
        setError(message)
        return
      }
      setError(message || apiError(requestError))
    } finally { setBusy(false) }
  }

  const current = useMemo(() => active ? files.find((item) => item.id === active.id) || active : null, [active, files])
  const existingCount = files.filter((item) => item.source_type === 'EXISTING').length
  const generatedCount = files.filter((item) => ['GENERATED', 'IMPROVED', 'EDITED'].includes(item.source_type)).length
  const validatedCount = files.filter((item) => item.validation_status === 'PASSED' || item.validation_status === 'WARNING').length
  const approvedCount = files.filter((item) => item.status === 'APPROVED').length
  const services = analysis?.services || []

  if (loading && !details) return <div className="state">Loading Dockerfile management…</div>
  if (!details) return <div className="repository-notice error">{error || 'Repository details could not be loaded.'}</div>
  const repo = details.repository

  return <>
    <div className="page-heading"><div><button className="back-link" onClick={() => navigate(`/repositories/${repositoryId}`)}><ArrowLeft size={15} />Repository details</button><p className="eyebrow">BUILD CONFIGURATION</p><h1>Dockerfile Management</h1><p className="page-description">{repo.full_name} · branch {repo.selected_branch}</p></div><div className="repository-actions"><button className="secondary-button" onClick={() => load(true)} disabled={busy}><RefreshCw size={15} />Rescan branch</button>{repo.html_url && <a className="secondary-button" href={repo.html_url} target="_blank" rel="noreferrer"><ExternalLink size={15} />GitHub</a>}</div></div>
    {error && <div className="repository-notice error"><XCircle size={16} />{error}<button onClick={() => setError('')}>Dismiss</button></div>}{notice && <div className="repository-notice success"><CheckCircle2 size={16} />{notice}<button onClick={() => setNotice('')}>Dismiss</button></div>}
    <section className="dockerfile-stats"><article className="panel dockerfile-stat"><small>Dockerfiles detected</small><strong>{files.length}</strong></article><article className="panel dockerfile-stat"><small>Existing</small><strong>{existingCount}</strong></article><article className="panel dockerfile-stat"><small>Generated / edited</small><strong>{generatedCount}</strong></article><article className="panel dockerfile-stat"><small>Validated</small><strong>{validatedCount}</strong></article><article className="panel dockerfile-stat"><small>Approved</small><strong>{approvedCount}</strong></article></section>
    {!analysis || analysis.status !== 'completed' ? <section className="panel dockerfile-analysis-prompt"><Code2 size={22}/><div><strong>Repository analysis is required for generation</strong><p>{analysis?.status === 'running' || analysis?.status === 'pending' ? 'Analysis is still running. Return after it completes.' : 'Run repository analysis to detect application services and select an appropriate template.'}</p></div><Link className="secondary-button" to={`/repositories/${repositoryId}`}>Open analysis</Link></section> : services.length > 0 && <section className="panel dockerfile-generate-bar"><div><strong>Generate for a detected service</strong><p>Select an analysed application. ORBIT will keep the result as a reviewable draft.</p></div><select value={serviceId} onChange={(event) => setServiceId(event.target.value)}><option value="">Select a service</option>{services.map((service) => <option key={service.id} value={service.id}>{service.service_name} · {service.service_path}</option>)}</select><button className="primary-button" disabled={busy || !scanComplete || !serviceId} onClick={() => generate()}><Sparkles size={15}/>Generate draft</button></section>}
    {files.length === 0 ? <section className="panel dockerfile-empty"><div className="dockerfile-empty-icon"><FileCode2 size={28}/></div><p className="eyebrow">NO CONTAINER BUILD FILES</p><h2>{scanComplete ? 'No Dockerfiles found in this repository.' : 'Dockerfile scan incomplete.'}</h2><p>{scanComplete ? 'ORBIT can analyse your project and generate a Dockerfile draft for a detected application.' : 'Rescan before generating so ORBIT does not duplicate an existing repository file.'}</p>{!scanComplete && <button className="secondary-button" onClick={() => load(true)}><RefreshCw size={15}/>Retry scan</button>}{services.length > 1 && <label className="modal-label">Application service<select value={serviceId} onChange={(event) => setServiceId(event.target.value)}><option value="">Select a service</option>{services.map((service) => <option key={service.id} value={service.id}>{service.service_name} · {service.service_path}</option>)}</select></label>}{services.length <= 1 && services[0] && <p className="muted">Detected service: {services[0].service_name} · {services[0].language || 'language unknown'} · {services[0].framework || 'framework unknown'}</p>}<button className="primary-button" disabled={busy || !scanComplete || !analysis || analysis.status !== 'completed' || services.length > 1 && !serviceId} onClick={() => generate()}><Sparkles size={16}/>{busy ? 'Generating…' : 'Generate Dockerfile'}</button></section> : <section className="dockerfile-workspace"><article className="panel dockerfile-list-panel"><div className="panel-head"><div><p className="eyebrow">BRANCH FILES</p><h2>{files.length} Dockerfile version{files.length === 1 ? '' : 's'}</h2></div></div><div className="dockerfile-list">{files.map((item) => <div className={`dockerfile-list-item ${current?.id === item.id ? 'active' : ''}`} key={item.id} onClick={() => open(item)} role="button" tabIndex={0} onKeyDown={(event) => event.key === 'Enter' && open(item)}><div className="dockerfile-file-icon"><FileCode2 size={17}/></div><div className="dockerfile-list-copy"><strong>{item.dockerfile_name}</strong><small>{item.dockerfile_path}</small><small>{item.service_name} · {item.source_type} · v{item.version}</small></div><span className={`dockerfile-pill ${stateClass(item.status)}`}>{item.is_selected ? 'Selected' : titleCase(item.status)}</span></div>)}</div></article>
        <article className="panel dockerfile-editor-panel"><div className="dockerfile-editor-header"><div><p className="eyebrow">{current?.source_type || 'DOCKERFILE'}</p><h2>{current?.dockerfile_path || 'Select a Dockerfile'}</h2><small>Build context: {current?.build_context_path || '—'} · Version {current?.version || '—'}</small></div>{current && <div className="dockerfile-editor-actions"><button className="secondary-button" onClick={() => { setDraft(current.dockerfile_content); setEditing(false) }} disabled={!editing}><RefreshCw size={14}/>Reset</button><button className="secondary-button" onClick={() => setEditing(!editing)}>{editing ? 'Read only' : 'Edit draft'}</button>{editing && <button className="primary-button" onClick={save} disabled={busy}><Save size={14}/>Save version</button>}</div>}</div>
          {current ? <><div className="dockerfile-file-metadata">{(current.file_size_bytes / 1024).toFixed(1)} KB · {current.is_orbit_managed ? 'ORBIT managed' : 'Repository file'} · Updated {new Date(current.updated_at).toLocaleString()}{current.repository_commit_sha && <> · Commit {current.repository_commit_sha.slice(0, 8)}</>}</div>{comparing && versions.some((version) => version.source_type === 'EXISTING') ? <div className="dockerfile-code-editor"><DiffEditor height="440px" language="dockerfile" theme="vs-dark" original={versions.find((version) => version.source_type === 'EXISTING')?.dockerfile_content || ''} modified={draft} options={{ readOnly: true, minimap: { enabled: false }, renderSideBySide: true, scrollBeyondLastLine: false, fontSize: 13 }}/></div> : <div className="dockerfile-code-editor"><Editor height="440px" language="dockerfile" theme="vs-dark" value={draft} onChange={(value) => editing && setDraft(value || '')} options={{ readOnly: !editing, minimap: { enabled: false }, lineNumbers: 'on', scrollBeyondLastLine: false, fontSize: 13, wordWrap: 'on', padding: { top: 14 } }}/></div>}{versions.length > 1 && <details className="dockerfile-version-history"><summary>Version history · {versions.length} versions</summary><div>{versions.map((version) => <button key={version.id} onClick={() => open(version)}>v{version.version} · {version.source_type} · {titleCase(version.status)}</button>)}</div></details>}
          <div className="dockerfile-toolbar">{versions.some((version) => version.source_type === 'EXISTING') && current.source_type !== 'EXISTING' && <button className="secondary-button" onClick={() => setComparing(!comparing)}><Code2 size={14}/>{comparing ? 'Close comparison' : 'Compare with original'}</button>}<button className="secondary-button" onClick={() => validate(current)} disabled={busy}><Play size={14}/>Validate</button>{current.source_type === 'EXISTING' && <button className="secondary-button" onClick={() => runAction(() => api.post(`/api/repositories/${repositoryId}/dockerfiles/${current.id}/improve`), 'Improved draft created.')} disabled={busy}><WandSparkles size={14}/>Improve existing</button>}{current.status !== 'APPROVED' && <button className="secondary-button" onClick={() => approve(current)} disabled={busy || current.validation_status === 'NOT_VALIDATED' || current.validation_status === 'FAILED'}><CheckCircle2 size={14}/>Approve</button>}<button className="primary-button" onClick={() => selectExisting(current)} disabled={busy || current.status !== 'APPROVED' || current.validation_status === 'NOT_VALIDATED' || current.validation_status === 'FAILED'}><ClipboardCheck size={14}/>Selected for Build</button></div>
          <div className="dockerfile-validation"><div className="dockerfile-validation-head"><strong>Validation</strong><span className={`dockerfile-pill ${stateClass(current.validation_status)}`}>{titleCase(current.validation_status)}</span>{current.validation_at && <small>{new Date(current.validation_at).toLocaleString()}</small>}</div>{current.validation_result?.errors?.map((message) => <p className="dockerfile-message failed" key={message}><XCircle size={14}/>{message}</p>)}{current.validation_result?.warnings?.map((message) => <p className="dockerfile-message warning" key={message}><Code2 size={14}/>{message}</p>)}{current.validation_result?.info?.map((message) => <p className="dockerfile-message info" key={message}><Check size={14}/>{message}</p>)}{current.validation_status === 'NOT_VALIDATED' && <p className="muted">Run static validation before approving or selecting this version.</p>}</div>
          </> : <div className="state">Choose a Dockerfile to view its content and actions.</div>}
        </article></section>}
  </>
}
