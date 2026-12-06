import { useEffect, useState, type FormEvent } from 'react'
import { FolderKanban, Plus, Search, GitBranch, MoreHorizontal, X } from 'lucide-react'
import { api, apiError } from '../services/api'
import type { Project } from '../types'

export default function Projects(){
  const [projects,setProjects]=useState<Project[]>([])
  const [error,setError]=useState('')
  const [loading,setLoading]=useState(true)
  const [showModal,setShowModal]=useState(false)
  const [query,setQuery]=useState('')
  const [name,setName]=useState('')
  const [description,setDescription]=useState('')
  const [branch,setBranch]=useState('main')
  const [saving,setSaving]=useState(false)
  const [tab,setTab]=useState<'All'|'Active'|'Archived'>('All')

  const load=()=>{api.get<Project[]>('/api/projects').then(r=>setProjects(r.data)).catch(e=>setError(apiError(e))).finally(()=>setLoading(false))}
  useEffect(load,[])

  const createProject=async(e:FormEvent)=>{e.preventDefault();setError('');if(!name.trim()){setError('Project name is required');return};setSaving(true);try{await api.post('/api/projects',{name:name.trim(),description:description.trim(),branch:branch.trim()||null,status:'active'});setName('');setDescription('');setBranch('main');setShowModal(false);load()}catch(e){setError(apiError(e))}finally{setSaving(false)}}
  const visible=projects.filter(p=>p.name.toLowerCase().includes(query.toLowerCase())).filter(p=>tab==='All'||(tab==='Active'&&p.status==='active')||(tab==='Archived'&&p.status==='archived'))

  return (
    <>
      <div className="page-heading">
        <div>
          <p className="eyebrow">WORKSPACE</p>
          <h1>Projects</h1>
        </div>
        <button className="new-project-button" onClick={()=>setShowModal(true)}>
          <Plus size={17}/>New project
        </button>
      </div>
      <div className="project-tabs">
        {(['All','Active','Archived'] as const).map(item=>
          <button key={item} className={tab===item?'active':''} onClick={()=>setTab(item)}>
            {item}
            <span>{item==='All'?projects.length:projects.filter(p=>item==='Active'?p.status==='active':p.status==='archived').length}</span>
          </button>
        )}
      </div>
      <section className="project-toolbar">
        <div className="search-box">
          <Search size={16}/>
          <input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search projects"/>
        </div>
        <span>{projects.length} project{projects.length===1?'':'s'}</span>
      </section>
      {error&&<div className="error state-error">{error}</div>}
      <section className="project-panel">
        {loading?<div className="state">Loading projects…</div>:visible.length?<div className="project-list">
          {visible.map(p=>
            <article className="project-row" key={p.id}>
              <div className="project-avatar">
                <FolderKanban size={19}/>
              </div>
              <div className="project-info">
                <h2>{p.name}</h2>
                <p>{p.description||'No description provided'}</p>
              </div>
              <div className="project-meta">
                <GitBranch size={14}/>{p.branch||'main'}
              </div>
              <span className={`project-status ${p.status}`}>{p.status}</span>
              <button className="icon-button" aria-label="Project menu">
                <MoreHorizontal size={18}/>
              </button>
            </article>
          )}
        </div>:<div className="empty-state project-empty">
          <div className="empty-icon">
            <FolderKanban size={24}/>
          </div>
          <b>{query?'No matching projects':'Create your first project'}</b>
          <p>{query?'Try a different search term':'Projects give your deployments a dedicated workspace.'}</p>
          {!query&&<button className="new-project-button" onClick={()=>setShowModal(true)}>
            <Plus size={17}/>Create project
          </button>}
        </div>}
      </section>
      {showModal&&
        <div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setShowModal(false)}}>
          <form className="project-modal" onSubmit={createProject}>
            <div className="modal-head">
              <div>
                <p className="eyebrow">NEW PROJECT</p>
                <h2>Create project</h2>
              </div>
              <button type="button" className="icon-button" onClick={()=>setShowModal(false)}>
                <X size={18}/>
              </button>
            </div>
            <label>
              Project name
              <input value={name} onChange={e=>setName(e.target.value)} placeholder="Payments API" autoFocus/>
            </label>
            <label>
              Description
              <textarea value={description} onChange={e=>setDescription(e.target.value)} placeholder="What does this project do?"/>
            </label>
            <label>
              Default branch
              <input value={branch} onChange={e=>setBranch(e.target.value)} placeholder="main"/>
            </label>
            <div className="modal-actions">
              <button type="button" className="secondary-button" onClick={()=>setShowModal(false)}>Cancel</button>
              <button className="new-project-button" disabled={saving}>{saving?'Creating…':'Create project'}</button>
            </div>
          </form>
        </div>
      }
    </>
  )
}
