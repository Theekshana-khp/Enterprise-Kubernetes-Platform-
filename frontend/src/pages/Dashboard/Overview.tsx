import { useEffect, useState } from 'react'
import { ArrowUpRight, Boxes, FolderKanban, Rocket, Server, TriangleAlert } from 'lucide-react'
import { api, apiError } from '../../services/api'
import type { Activity as ActivityType, DashboardOverview, Project } from '../../types'

export default function Overview() {
  const [overview, setOverview] = useState<DashboardOverview | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [activities, setActivities] = useState<ActivityType[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([
      api.get('/api/dashboard/overview'),
      api.get('/api/dashboard/recent-projects'),
      api.get('/api/dashboard/recent-activities'),
    ]).then(([overviewResponse, projectsResponse, activitiesResponse]) => {
      setOverview(overviewResponse.data)
      setProjects(projectsResponse.data)
      setActivities(activitiesResponse.data)
    }).catch((requestError) => setError(apiError(requestError))).finally(() => setLoading(false))
  }, [])

  if (loading) return <div className="state">Loading workspace…</div>
  if (error) return <div className="error state-error">{error}</div>
  if (!overview) return null

  const metrics = [
    ['Projects', overview.total_projects, FolderKanban, 'blue'],
    ['Active deployments', overview.active_deployments, Rocket, 'violet'],
    ['Running apps', overview.running_applications, Boxes, 'green'],
    ['Failed deployments', overview.failed_deployments, TriangleAlert, 'red'],
  ] as const

  return <div className="overview-page">
    <div className="page-heading"><div><p className="eyebrow">WORKSPACE OVERVIEW</p><h1>Good afternoon</h1></div><span className="live"><i />Live data</span></div>
    <div className="dashboard-tabs"><button className="active">Overview</button><button>Activity</button><button>Infrastructure</button></div>
    <section className="metrics">{metrics.map(([label, value, Icon, color]) => <article className="metric-card" key={label}><div className={`metric-icon ${color}`}><Icon size={19} /></div><div><p>{label}</p><strong>{value}</strong></div></article>)}</section>

    <section className="overview-panels">
      <div className="overview-main-column">
        <article className="panel activity-panel"><div className="panel-head"><div><p className="eyebrow">ACTIVITY</p><h2>Deployment activity</h2></div><button className="panel-action">View all<ArrowUpRight size={14} /></button></div><div className="chart-empty"><div className="chart-bars"><i /><i /><i /><i /><i /><i /><i /></div><div><b>No deployment history</b><p>New activity will appear here.</p></div></div></article>
        <article className="panel recent-panel"><div className="panel-head"><div><p className="eyebrow">PROJECTS</p><h2>Recent projects</h2></div></div>{projects.length ? <div className="table"><div className="table-row table-header"><span>Project</span><span>Branch</span><span>Status</span></div>{projects.map((project) => <div className="table-row" key={project.id}><span className="project-name"><i><FolderKanban size={14} /></i><b>{project.name}</b></span><span>{project.branch || 'main'}</span><span><i className="status-dot" />Active</span></div>)}</div> : <div className="empty-state"><FolderKanban /><b>No projects yet</b><p>Projects from PostgreSQL will appear here.</p></div>}</article>
      </div>
      <div className="overview-side-column">
        <article className="panel cluster-panel"><div className="panel-head"><div><p className="eyebrow">INFRASTRUCTURE</p><h2>Cluster</h2></div></div><div className="cluster-status"><div className="cluster-ring"><Server size={24} /></div><div><span className="cluster-badge">NOT_CONNECTED</span><strong>No cluster connected</strong><p>AWS EKS integration is not enabled for this milestone.</p></div></div></article>
        <article className="panel recent-activity-panel"><div className="panel-head"><div><p className="eyebrow">RECENT</p><h2>Activity</h2></div></div><div className="timeline">{activities.map((activity) => <div className="timeline-item" key={activity.id}><span className={activity.type === 'demo' ? 'timeline-dot demo' : 'timeline-dot'} /><div><b>{activity.title}</b><p>{activity.detail}</p><small>{new Date(activity.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</small></div></div>)}</div></article>
      </div>
    </section>
  </div>
}
