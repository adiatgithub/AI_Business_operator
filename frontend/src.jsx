import React, {useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Layers, Users, CalendarDays, Mail, Plus, Search, X, Sparkles, ArrowUpRight, Clock3, CircleCheck, Inbox, ChevronRight} from 'lucide-react'
import './style.css'

async function api(path, body){
  const response = await fetch('/api'+path,body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {})
  const data = await response.json()
  if(!response.ok) throw Error(data.error || data.detail || 'Request failed')
  return data
}
const date = value => new Date(value).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'})+' IST'
const money = n => '₹'+n.toLocaleString('en-IN')
const pages = [['Leads', Users],['Follow-ups', Mail],['Appointments', CalendarDays]]
const Brand = () => <div className="brand"><Layers size={28}/> Relay</div>
const Tag = ({value}) => <span className={'pill '+value}>{value}</span>

function Modal({close, title, children}){
  useEffect(()=>{
    const dialog=document.querySelector('dialog')
    dialog.showModal()
    return ()=>dialog.close()
  },[])
  return <dialog onCancel={close}><div className="bar"><h2>{title}</h2><button className="plain" aria-label="Close" onClick={close}><X/></button></div>{children}</dialog>
}

function LeadForm({close, saved, live, workspace}){
  const [busy,setBusy]=useState(false), [error,setError]=useState('')
  function sample(e){
    const fields=e.target.closest('form').elements
    const data={name:'Asha Rao', email:'asha'+Date.now().toString().slice(-6)+'@example.test', message:'Can we book a demo of your CRM for our sales team?',budget:35000,days:14}
    for(const [key,value] of Object.entries(data))fields[key].value=value
    fields.consent.checked=true
  }
  async function submit(e){
    e.preventDefault()
    const d=Object.fromEntries(new FormData(e.target))
    setBusy(true)
    try{
      const result=await api('/leads?workspace='+workspace,{...d,consent:!!d.consent,budget:Number(d.budget),days:Number(d.days),message:d.message.replace(/\s+/g,' ')})
      saved(result)
    }catch(err){setError(err.message);setBusy(false)}
  }
  return <Modal close={close} title="New lead"><form onSubmit={submit}>
    {!live && <button type="button" className="light" id="sample" onClick={sample}><Sparkles/> Use sample</button>}
    <label>Full name<input required name="name" maxLength="80"/></label>
    <label>Work email<input required name="email" type="email" maxLength="254"/></label>
    <label>Inquiry<textarea required name="message" rows="3" maxLength="2000"/></label>
    <div className="pair"><label>Budget (₹)<input name="budget" type="number" required min="0"/></label>
    <label>Start in (days)<input name="days" type="number" required min="0"/></label></div>
    <label><input type="checkbox" name="consent"/> Agreed to email follow-up</label>
    {error && <p role="alert">{error}</p>}
    <button type="submit" disabled={busy}>Qualify lead <ChevronRight/></button>
  </form></Modal>
}

function Messages({items}){
  return items.length ? items.map(m=><div key={m.id} className="message">
    <div><b>{m.name} · {m.kind}</b> <Tag value={m.status}/>
    {m.status==='pending' && <p>Due {date(m.due*1000)}</p>}
    {m.status==='preview' && <p>{m.body.split('\n')[0]}</p>}
    {m.status==='failed' && <p>Delivery failed after {m.attempts} attempts.</p>}</div>
    {m.status==='preview' && <a className="action" href={'/meet/'+encodeURIComponent(m.body.split('/').pop())}>Open invite <ArrowUpRight/></a>}
  </div>) : <p className="empty">No follow-ups scheduled.</p>
}

function WorkspaceApp(){
  const [spaces,setSpaces]=useState([]),[current,setCurrent]=useState(null)
  const [error,setError]=useState(''),[adding,setAdding]=useState(false)
  const [shared,setShared]=useState(false),[busy,setBusy]=useState(false)
  function choose(id){
    sessionStorage.setItem('relay-workspace',String(id))
    setCurrent(id)
  }
  useEffect(()=>{
    api('/workspaces').then(({workspaces,shared})=>{
      setSpaces(workspaces)
      setShared(shared)
      const saved=Number(sessionStorage.getItem('relay-workspace'))
      choose(workspaces.find(w=>w.id===saved)?.id ?? workspaces[0].id)
    }).catch(e=>setError(e.message))
  },[])
  async function create(e){
    e.preventDefault()
    setBusy(true)
    try{
      const item=await api('/workspaces',{name:e.target.elements.business.value.trim()})
      setSpaces([...spaces,item])
      choose(item.id)
      setAdding(false)
    }catch(err){setError(err.message)}finally{setBusy(false)}
  }
  if(current===null)return <main className="booking">{error || 'Opening Relay…'}</main>
  const selector=shared?<div className="spaces">
    <select aria-label="Business workspace" value={current} onChange={e=>choose(Number(e.target.value))}>
      {spaces.map(w=><option value={w.id} key={w.id}>{w.name}</option>)}
    </select>
    <button aria-label="Add workspace" title="Add workspace" onClick={()=>{setError('');setAdding(true)}}><Plus/></button>
  </div>:null
  return <>
    <Dashboard key={current} workspace={current} selector={selector}/>
    {adding && <Modal title="New workspace" close={()=>setAdding(false)}>
      <form onSubmit={create}>
        <p>This business will have separate leads, messages and appointment times. Your operator login can access all its workspaces.</p>
        <label>Business name<input name="business" required maxLength={80} autoFocus/></label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy}>Create workspace</button>
      </form>
    </Modal>}
  </>
}

function Dashboard({workspace,selector}){
  const [data,setData]=useState({leads:[],mail:[]}), [error,setError]=useState('')
  const [page,setPage]=useState(0), [stage,setStage]=useState('All stages'), [query,setQuery]=useState('')
  const [modal,setModal]=useState(null), [notice,setNotice]=useState('')
  const {leads,mail,live}=data
  async function refresh(){
    try{setData(await api('/crm?workspace='+workspace));setError('')}catch(e){setError(e.message)}
  }
  useEffect(()=>{refresh();const id=setInterval(refresh,2000);return ()=>clearInterval(id)},[])
  function go(i){setPage(i);setStage('All stages');setQuery('');setNotice('')}
  const rows=leads.filter(l=>(stage==='All stages'||l.stage===stage) && (l.name+' '+l.email).toLowerCase().includes(query.trim().toLowerCase()))
  const active=leads.find(l=>l.id===modal)
  const booked=leads.filter(l=>l.slot).sort((a,b)=>a.slot.localeCompare(b.slot))
  const metrics=[['Total leads',leads.length,Users],['Qualified',leads.filter(l=>l.stage==='Qualified').length,Sparkles],['In review',leads.filter(l=>l.stage==='Review').length,Clock3],['Booked',booked.length,CircleCheck]]
  const close=()=>setModal(null)
  return <div className="shell"><aside><Brand/><small>WORKSPACE</small>{selector}<nav>{pages.map(([name,Icon],i)=>
    <button key={name} className={page===i?'selected':''} onClick={()=>go(i)}><Icon/>{name}</button>)}</nav>
    <footer><span className="avatar">OP</span> Operator</footer></aside>
    <main><div className="bar top"><span>Workspace &nbsp; / &nbsp; <b>{pages[page][0]}</b></span><Tag value={live?'SMTP enabled':'Preview mode'}/></div>
    <section><div className="bar"><h1>{page===0?'Sales pipeline':pages[page][0]}</h1>
    <button id="new" onClick={()=>setModal('new')}><Plus/> New lead</button></div>
    {error && <p role="alert">{error}</p>}
    {notice && <p className="notice" role="status">{notice}</p>}
    <div className="metrics">{metrics.map(([name,count,Icon],i)=><article key={name}><span className={'tile t'+i}><Icon/></span><div>{name}<strong>{count}</strong></div></article>)}</div>
    <div className="panel">
    {page===0 && <><div className="bar filters"><h2>Leads</h2><div className="search"><Search/><input value={query} onChange={e=>setQuery(e.target.value)} aria-label="Search leads" placeholder="Search name or email"/></div>
      <select aria-label="Stage" value={stage} onChange={e=>setStage(e.target.value)}>{['All stages','Qualified','Review','Nurture','Suppressed','Booked'].map(s=><option key={s}>{s}</option>)}</select></div>
      {rows.length ? <div className="scroll"><table><thead><tr>{['Contact','Intent','Budget','Timeline','Stage',''].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map(l=><tr key={l.id} onClick={()=>setModal(l.id)}><td><button className="plain contact"><span className="avatar">{l.name[0]}</span><div>{l.name}<small>{l.email}</small></div></button></td><td>{l.intent}</td><td>{money(l.budget)}</td><td>{l.days} days</td><td><Tag value={l.stage}/></td><td><ChevronRight/></td></tr>)}</tbody></table></div>
      : <div className="empty"><Inbox size={38}/><h2>{leads.length?'No matching leads':'Your pipeline is empty'}</h2>
      {leads.length?<button className="light" onClick={()=>go(0)}>Clear filters</button>:<><p>Add an inquiry to see its intent, budget and next step.</p><button className="light" onClick={()=>setModal('new')}><Plus/>Add first lead</button></>}</div>}</>}
    {page===1 && <Messages items={mail}/>}
    {page===2 && (booked.length?booked.map(l=><div className="message" key={l.id}><div><b>{l.name}</b><p>{l.email}</p></div><b>{date(l.slot)} · 30 min</b></div>):<p className="empty">No appointments booked yet.</p>)}
    </div>
    {!live && <p className="hint">Preview mode saves messages in Follow-ups. No external email is sent.</p>}
    </section></main>
    {modal==='new' && <LeadForm workspace={workspace} close={close} live={live} saved={r=>{close();go(0);setNotice((r.duplicate?'Already in CRM':'Saved')+' · '+r.stage);refresh()}}/>}
    {active && <Modal close={close} title={active.name}><Tag value={active.stage}/><p>{active.email}</p><p>{active.message}</p><b>{money(active.budget)} · {active.days} days</b>
    {active.slot && <p>{date(active.slot)}</p>}<h3>Follow-ups</h3><Messages items={mail.filter(m=>m.lead===active.id)}/></Modal>}
  </div>
}

function Booking(){
  const [info,setInfo]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  async function load(action){
    setBusy(true);setError('')
    try{
      if(action)try{await api(location.pathname,action)}catch(e){setError(e.message)}
      setInfo(await api(location.pathname))
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  useEffect(()=>{load()},[])
  return <div className="booking"><Brand/><div className="panel"><CalendarDays size={32}/>
    {error && <p role="alert">{error}</p>}
    {info && (info.slot?<><h1>Appointment confirmed</h1><p>{date(info.slot)} · 30 minutes</p></>:info.stage==='Suppressed'?<h1>Unsubscribed</h1>:<>
      <h1>Choose a consultation</h1><p>30 minutes · India Standard Time</p>
      <div className="slots">{info.available.map(s=><button key={s} disabled={busy} data-slot={s} onClick={()=>load({slot:s})}>{date(s)}</button>)}</div>
      {!info.available.length && <p>No times available. Check back later.</p>}
      <button className="plain" disabled={busy} onClick={()=>load({unsubscribe:true})}>Unsubscribe</button></>)}
  </div></div>
}

createRoot(document.getElementById('root')).render(location.pathname.startsWith('/meet/')?<Booking/>:<WorkspaceApp/>)
