import {useEffect,useState} from 'react'
import {Download,RefreshCw,Video} from 'lucide-react'
import {Badge} from './ui'
import {useLang} from './i18n'

const views=['left_wrist','top','right_wrist'] as const
type Entry={id:string,task?:string,fps:number,frames:number,episodes:number,preview:boolean,path:string,
 clips:Record<string,Partial<Record<typeof views[number],string>>>}

export function Recordings(){
 const en=useLang()==='en'
 const [rows,setRows]=useState<Entry[]>([])
 const [exporting,setExporting]=useState(false)
 const [failed,setFailed]=useState('')
 async function downloadJoints(id:string){
   setExporting(true)
   setFailed('')
   try{
     const res=await fetch('/api/teleop/recordings/'+id+'/joints.csv',{cache:'no-store'})
     if(!res.ok||!res.headers.get('content-type')?.includes('text/csv'))throw Error()
     const url=URL.createObjectURL(await res.blob())
     const a=document.createElement('a')
     a.href=url
     a.download=id+'-joints.csv'
     a.click()
     setTimeout(()=>URL.revokeObjectURL(url),30000)
   }catch{setFailed(id)}finally{setExporting(false)}
 }
 const [selection,select]=useState('')
 const [part,choose]=useState('')
 const [revision,refresh]=useState(0)
 const [state,update]=useState('loading')
 useEffect(()=>{
   const ctl=new AbortController()
   update('loading')
   fetch('/api/teleop/recordings/index.json',{signal:ctl.signal,cache:'no-store'})
    .then(r=>{if(!r.ok)throw Error();return r.json()})
    .then(data=>{if(!ctl.signal.aborted){setRows(data);update('ready')}})
    .catch(()=>{if(!ctl.signal.aborted)update('error')})
   return ()=>ctl.abort()
 },[revision])
 const row=rows.find(r=>r.id===selection)??rows[0]
 const parts=row?Object.keys(row.clips):[]
 const current=parts.includes(part)?part:parts[0]
 const labels=en?['Left wrist','Top','Right wrist']:['左腕','顶部','右腕']
 return <article className="panel" data-recordings="">
  <header className="row between wrap">
   <h2><Video/>{en?'Teleop recordings':'遥操作录制'} · {rows.length}</h2>
   <button disabled={state==='loading'} onClick={()=>refresh(v=>v+1)}><RefreshCw/>{en?'Refresh':'刷新列表'}</button>
  </header>
  {state==='error'&&<p role="alert">{en?'Could not load recordings. Reopen Studio after the session ends.':'无法读取录制列表，请在会话结束后重开 Studio。'}</p>}
  {state==='ready'&&!row&&<p>{en?'No local recordings. Pull a dataset after ending a teleop session.':'暂无本地录制。结束遥操作会话后，可在遥操作页拉回数据集。'}</p>}
  {row&&<div className="stack">
   <div className="row wrap">
    <select aria-label={en?'Recording':'选择录制'} value={row.id} onChange={e=>{select(e.target.value);choose('')}}>
      {rows.map(r=><option key={r.id} value={r.id} translate="no">{r.task?r.task+' · ':''}{r.id}</option>)}
    </select>
    <Badge tone={row.preview?'amber':'green'}>{row.preview?(en?'Video copy':'视频副本'):'LeRobot v3'}</Badge>
    <span>{row.episodes} {en?'takes':'条'} · {row.frames} {en?'frames':'帧'} · {row.fps} FPS · {row.fps>0?(row.frames/row.fps).toFixed(2):'—'} s</span>
    <button disabled={exporting||row.preview} onClick={()=>void downloadJoints(row.id)}>
      <Download/>{exporting?(en?'Exporting…':'导出中…'):(en?'Download joint data (CSV)':'下载关节数据（CSV）')}
    </button>
    {parts.length>1&&<select aria-label={en?'Video segment':'视频分段'} value={current} onChange={e=>choose(e.target.value)}>
     {parts.map(k=><option key={k}>{k}</option>)}</select>}
   </div>
   {failed===row.id&&<p role="alert">{en?'Export failed. Check the dataset is complete and reopen Studio.':'导出失败，请确认会话已结束、数据集已完整拉回，并重开 Studio。'}</p>}
   {row.preview?<small>{en?'Video only. After ending the session, pull the dataset in Teleop and refresh this list.':'当前仅有视频。结束会话后，在「遥操作」点击「拉回数据集」，再刷新列表即可下载关节数据。'}</small>:
    <small>{en?'Entire session · time (s), measured and target joint angles (rad) and grippers':'整场会话 · 时间戳（秒）、双臂关节角（弧度）及夹爪的实测值和目标值'}</small>}
   <div className="three">{views.map((v,i)=>{
    const src=row.clips[current][v]
    return <section className="camera" key={v}>
     <header className="row between"><h3>{labels[i]}</h3>
      {src&&<a className="button" download={row.id+'-'+current+'-'+v+'.mp4'} href={src}><Download/>{en?'Download':'下载'}</a>}
     </header>
     {src?<video key={src} aria-label={labels[i]} controls playsInline preload="metadata" style={{width:'100%',aspectRatio:'848 / 480',background:'#090d12'}} src={src}/>:<p>{en?'Video unavailable':'暂无该路视频'}</p>}
    </section>
   })}</div>
   <code translate="no" style={{overflowWrap:'anywhere'}}>{row.path}</code>
  </div>}
 </article>
}
