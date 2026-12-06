import { useState, type FormEvent } from 'react'
import { Eye, EyeOff, Orbit } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { apiError } from '../../services/api'

export default function Login() {
  const [email,setEmail]=useState(''); const [password,setPassword]=useState(''); const [show,setShow]=useState(false)
  const [error,setError]=useState(''); const [loading,setLoading]=useState(false); const {login}=useAuth(); const navigate=useNavigate()
  const submit=async(e:FormEvent)=>{e.preventDefault(); setError(''); if(!email||!password){setError('Email and password are required');return}; setLoading(true); try{await login(email,password); navigate('/dashboard')}catch(err){setError(apiError(err))}finally{setLoading(false)}}
  return <main className="auth-page"><section className="auth-card"><div className="brand"><span className="brand-mark"><Orbit size={22}/></span><b>ORBIT</b></div><h1>Welcome back</h1><p className="muted">Sign in to your cloud platform</p>{error&&<div className="error">{error}</div>}<form onSubmit={submit}><label>Email address<input type="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@company.com"/></label><label>Password<div className="password-field"><input type={show?'text':'password'} value={password} onChange={e=>setPassword(e.target.value)} placeholder="Enter your password"/><button type="button" aria-label="Toggle password" onClick={()=>setShow(!show)}>{show?<EyeOff/>:<Eye/>}</button></div></label><button className="primary" disabled={loading}>{loading?'Signing in…':'Sign in'}</button></form><p className="auth-footer">New to ORBIT? <Link to="/register">Create account</Link></p></section></main>
}
