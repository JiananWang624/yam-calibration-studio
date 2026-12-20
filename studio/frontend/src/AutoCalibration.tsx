import {lazy,Suspense,useEffect,useState,useRef} from 'react'
import {Play,Pause,Square,Download,Pencil,Home} from 'lucide-react'
import {profile} from './profile'
import {blockers,routeAdvice} from './preflight'
import {useLang} from './i18n'
import {type Action,type State,arms,deg,names,num,views} from './model'
import {Modal} from './ui'
import {PoseEditor,neutral,type PoseProfile,type Step} from './PoseEditor'
const Twin=lazy(()=>import('./Twin').then(m=>({default:m.Twin})))
type Props={s:State,act:Action,locked:boolean,linked:boolean}
export function AutoCalibration(props:Props){
 const run=props.s.sequence
 // Never reuse preview approval, drafts or pending confirmation across plans.
 return <Route key={run?.profile+':'+run?.template} {...props}/>
}
function Route({s,act,locked,linked}:Props){
 const en=useLang()==='en',run=s.sequence
 const [profiles,setProfiles]=useState<PoseProfile[]>([]),[editing,edit]=useState(false)
 const selected=profiles.find(p=>p.id===run?.profile)
 const url='/template?profile='+encodeURIComponent(run?.profile??'')
 const [retry,refresh]=useState(0),[failed,fail]=useState(false)
 const [reference,setReference]=useState<number[]>([])
 const [expected,setExpected]=useState<number[][]|null>(null)
 const [station,setStation]=useState<{ref:number[][],board:number[][]}|null>(null)
 const [hash,identify]=useState('')
 const [steps,load]=useState<Step[]>([]),[speed,setSpeed]=useState(3)
 const [index,seek]=useState(0),[play,start]=useState(false),[preview,show]=useState(false)
 const [intent,ask]=useState(''),[ready,rendered]=useState(false)
 const [submitting,submit]=useState(false),[rejection,reject]=useState('')
 const [slow,waiting]=useState(false)
 useEffect(()=>{
   waiting(false)
   if(!preview||ready)return
   const timer=setTimeout(()=>waiting(true),10000)
   return()=>clearTimeout(timer)
 },[preview,ready])
 useEffect(()=>{
   let disposed=false
   fail(false)
   const options={cache:'no-store' as const,signal:AbortSignal.timeout(15000)}
   Promise.all([fetch('/profiles',options),fetch(url,options)]).then(async ([list,r])=>{
    if(!list.ok||!r.ok)throw Error()
    const {profiles}=await list.json()
    const raw=await r.arrayBuffer()
    const bytes=new Uint8Array(await crypto.subtle.digest('SHA-256',raw))
    const digest=Array.from(bytes,v=>v.toString(16).padStart(2,'0')).join('')
    const template=JSON.parse(new TextDecoder().decode(raw))
    if(digest!==run?.template||!profiles.some((p:PoseProfile)=>p.id===run?.profile)||!template.steps?.length)throw Error()
    if(disposed)return
    setProfiles(profiles);identify(digest);load(template.steps);setReference(template.top_center_m)
    // Board orientation the template expects in the overhead optical frame: R_ref^T · R_board_world.
    const ref=template.reference?.left_base_T_top_color,bw=template.board_world
    setExpected(ref&&bw?[0,1,2].map(i=>[0,1,2].map(j=>[0,1,2].reduce((a,k)=>a+ref[k][i]*bw[k][j],0))):null)
    setStation(ref&&bw?{ref,board:bw}:null)
   }).catch(()=>{if(!disposed)fail(true)})
   return()=>{disposed=true}
 },[url,retry,run?.template,run?.profile])
 const durations=useRef<number[]>([])
 useEffect(()=>{
   if(!play)return
   let last=performance.now(),frame=0
   const tick=(now:number)=>{
     const dt=Math.max(0,Math.min(100,now-last))/1000*4
     last=now
     setProgress(dt)
     frame=requestAnimationFrame(tick)
   }
   function setProgress(dt:number){
     seek(pos=>{
       const n=Math.floor(pos)
       if(n>=steps.length)return steps.length
       return Math.min(n+1,pos+dt/durations.current[n])
     })
   }
   frame=requestAnimationFrame(tick)
   return()=>cancelAnimationFrame(frame)
 },[play,steps.length])
 useEffect(()=>{if(index>=steps.length)start(false)},[index,steps.length])
 const detected=s.cameras.top?.board.center_m
 const offset=detected&&reference.length===3?reference.map((v,i)=>(detected[i]-v)*1000):null
 // In-plane turn needed, seen in the overhead image (x right, y down): angle of the board X axis.
 const rv=s.cameras.top?.board.rvec_rad
 const turn=(()=>{
   if(!rv||rv.length!==3||!expected)return null
   const th=Math.hypot(...rv)
   const [x,y,z]=th>1e-9?rv.map(v=>v/th):[1,0,0],c=Math.cos(th),sn=Math.sin(th),C=1-c
   const yaw=(r00:number,r10:number)=>Math.atan2(r10,r00)
   const now=yaw(c+x*x*C,y*x*C+z*sn),want=yaw(expected[0][0],expected[1][0])
   let d=(want-now)*180/Math.PI
   d=((d+540)%360)-180
   return d
 })()
 const guide=offset?[
   Math.abs(offset[0])>=3?(offset[0]>0?(en?`left ${offset[0].toFixed(0)} mm`:`向画面左侧移 ${offset[0].toFixed(0)} mm`):(en?`right ${(-offset[0]).toFixed(0)} mm`:`向画面右侧移 ${(-offset[0]).toFixed(0)} mm`)):'',
   Math.abs(offset[1])>=3?(offset[1]>0?(en?`up ${offset[1].toFixed(0)} mm`:`向画面上方移 ${offset[1].toFixed(0)} mm`):(en?`down ${(-offset[1]).toFixed(0)} mm`:`向画面下方移 ${(-offset[1]).toFixed(0)} mm`)):'',
   turn!==null&&Math.abs(turn)>=1?(turn>0?(en?`turn clockwise ${turn.toFixed(1)}°`:`顺时针转 ${turn.toFixed(1)}°`):(en?`turn counter-clockwise ${(-turn).toFixed(1)}°`:`逆时针转 ${(-turn).toFixed(1)}°`)):'',
   Math.abs(offset[2])>=10?(en?'check the board lies flat on the table':'检查板是否平放在桌面'):'',
 ].filter(Boolean):[]
 // Current board in the left base frame: template overhead reference · measured top_T_board.
 const tv=s.cameras.top?.board.tvec_m
 const nowBoard=(()=>{
   if(!station||!rv||rv.length!==3||!tv||tv.length!==3)return null
   const th=Math.hypot(...rv)
   const [x,y,z]=th>1e-9?rv.map(v=>v/th):[1,0,0],c=Math.cos(th),sn=Math.sin(th),C=1-c
   const R=[[c+x*x*C,x*y*C-z*sn,x*z*C+y*sn],[y*x*C+z*sn,c+y*y*C,y*z*C-x*sn],[z*x*C-y*sn,z*y*C+x*sn,c+z*z*C]]
   const M=[...R.map((r,i)=>[...r,tv[i]]),[0,0,0,1]]
   return station.ref.map(r=>[0,1,2,3].map(j=>r.reduce((a,v,k)=>a+v*M[k][j],0)))
 })()
 const boards=station?{target:station.board,current:nowBoard}:undefined
 const placed=!!offset&&Math.hypot(...offset)<=15&&(turn===null||Math.abs(turn)<=4)
 const held=arms.every(k=>s.arms[k]?.status==='POSE'&&s.arms[k]?.q.length===6&&(s.arms[k]?.age??9)<1)
 const q={left:held?s.arms.left!.q.map(deg):neutral,right:held?s.arms.right!.q.map(deg):neutral}
 const paused=run?.phase==='paused'
 useEffect(()=>{if(run?.active){setSpeed(run.speed);start(false);seek(0)}},[run?.active,run?.speed])
 const progress=run?.active?run.index:Math.max(index,paused?run.index:0)
 const i=Math.min(Math.floor(progress),steps.length-1),step=steps[i]
 const busy=locked||submitting||!!run?.active||arms.some(k=>s.arms[k]?.motion==="moving")
 const issues=blockers(s,en,linked,locked,speed,offset)
 if(!hash||hash!==run?.template)issues.push(en?'Reload the pose profile.':'请重新加载姿态配置。')
 if(!preview)issues.push(en?'Open Preview route to inspect the model before confirming.':'请先点击「预演完整轨迹」查看模型，再确认执行。')
 else if(!ready)issues.push(slow?(en?'Model not ready. Hide and reopen the preview; check WebGL.':'模型未就绪，请收起后重新打开预演，并检查 WebGL。'):(en?'Waiting for the 3D preview…':'正在等待三维预演加载…'))
 const blocked=busy||issues.length>0
 const showChecks=intent==='checks'||blocked
 // If readiness drops during confirmation, require a new Start click.
 useEffect(()=>{if(intent&&blocked)ask('checks')},[intent,blocked])
 if(!run||!step||!selected)return <div className="row wrap">
 {failed?<><span>{en?'Profile unavailable or changed.':'配置不可用或已变更。'}</span><button onClick={()=>refresh(retry+1)}>{en?'Retry':'重试'}</button></>:(en?'Loading profile…':'加载配置中…')}
 {run?.active&&<button className="danger" disabled={locked} onClick={()=>act('halt')}>{en?'Pause':'暂停'}</button>}
 {(paused||run?.active)&&<button disabled={locked} onClick={()=>act('abort')}>{en?'End sequence':'终止标定'}</button>}
 </div>
 if(!run.active){
   const poses={...q}
   const prior={...q}
   const profiles=steps.map((v,j)=>{
     const delta=Math.max(...v.degrees.map((x,n)=>Math.abs(x-prior[v.side][n])))
     if(!paused||j>=run.index)prior[v.side]=v.degrees
     return profile(delta,speed)
   })
   durations.current=profiles.map(v=>v.duration)
   for(const v of steps.slice(paused?run.index:0,i))poses[v.side]=v.degrees
   const k=step.side,t=profiles[i].fraction(progress-i)
   poses[k]=poses[k].map((v,j)=>v+(step.degrees[j]-v)*t)
   Object.assign(q,poses)
 }
 const phases:Record<string,string>={idle:'待命',checking:'路径检查',moving:'移动中',settling:'等待稳定',capture:'采集中',paused:'已暂停',done:'完成',stopped:'已终止',solving:'求解中',homing:'回到起始姿态'}
 const temps=arms.map(k=>{
   const t=(s.arms[k]?.temp??[]).slice(0,6).map(v=>typeof v==='number'?v:NaN)
   const max=Math.max(...t.filter(v=>!isNaN(v)))
   return {k,max:isFinite(max)?max:null,joint:t.indexOf(max)+1,all:t}
 })
 const checking=submitting||run.active&&run.phase==='checking'
 const failure=rejection||run.error
 const startLabel=paused?(en?'Resume':'继续'):(en?'Start auto calibration':'开始自动标定')
 async function confirm(){
   if(showChecks||!intent)return
   start(false);ask('');submit(true);reject('')
   try{
     const ok=await act(intent,{confirmed:true,speed,template:hash},reject)
     if(!ok)reject(old=>old||(en?'Start not confirmed. Check the connection and controller status before retrying.':'启动未确认，请先检查连接和控制状态。'))
   }finally{submit(false)}
 }
 const transit=steps.filter(v=>v.split==='transit').length
 return <article className="panel">
 <header className="row wrap pose-picker">
 <h2>{en?'Pose profile':'姿态配置'}</h2>
 <select aria-label={en?'Pose profile':'姿态配置'} value={selected.id} disabled={busy||paused} onChange={e=>act('profile',{profile:e.target.value})}>
 {profiles.map(p=><option translate="no" key={p.id} value={p.id}>{p.builtin&&!en?(p.id==='yam_diverse'?'双臂 V2 · 多视角':'双臂 V1 · 基准'):p.name}</option>)}
 </select>
 <button disabled={busy||paused||s.jointLimits?.length!==6} onClick={()=>{start(false);edit(true)}}><Pencil/>{en?'Edit poses':'编辑姿态'}</button>
 <a className="button" href={url} download><Download/>JSON</a>
 </header>
 <p>{steps.length-transit} {en?'wrist views':'个腕部姿态'} · {transit} {en?'transit moves · 6 overhead frames · fixed board':'个过渡动作 · 6 张顶部图像 · 固定板位'}</p>
 {editing&&s.jointLimits?.length===6&&<PoseEditor current={selected} profiles={profiles} steps={steps} hash={hash} initial={Math.max(0,Math.ceil(progress)-1)} limits={s.jointLimits}
    disabled={busy||paused} act={act} close={()=>edit(false)}/>}
 {!s.demo&&<p><small>{en?'Board offset in overhead optical frame (measured − template)':'标定板偏移 · 顶部光学系（实测 − 模板）'}　</small>
 <code className={offset&&Math.hypot(...offset)<=15?'green':'amber'}>{offset?offset.map((x,i)=>'XYZ'[i]+' '+x.toFixed(1)).join('　')+' mm':(en?'Board not detected':'未检测到标定板')}</code></p>}
 {!s.demo&&offset&&<p className={placed?'green':'amber'}><b>{en?'Board placement (as seen in the overhead image): ':'摆放引导（按顶部相机画面方向）：'}</b>
 {placed&&!guide.length?(en?'In place ✓':'已到位 ✓'):(guide.join(' · ')||(en?'Fine-tune slightly':'微调即可'))+(placed?(en?' · within tolerance ✓':' · 已在容差内 ✓'):'')}
 <br/><small>{en?'Watch the overhead camera view while moving the board; this updates live. Tolerance: 15 mm, 4°.':'一边看顶部相机画面一边挪板，提示实时更新。容差：15 mm、4°。'}</small></p>}
 <div className="row wrap"><label>{en?'Speed':'速度'}　<input type="range" min="3" max={s.speedLimit??3} value={speed} disabled={busy} onChange={e=>setSpeed(+e.target.value)}/> {speed} °/s</label>
 {speed>(s.speedLimit??3)&&<small>{en?'Hardware limit':'真机上限'} {s.speedLimit??3}°/s</small>}
 <button onClick={()=>{if(preview)rendered(false);show(!preview);start(false)}}>{preview?(en?'Hide model':'收起模型'):(en?'Preview route':'预演完整轨迹')}</button>
 {run.active?<button className="danger" disabled={locked} onClick={()=>act('halt')}><Pause/>{en?'Pause':'暂停'}</button>:<button className="primary" disabled={submitting} onClick={()=>{start(false);ask(paused?'continue':'sequence')}}><Play/>{startLabel}</button>}
 {(paused||run.active)&&<button disabled={locked} onClick={()=>act('abort')}><Square/>{en?'End sequence':'终止标定'}</button>}
 {!run.active&&<button disabled={locked||submitting||!held||arms.some(k=>s.arms[k]?.motion==="moving")} title={en?'Both arms back to the pose held when this task started (usually the folded rest). Pause stops it.':'两臂回到本次任务开始时的保持姿态（通常是折叠静止位）。可随时点暂停。'}
  onClick={()=>act('home')}><Home/>{en?'Return to start pose':'回到起始姿态'}</button>}</div>
 {!s.demo&&<div className="row wrap" style={{gap:12,margin:'10px 0'}}>{temps.map(({k,max,joint,all})=>{
  const color=max===null?'#8aa4bf':max>=65?'#ff5d5d':max>=58?'#ffbd75':'#53dec1'
  return <div key={k} title={all.map((v,j)=>'J'+(j+1)+' '+(isNaN(v)?'–':v.toFixed(0))+' °C').join(' · ')}
   style={{flex:'1 1 220px',border:`2px solid ${color}`,borderRadius:10,padding:'8px 14px',background:color+'14'}}>
   <div style={{fontSize:13,color:'#bcd4ec'}}>{k==='left'?(en?'Left arm · max motor temp':'左臂 · 最高电机温度'):(en?'Right arm · max motor temp':'右臂 · 最高电机温度')}</div>
   <div style={{fontSize:30,fontWeight:700,lineHeight:1.2,color}}>{max===null?'–':`${max.toFixed(0)} °C`}<span style={{fontSize:15,fontWeight:500,marginLeft:10}}>{max===null?'':`J${joint}`}</span></div>
   <div style={{fontSize:12,color:'#8aa4bf'}}>{all.length?all.map((v,j)=>'J'+(j+1)+' '+(isNaN(v)?'–':v.toFixed(0))).join('  '):(en?'no data':'无数据')}{max!==null&&max>=58?(en?'  · rest the arm soon':'  · 建议尽快让手臂回位休息'):''}</div>
  </div>})}</div>}
 <div className="route-status">
 {checking?<strong role="status" className="amber">{en?'Checking route… Keep this window in focus.':'正在检查轨迹… 请保持此窗口在前台。'}</strong>:
 !run.active&&failure?<div role="alert" className="warning">
  <div><strong>{paused?(en?'Paused':'已暂停'):rejection?(en?'Start not confirmed':'启动未确认'):(en?'Sequence stopped':'标定已停止')} · {run.index}/{run.total}</strong>
  <div>{failure}</div>{routeAdvice(failure,en)}</div></div>:
 <strong role="status">{en?run.phase:phases[run.phase]} · {run.index}/{run.total}</strong>}
 {!run.active&&!submitting&&issues.length>0&&<ul className="amber">{issues.map(v=><li key={v}>{v}</li>)}</ul>}
 </div>
 {preview&&!run.active&&!held&&<small className="amber">{en?'Example start pose · preview only':'示例起始姿态 · 仅预演'}</small>}
 {preview&&run.active&&!held&&<p className="amber">{en?'Live feedback unavailable':'缺少实时反馈'}</p>}
 {preview&&(!run.active||held)&&<><Suspense fallback={null}><Twin route side={step.side} actual={q} target={run.active?step.degrees:q[step.side]} valid moving={run.active} speed={speed} onReady={rendered} boards={s.demo?undefined:boards}/></Suspense>
 {!run.active&&<div className="row wrap"><button disabled={!ready} onClick={()=>{if(index>=steps.length||index<progress)seek(paused?run.index:0);start(!play)}}>{play?<Pause/>:<Play/>}{play?(en?'Pause preview':'暂停预演'):index>=steps.length?(en?'Replay route':'重新预演'):(en?'Play route':'播放整条轨迹')} · 4×</button>
 <input style={{flex:1}} type="range" min={paused?run.index:0} max={steps.length} step={.01} value={progress} onChange={e=>{start(false);seek(+e.target.value)}}/>
 {i+1}/{steps.length} · {names[step.side]} · {step.degrees.map(n=>n.toFixed(1)).join(' / ')}°</div>}</>}
 {run.phase==='done'&&run.task===s.data.active&&s.data.result&&!s.data.result.stale&&<div className="row wrap">
 {views.map(k=><b key={k} className={s.data.result!.holdout[k].median_le_5?'green':'amber'}>{names[k]} · {s.data.result!.holdout[k].median_px.toFixed(2)} px</b>)}
 <a className="button" href="/export/json" download><Download/>{en?'Full JSON':'完整 JSON'}</a>
 </div>}
 <progress style={{width:'100%'}} value={run.index} max={run.total}/>
 <div className="row between wrap">{views.map(k=><small key={k}>{names[k]} · {run.task===s.data.active?num(s.data.counts,k,'train')+num(s.data.counts,k,'holdout'):0}/{k==='top'?6:steps.filter(v=>v.side===k&&v.split!=='transit').length}</small>)}</div>
 {intent&&<Modal title={showChecks?(en?'Start checks':'启动条件检查'):(en?'Confirm planned motion':'确认自动运动')} close={()=>ask('')}>
 <b translate="no">{selected.name} · {steps.length} / {hash.slice(0,8)}</b>
 {showChecks?<><ul className="amber" role="status">{issues.length?issues.map(v=><li key={v}>{v}</li>):<li>{en?'State changed. Return to the preview and start again.':'状态已变化，请返回预演后重新点击启动。'}</li>}</ul>
 <button onClick={()=>{ask('');if(!preview)show(true)}}>{!preview?(en?'Preview route':'预演完整轨迹'):(en?'Back':'返回')}</button></>:<>
 <p>{en?'One arm moves at a time. Verify the path, fixed board and free space. The overhead camera and bracket must fit inside the Ø100 mm cylinder on the post axis, Z 660–710 mm (plus 20 mm clearance). After solving, both arms return to their start pose and keep holding.':'逐臂移动。核实路径、板位及净空。顶部相机与支架须位于立柱轴线上直径 100 mm、高度 660–710 mm 的圆柱内（另留 20 mm 余量）。求解后两臂回到起始姿态并继续保持。'}</p>
 <button className="primary" disabled={blocked} onClick={confirm}>{en?'Confirm & run':'确认并执行'} · {speed} °/s</button></>}</Modal>}
 </article>
}
