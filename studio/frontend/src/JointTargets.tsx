import {useEffect,useState,useRef,lazy,Suspense} from 'react'
const Twin=lazy(()=>import('./Twin').then(m=>({default:m.Twin})))
import {ArrowRight,RotateCcw,SlidersHorizontal} from 'lucide-react'
import {arms,deg,fmt,movingArm,type State,type Wrist,type Action} from './model'
import {Modal,Tabs} from './ui'
import {useLang} from './i18n'
import {routeAdvice} from './preflight'

type Draft={from:number[],goal:number[],fields:(string|null)[]}
type Props={s:State,linked:boolean,locked:boolean,act:Action}
const armName={left:'左臂 A',right:'右臂 B'}
type Check={query:string,ok:boolean,message:string}
function useClearance(query:string){
 const [result,set]=useState<Check|null>(null)
 useEffect(()=>{
   set(null)
   if(!query)return
   const abort=new AbortController()
   const timer=window.setTimeout(async()=>{
     try{
       const r=await fetch('/clearance?'+query,{signal:AbortSignal.any([abort.signal,AbortSignal.timeout(8000)]),cache:'no-store'})
       if(!r.ok)throw Error()
       const data=await r.json()
       if(typeof data.ok!=='boolean'||typeof data.message!=='string')throw Error()
       if(!abort.signal.aborted)set({query,ok:data.ok,message:data.message})
     }catch{
       if(!abort.signal.aborted)set({query,ok:false,message:'路径检查不可用，请检查后台版本或重新编辑目标。'})
     }
   },200)
   return()=>{clearTimeout(timer);abort.abort()}
 },[query])
 return query&&result?.query===query?result:null
}
export function JointTargets({s,linked,locked,act}:Props){
 const en=useLang()==='en'
 const [side,select]=useState<Wrist>('left')
 const [draft,setDraft]=useState<Draft|null>(null)
 const [confirm,ask]=useState(false)
 const [rendered,setRendered]=useState(false)
 const [speed,setSpeed]=useState(3)
 const speedLimit=s.speedLimit??3
 const motion=movingArm(s)
 const limits=s.jointLimits
 const online=linked&&s.control&&s.connected&&s.teach==='running'
 const fresh=online&&arms.every(k=>{
   const a=s.arms[k]
   return a&&a.age<1&&a.q.length===6&&a.q.every(Number.isFinite)
 })
 const held=fresh&&arms.every(k=>s.arms[k]?.status==='POSE'&&s.arms[k]?.hold&&s.arms[k]?.motionReady&&s.arms[k]?.goal?.length===6)
 const ready=held&&!motion&&!s.data.auto
 const reset=()=>{setDraft(null);ask(false)}
 const example=linked&&s.teach==='off'
 const editable=example||(!locked&&ready)
 const actualFor=(k:Wrist)=>linked&&(s.arms[k]?.age??99)<1?s.arms[k]?.q.map(deg):undefined
 const left=actualFor('left'),right=actualFor('right')
 const lastPose=useRef<Record<Wrist,number[]>|null>(null)
 if(example)lastPose.current=null
 else if(left&&right)lastPose.current={left,right}
 const actual=lastPose.current??{left:[0,90,90,0,0,0],right:[0,90,90,0,0,0]}
 const frozen=!example&&!(left&&right)
 const shownSide=motion||side
 const liveTarget=motion?s.arms[motion]?.motionTarget?.map(deg):null
 const q=example?actual[side]:actualFor(side)
 const drift=!!(draft&&q&&draft.from.some((v,i)=>Math.abs(v-q[i])>1))
 useEffect(()=>{reset()},[s.token,s.data.active,ready,side,example])
 useEffect(()=>{if(drift||locked)ask(false)},[drift,locked])
 const from=draft?.from??q??[]
 const goal=draft?.goal??s.arms[side]?.goal?.map(deg)??from
 const resting=goal.flatMap((v,i)=>limits?.[i]&&v>=(s.startLimits?.[i]?.[0]??limits[i][0])&&v<limits[i][0]?[i]:[])
 const degrees=goal.map((v,i)=>{
   const field=draft?.fields[i]
   return field==null?(resting.includes(i)?limits![i][0]:v):field.trim()===''?NaN:Number(field)
 })
 const invalid=(limits??[]).map(([lo,hi],i)=>!Number.isFinite(degrees[i])||degrees[i]<lo||degrees[i]>hi)
 const changed=degrees.some((v,i)=>Math.abs(v-goal[i])>1e-6)
 const query=draft&&changed&&!invalid.some(Boolean)&&!drift&&(ready||example)
   ?new URLSearchParams({side,start:goal.join(','),end:degrees.join(',')}).toString():''
 const check=useClearance(query)
 if(!limits||limits.length!==6||!limits.every(([l,h])=>Number.isFinite(l)&&Number.isFinite(h)&&l<h)){
   return <article className="panel"><h2>关节目标</h2><p>未收到关节软限位。请在结束示教后从托盘退出并重新启动 Studio。</p></article>
 }
 const disabled=locked||!ready||!rendered||!check?.ok||speed>speedLimit
 function change(i:number,text:string){
   if(!q||!editable||drift)return
   const fields=draft?.fields.slice()??Array(6).fill(null)
   fields[i]=text
   setDraft({from:draft?.from??q,goal,fields})
 }
 const hint=motion?armName[motion]+' 运动中，失焦将自动暂停。暂停保持最后指令，不是急停。'
   :example?'仅供试拖，示例角度不是实机反馈。启动示教会清空草稿。'
   :!online?'请在控制端启动双臂重力补偿。':!fresh?'等待两臂实时反馈。'
   :!held?'请先将双臂切换到「六轴保持」。旧示教版本请重启。':s.data.auto?'请先停止自动采集。'
   :drift?'起始角变化超过 1°，请重置。':invalid.some(Boolean)?'检查红色目标值，必须在软限位内。'
   :'编辑不触发运动。确认后单臂执行，窗口失焦将暂停。'
 return <div className="two"><article className="panel targets">
  <header className="row between wrap"><h2><SlidersHorizontal/>关节目标</h2>
    <Tabs<Wrist> value={side} options={[['left',armName.left],['right',armName.right]]} set={select} disabled={!!motion||(locked&&!example)}/>
  </header>
  <div className="target-line muted"><span>轴</span><span>{example?'示例':'实测'} °</span><span>软限位 °</span><span>目标 °</span></div>
  {limits.map(([lo,hi],i)=>{
    const min=Math.ceil(lo*10)/10,max=Math.floor(hi*10)/10
    const label=armName[side]+' J'+(i+1)
    const field=draft?.fields[i]??(Number.isFinite(degrees[i])?fmt(degrees[i],2):'')
    return <div className="target-line" key={i}>
     <b>J{i+1}</b><code>{fmt(q?.[i],2)}</code>
     <div className="row tight"><small>{min}</small>
       <input type="range" aria-label={label+' 滑杆'} min={min} max={max} step={.1} value={Number.isFinite(degrees[i])?degrees[i]:(min+max)/2} disabled={!editable||drift} onChange={e=>change(i,e.target.value)}/>
       <small>{max}</small>
     </div>
     <input type="number" aria-label={label+' 目标角度'} min={lo} max={hi} step="any" aria-invalid={editable&&invalid[i]} disabled={!editable||drift} value={field} onChange={e=>change(i,e.target.value)}/>
    </div>
  })}
  <label className="row wrap">{en?'Speed':'关节速度'} <small>3</small>
   <input type="range" style={{flex:1,minWidth:90}} min={3} max={speedLimit} step={1} value={speed}
    aria-label="关节速度" disabled={!!motion||confirm} onChange={e=>setSpeed(Number(e.target.value))}/>
   <small>{speedLimit}</small><strong>{speed} °/s</strong>
  </label>
  {speed>speedLimit&&<small className="amber">仅供模拟 · 当前真机上限 {speedLimit} °/s</small>}
  <small role="status" className={drift||ready&&invalid.some(Boolean)?'amber':''}>{hint}</small>
  {ready&&resting.length>0&&<small className="amber">{resting.map(i=>'J'+(i+1)).join(' / ')}
    {en?' · Resting below the working range. Preview includes inward recovery to the displayed target.':' · 自然下垂，已预填向内恢复目标。预览包含这些轴的运动，确认后才执行。'}</small>}
  {query&&<small role="status" className={check&&!check.ok?'amber':''}>{check?(check.ok?'路径检查通过 · ':'禁止执行 · ')+check.message:'检查整段路径与桌面、立柱的间距…'}</small>}
  {check&&!check.ok&&routeAdvice(check.message,en)&&<small className="amber">{routeAdvice(check.message,en)}</small>}
  <div className="row tight"><button disabled={!draft||!editable} onClick={reset}><RotateCcw/>重置</button>
   <button className="primary flex-1" disabled={disabled} onClick={()=>ask(true)}>预览{armName[side]}动作 <ArrowRight/></button>
  </div>
  {confirm&&!disabled&&<Modal title={(s.demo?'模拟 · ':'真机 · ')+armName[side]+' 目标确认'} close={()=>ask(false)}>
   <div className="target-preview"><span>轴</span><span>起始 °</span><span>目标 °</span><span>变化 °</span>
    {degrees.map((v,i)=><div className="contents" key={i}><b>J{i+1}</b><code>{fmt(from[i],2)}</code><code>{fmt(v,2)}</code><code>{fmt(v-from[i],2)}</code></div>)}
   </div>
   <p>仅移动{armName[side]}，另一臂保持。{resting.length?(en?'Resting axes also move to the displayed targets.':'自然下垂轴也会移动至上表目标。'):'未编辑轴维持原保持目标。'}指令速度上限 {speed}°/s。窗口失焦会暂停，暂停后需重新设置目标。</p>
   <div className="warning">{en?'Model checks are approximate. Verify the actual path, mounting hardware and surrounding space.':'模型净空检查为近似结果，请核对整段实际路径、安装支架和周边空间。'}</div>
   <div className="row end"><button onClick={()=>ask(false)}>返回编辑</button>
    <button className="primary" disabled={disabled} onClick={()=>{reset();act('move',{side,speed,degrees,from,edited:degrees.map((_,j)=>draft?.fields[j]!=null||resting.includes(j))})}}>确认执行{armName[side]}</button>
   </div>
  </Modal>}
 </article><div>
 {example&&<small className="amber">示例姿态 · 未连接电机 · 不可执行</small>}
 {frozen&&lastPose.current&&<small className="amber">反馈中断 · 模型已冻结</small>}
 {(example||lastPose.current)?<Suspense fallback={<p>加载双臂模型…</p>}>
 <Twin side={shownSide} actual={actual} target={liveTarget??(draft&&!motion?degrees:actual[shownSide])}
  speed={speed} moving={!!motion} valid={!frozen&&(!!motion||(!drift&&!invalid.some(Boolean)))} onReady={setRendered}/>
 </Suspense>:<div className="panel">等待两臂反馈，暂不显示虚拟姿态</div>}
 </div></div>
}
