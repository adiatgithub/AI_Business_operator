import React, {useState} from 'react'
import {Users, CalendarDays, Percent, Wallet} from 'lucide-react'

const pct=(n,total)=>total?(100*n/total).toLocaleString('en-IN',{maximumFractionDigits:1})+'%':'—'
const stages=['Qualified','Review','Nurture','Booked','Suppressed']
const colors=['#6045d7','#cb8008','#4283d3','#148166','#8491a8']

function Breakdown({title,rows,labels,field}){
  return <div className="panel chart">
    <h2>{title}</h2>
    {labels.map((name,i)=>{
      const count=rows.filter(row=>row[field]===name).length
      return <div key={name} className="breakdown">
        <div className="bar"><span>{name}</span><span><b>{count}</b> · {pct(count,rows.length)}</span></div>
        <div className="track"><div style={{width:(rows.length?100*count/rows.length:0)+'%',background:colors[i]}}/></div>
      </div>
    })}
  </div>
}

export default function Analytics({leads,mail}){
  const [period,setPeriod]=useState(0)
  const now=Date.now()
  const cohort=leads.filter(l=>!period || l.created*1000>=now-period*86400000)
  const ids=new Set(cohort.map(l=>l.id))
  const messages=mail.filter(m=>ids.has(m.lead))
  const booked=cohort.filter(l=>l.slot)
  const budget=cohort.filter(l=>l.stage==='Qualified').reduce((sum,l)=>sum+l.budget,0)
  const stats=[
    ['Leads',cohort.length,Users],
    ['Booking rate',pct(booked.length,cohort.length),Percent],
    ['Upcoming calls',booked.filter(l=>Date.parse(l.slot)>now).length,CalendarDays],
    ['Qualified budget','₹'+budget.toLocaleString('en-IN'),Wallet]
  ]
  return <div className="analytics">
    <div className="bar range"><label htmlFor="range">Leads added</label>
      <select id="range" value={period} onChange={e=>setPeriod(Number(e.target.value))}>
        <option value="0">All time</option><option value="7">Last 7 days</option>
        <option value="30">Last 30 days</option><option value="90">Last 90 days</option>
      </select>
    </div>
    <div className="metrics">{stats.map(([name,value,Icon],i)=><article key={name}>
      <span className={'tile t'+i}><Icon/></span><div>{name}<strong>{value}</strong></div>
    </article>)}</div>
    {!cohort.length?<div className="panel empty">No leads added in this period.</div>:<>
      <div className="charts">
        <Breakdown title="Current lead stages" rows={cohort} labels={stages} field="stage"/>
        <Breakdown title="Follow-up status" rows={messages} labels={['preview','pending','sent','cancelled','failed']} field="status"/>
      </div>
      <div className="panel chart">
        <h2>Booking rate by inquiry intent</h2>
        <div className="scroll"><table><thead><tr><th>Intent</th><th>Leads</th><th>Booked</th><th>Rate</th></tr></thead>
          <tbody>{['sales','support','other','uncertain'].map(intent=>{
            const group=cohort.filter(l=>l.intent===intent)
            const count=group.filter(l=>l.slot).length
            return <tr key={intent}><td>{intent}</td><td>{group.length}</td><td>{count}</td><td>{pct(count,group.length)}</td></tr>
          })}</tbody>
        </table></div>
      </div>
      <p className="hint">Booking rate counts leads with a saved appointment, including past calls. Qualified budget totals stated budgets for open qualified leads. All figures use current records for leads added in the selected period.</p>
    </>}
  </div>
}
