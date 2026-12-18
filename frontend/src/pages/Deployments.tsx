import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { Boxes, CheckCircle2, CircleAlert, GitBranch, Package, Rocket, Search } from 'lucide-react'
import { api, apiError } from '../services/api'

type Service = { id: number; name: string; path: string; port: number | null; dockerfile: string | null; dockerfile_id: number | null; image: string | null; build_id: number | null; build_status: string; built_at: string | null }
type Row = { repository_id: number; connection_id: number; name: string; full_name: string; owner: string; branch: string; updated_at: string | null; services: Service[]; configuration: { id: number; validation_status: string; approved: boolean } | null; status: string; missing_requirements: string[] }
type Overview = { total_repositories: number; ready_repositories: number; deployed_applications: number; failed_deployments: number; active_local_clusters: number; repositories: Row[] }
type DeploymentRecord = { id: number; repository_name: string; branch: string; context: string; namespace: string; configuration_version: number; status: string; logs: string; error: string | null; created_at: string; finished_at: string | null }

const colors = ['#60a5fa', '#f59e0b', '#a78bfa', '#34d399', '#fb7185']

export default function Deployments() {
  const [data, setData] = useState<Overview | null>(null)
  const [history, setHistory] = useState<DeploymentRecord[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('All')
  const [target, setTarget] = useState<Row | null>(null)
  const navigate = useNavigate()
  const [params] = useSearchParams()
  useEffect(() => { void Promise.all([api.get<Overview>('/api/deployments/overview'), api.get<DeploymentRecord[]>('/api/local-agent/deployments/history')]).then(([overview, records]) => { setData(overview.data); setHistory(records.data) }).catch((e) => { void api.get<Overview>('/api/deployments/overview').then((r) => setData(r.data)).catch((loadError) => setError(apiError(loadError))); setError(apiError(e)) }).finally(() => setLoading(false)) }, [])
  const counts = useMemo(() => {
    const rows = data?.repositories || []
    return [
      { name: 'No successful builds', value: rows.filter((r) => !r.services.length || r.services.some((s) => !s.image)).length },
      { name: 'Builds ready', value: rows.filter((r) => r.services.length && r.services.every((s) => s.image) && !r.configuration).length },
      { name: 'Configuration needed', value: rows.filter((r) => r.configuration && (!r.configuration.approved || r.configuration.validation_status !== 'PASSED')).length },
      { name: 'Ready to deploy', value: rows.filter((r) => r.status === 'Ready to Deploy').length },
      { name: 'Deployed', value: rows.filter((r) => r.status === 'Deployed').length },
    ]
  }, [data])
  const rows = (data?.repositories || []).filter((r) => `${r.full_name} ${r.owner}`.toLowerCase().includes(query.toLowerCase()) && (filter === 'All' || r.status === filter))
  const metrics: [string, number, typeof GitBranch][] = [["Connected repositories", data?.total_repositories ?? 0, GitBranch], ["Ready for deployment", data?.ready_repositories ?? 0, CheckCircle2], ["Successfully deployed", data?.deployed_applications ?? 0, Rocket], ["Failed deployments", data?.failed_deployments ?? 0, CircleAlert], ["Active local clusters", data?.active_local_clusters ?? 0, Boxes]]
  useEffect(() => { const id = Number(params.get('repositoryId')); if (id && data) { const row = data.repositories.find((item) => item.repository_id === id); if (row) setTarget(row) } }, [params, data])
  if (loading) return <div className="state">Loading deployment readiness…</div>
  return <>
    <div className="page-heading"><div><p className="eyebrow">PLATFORM</p><h1>Deployments</h1><p className="page-description">Prepare connected repositories for local Kubernetes deployment.</p></div></div>
    {error && <div className="repository-notice error"><CircleAlert size={16}/>{error}</div>}
    <section className="deployment-metrics">
      {metrics.map(([label, value, Icon]) => <article className="panel deployment-metric" key={label}><Icon size={17}/><small>{label}</small><strong>{value}</strong></article>)}
    </section>
    <section className="deployment-overview-grid">
      <article className="panel"><div className="panel-head"><div><p className="eyebrow">READINESS</p><h2>Repository deployment readiness</h2></div></div>{data?.total_repositories ? <div className="readiness-chart"><ResponsiveContainer width="100%" height={210}><PieChart><Pie data={counts.filter((x) => x.value > 0)} dataKey="value" nameKey="name" innerRadius={57} outerRadius={83} paddingAngle={3} onClick={(entry) => setFilter(entry.name === 'Ready to deploy' ? 'Ready to Deploy' : entry.name === 'Deployed' ? 'Deployed' : 'All')}>{counts.map((entry, i) => <Cell key={entry.name} fill={colors[i]}/>)}</Pie><Tooltip contentStyle={{ background: '#111b2c', border: '1px solid #30445f', borderRadius: 8 }}/></PieChart></ResponsiveContainer><div className="readiness-legend">{counts.map((item, i) => <button key={item.name} onClick={() => setFilter(item.name === 'Ready to deploy' ? 'Ready to Deploy' : item.name === 'Deployed' ? 'Deployed' : 'All')}><i style={{ background: colors[i] }}/><span>{item.name}</span><b>{item.value}</b></button>)}</div></div> : <div className="state">Connect and select GitHub repositories to calculate deployment readiness.</div>}</article>
      <article className="panel readiness-checklist"><div className="panel-head"><div><p className="eyebrow">DEPLOYMENT TARGET</p><h2>Local Kubernetes</h2></div><Boxes size={18}/></div><p>Deploy to a connected Minikube or Kind cluster. ORBIT checks approved Dockerfiles, actual image builds and approved Kubernetes configuration.</p><button className="secondary-button" onClick={() => navigate('/kubernetes')}>Manage clusters</button><div className="cloud-soon"><strong>Cloud Deployment</strong><span>Coming soon</span><small>AWS EKS, Google GKE and Azure AKS are not available yet.</small></div></article>
    </section>
    <section className="deployment-inventory panel"><div className="panel-head"><div><p className="eyebrow">REPOSITORY INVENTORY</p><h2>Repositories Available for Deployment</h2></div><label className="builds-search"><Search size={15}/><input placeholder="Search repositories" value={query} onChange={(e) => setQuery(e.target.value)}/></label></div>
      <div className="deployment-filters">{['All', 'Ready to Deploy', 'Docker Build Required', 'Kubernetes Configuration Required', 'Not Ready', 'Deployed', 'Deployment Failed'].map((item) => <button key={item} className={filter === item ? 'active' : ''} onClick={() => setFilter(item)}>{item}</button>)}</div>
      {rows.length ? rows.map((row) => <article className="deployment-row" key={row.repository_id}><div className="deployment-row-main"><span className="build-card-icon"><Package size={18}/></span><div><strong>{row.name}</strong><small>{row.owner} · <GitBranch size={12}/> {row.branch}</small></div><span className={`deployment-status ${row.status === 'Ready to Deploy' ? 'ready' : ''}`}>{row.status}</span><button className="primary-button" onClick={() => setTarget(row)}>Deploy</button></div><div className="deployment-row-meta"><span>{row.services.length} detected service{row.services.length === 1 ? '' : 's'}</span><span>{row.services.filter((s) => s.image).length}/{row.services.length} successful image builds</span><span>{row.configuration ? `Kubernetes config ${row.configuration.validation_status.toLowerCase()}${row.configuration.approved ? ' · approved' : ''}` : 'Kubernetes configuration required'}</span><span>{row.updated_at ? new Date(row.updated_at).toLocaleString() : 'Updated time unavailable'}</span></div>{row.missing_requirements.length > 0 && <p className="deployment-missing">{row.missing_requirements.join(' · ')}</p>}</article>) : <div className="state">No repositories match this filter.</div>}
    </section>
    <section className="panel deployment-history"><div className="panel-head"><div><p className="eyebrow">LOCAL KUBERNETES</p><h2>Deployment history</h2></div></div>{history.length ? history.map((record) => <details className="deployment-record" key={record.id}><summary><strong>{record.repository_name}</strong><span>{record.status}</span><small>{record.context} · {record.namespace} · config v{record.configuration_version} · {new Date(record.created_at).toLocaleString()}</small></summary><pre>{record.error || record.logs || 'Task completed without additional output.'}</pre></details>) : <div className="state">No local deployment tasks have been recorded.</div>}</section>
    {target && <div className="modal-backdrop" role="presentation" onClick={() => setTarget(null)}><section className="modal-card deployment-target-modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}><div className="modal-head"><div><p className="eyebrow">{target.full_name}</p><h2>Choose Deployment Target</h2></div><button className="icon-button" onClick={() => setTarget(null)}>×</button></div><button className="target-option" onClick={() => navigate(`/kubernetes?repositoryId=${target.repository_id}`)}><Boxes size={20}/><span><strong>Local Deployment</strong><small>Deploy your application to a local Kubernetes cluster using Minikube or Kind.</small></span><em>Available</em></button><button className="target-option disabled" disabled><Rocket size={20}/><span><strong>Cloud Deployment</strong><small>Deploy to cloud Kubernetes platforms such as AWS EKS, Google GKE or Azure AKS.</small></span><em>Coming Soon</em></button></section></div>}
  </>
}
