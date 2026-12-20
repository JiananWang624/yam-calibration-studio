import {useLang} from './i18n'
import {useEffect,useState} from 'react'
import {AlertTriangle,ArrowRight,Bot,ChartNoAxesCombined,Check,ChevronRight,CircleStop,Focus,LockKeyhole,Play,ScanLine,Square,Undo2,UnlockKeyhole} from 'lucide-react'
import {type State,type Split,type Action,arms,views,fmt,deg,num,names,online,movingArm,canStopDuringWork} from './model'
import {Badge,Modal,Switch,Tabs} from './ui'

type Props={s:State,act:Action,locked:boolean,linked:boolean}
export const teaching=(s:State)=>s.teach==='fault'?s.armActive!==false:!['off','stopped'].includes(s.teach)
export function ArmControls({s,act,locked,linked,details,quit,resetQuit,endPending}:{details?:()=>void,quit?:boolean,resetQuit?:()=>void,endPending:boolean}&Props){
 const en=useLang()==='en'
 const live=teaching(s)
 const recover=s.teach==='fault'&&!live
 const [confirm,ask]=useState<'start'|'stop'|null>(null)
 const [text,write]=useState(''),[parked,park]=useState(false)
 const start=confirm==='start'
 const ok=linked&&s.teach==='running'&&arms.every(side=>(s.arms[side]?.age??999)<1)
 const status:Record<string,string>={off:'未启动',starting:'启动中',running:ok?'运行中':'等待反馈',stopping:'结束中',fault:'异常，请核对两臂'}
 const blocked=endPending||(locked&&!(live&&canStopDuringWork(s,linked)))||s.teach==='stopping'||(!live&&!s.connected)
 const disabled=locked||!ok||!!movingArm(s)
 useEffect(()=>{if(quit){park(false);ask('stop');resetQuit?.()}},[quit])
 function wrist(side:string,hold:boolean){act('pose',{side,hold})}
 useEffect(()=>{if(!linked||!s.control||recover||live===start||(!live&&!s.connected))ask(null)},[linked,s.control,live,confirm,s.connected,recover])
 return <article className="panel">
   <header className="row between"><h2><Bot/>双臂控制</h2>{details&&<button className="link" onClick={details}>关节详情<ChevronRight/></button>}</header>
   <div className="controlbody">
   {arms.map((side,i)=>{
     const a=s.arms[side],fresh=linked&&!!a&&a.age<1
     const failed=linked&&s.teach==='fault'&&!fresh
     const recent=failed?[...s.logs].reverse():[]
     const startIndex=recent.findIndex(line=>line.includes('等待两臂独立反馈'))
     const motor=failed?recent.slice(0,startIndex<0?recent.length:startIndex)
       .map(line=>line.match(/fail to communicate with the motor (\d+) .*channel '(can[01])'/))
       .find(match=>match?.[2]==='can'+i)?.[1]:undefined
     return <div key={side} className="armrow">
      <div className="row"><b>{i?'右臂':'左臂'}</b><code>can{i}</code></div>
      <Badge tone={fresh?'green':live||failed?'amber':'muted'}>{!linked?'状态未知':fresh?(a.motion==='moving'?'运动中':a.status==='POSE'?'六轴保持':a.status==='FREE'?'可拖动':a.status==='HOLD'?'仅 J6':'保持异常'):failed?(motor?motor+' 号电机通信失败':'故障 · 无反馈'):live?'等待反馈':'未运行'}</Badge>
      {linked&&!fresh&&(failed||s.teach==='running'||s.teach==='starting')&&<small className="amber" style={{gridColumn:'1 / -1',gridRow:2,whiteSpace:'normal'}}>
       {recover?(en?'No feedback. Run preflight, then restart gravity compensation.':'无反馈。请重新预检后再次启动重力补偿。'):(en?'If feedback stays missing, support both arms, end gravity compensation, then start it again.':'若持续无反馈，请先托稳双臂，关闭重力补偿后再点击启动重力补偿重试。')}
      </small>}
      <small className="angle">J6　{fresh&&a.q?fmt(deg(a.q[5])):'—'}°</small>
      <button disabled={disabled} className={fresh&&a.hold?'selected':''} onClick={()=>wrist(side,!a?.hold)}>{fresh&&a.hold?<UnlockKeyhole/>:<LockKeyhole/>}{fresh&&a.hold?'恢复拖动':'整臂保持'}</button>
     </div>
   })}
   <div className="row between wrap"><Badge tone={ok?'green':live?'amber':'muted'}>{linked?status[s.teach]||s.teach:'控制状态未知'}</Badge><div className="row tight"><button disabled={disabled} onClick={()=>wrist('both',true)}>双臂保持</button><button disabled={disabled} onClick={()=>wrist('both',false)}>双臂拖动</button></div></div>
   {recover?<button className="full outline" disabled={blocked} onClick={()=>act('check')}>示教进程已退出 · 重新预检</button>:
   <button className={'full '+(live?'danger':'primary')} disabled={blocked} onClick={()=>{write('');park(false);ask(live?'stop':'start')}}>{live?<CircleStop/>:<Play/>}{live?'结束双臂补偿':'启动双臂重力补偿'}</button>}
   {s.data.auto&&<small>停放两臂后结束补偿，后台将暂停自动采集。</small>}
   </div>
   {confirm&&<Modal title={start?'启动双臂重力补偿':'结束双臂重力补偿'} close={()=>ask(null)}>
     <p className="warning"><AlertTriangle/>{start?'两臂将同时使能，两个夹爪可能自动开合。工作区内没有自动避碰。失联可能导致双臂失去支撑。':'结束后两臂会同时失去主动支撑。请先在补偿开启时将两臂放稳。'}</p>
     <label className="row"><input type="checkbox" checked={parked} onChange={e=>park(e.target.checked)}/>{start?'已确认两臂独立承托、防坠到位，人员远离夹爪，无其他控制程序。':'两臂均已由独立托架承重，不依靠电机或人手保持姿态。'}</label>
     {start&&<label className="field">输入 BOTH 确认同时使能<input autoComplete="off" value={text} onChange={e=>write(e.target.value)} placeholder="BOTH"/></label>}
     <div className="row end"><button onClick={()=>ask(null)}>取消</button><button className={start?'primary':'danger'} disabled={blocked||!parked||(start&&text!=='BOTH')||live===start} onClick={()=>{ask(null);act('teach',{enabled:start,confirmed:true})}}>{start?'确认启动':'确认结束补偿'}</button></div>
   </Modal>}
 </article>
}
export function Joints({s,linked}:{s:State,linked:boolean}){
 const limits=[[-150,180],[0,210],[0,180],[-97,90],[-90,90],[-120,120]]
 return <div className="two">{arms.map((side,i)=>{
 const arm=s.arms[side],a=linked&&arm&&arm.age<1?arm:undefined
 return <article className="panel" key={side}>
 <header className="row between"><h2>{i?'右臂 B · can1':'左臂 A · can0'}</h2><small>YAM-2607029{i?3:4}</small></header>
 <div className="joint"><span>轴</span><span>模型限位</span><span>角度 °</span><span>rad/s</span><span>N·m</span></div>
 {limits.map(([lo,hi],j)=>{const q=deg(a?.q?.[j]??NaN)
 return <div className="joint" key={j}><b>J{j+1}</b><div className="bar" title={lo+'° ~ '+hi+'°'}>{Number.isFinite(q)&&<i style={{left:Math.max(0,Math.min(100,(q-lo)*100/(hi-lo)))+'%'}}/>}</div><code className={q<lo||q>hi?'amber':''}>{fmt(q,2)}</code><code>{fmt(a?.vel?.[j],3)}</code><code>{fmt(a?.eff?.[j],2)}</code></div>})}
 <div className="spec"><span>位置 XYZ · mm</span><code>{a?.xyz?.map(n=>fmt(n*1000)).join('  ')||'—'}</code><span>姿态 RPY · °</span><code>{a?.rpy?.map(n=>fmt(n)).join('  ')||'—'}</code><span>夹爪反馈</span><code>{fmt(a?.gripper,3)}</code><span>保持偏差 °</span><code>{a?.hold&&a.errors?.length===6?a.errors.map((e,j)=>'J'+(j+1)+' '+fmt(e,2)).join('  '):'—'}</code><span>反馈状态</span><code>{a?.status||'无新鲜反馈'}</code></div>
 </article>})}</div>
}
export function Capture({s,act,locked,linked,openNew,openResult}:Props&{openNew:()=>void,openResult:()=>void}){
 const d=s.data
 const [split,set]=useState<Split>(d.split||'train')
 const en=useLang()==='en'
 const [undo,ask]=useState(false)
 const [sound,enable]=useState(()=>localStorage.getItem('yam-sound')!=='off')
 const mode=d.auto?d.split:split
 const ready=linked&&!movingArm(s)&&s.teach==='running'&&arms.every(side=>(s.arms[side]?.age??999)<1)&&s.camera==='running'&&views.some(k=>online(s.cameras[k]))
 const blocked=locked||!d.active||!ready||d.auto
 const canSolve=views.every(k=>num(d.counts,k,'train')>=(k==='top'?3:15)&&num(d.counts,k,'holdout')>=3)
 const capture=()=>act('capture',{split:mode})
 useEffect(()=>{
   function key(e:KeyboardEvent){
     if(e.code==='Space'&&!e.repeat&&!blocked&&e.target===document.body&&!document.querySelector('[role=dialog]')){
       e.preventDefault();capture()
     }
   }
   window.addEventListener('keydown',key)
   return()=>window.removeEventListener('keydown',key)
 },[mode,blocked,act])
 const count=d.samples.filter(v=>!v.excluded).length
 useEffect(()=>{
   if(!sound||!count||!d.auto||!s.control)return
   try{
     const ac=new AudioContext()
     const osc=ac.createOscillator(),gain=ac.createGain()
     osc.frequency.value=880;gain.gain.value=.035;gain.gain.exponentialRampToValueAtTime(.001,ac.currentTime+.11)
     osc.connect(gain).connect(ac.destination);osc.start();osc.stop(ac.currentTime+.12)
     return()=>{ac.close()}
   }catch{}
 },[count])
 return <article className="panel">
  <header className="row between wrap"><h2><Focus/>标定采集</h2><Tabs<Split> options={[['train','训练组'],['holdout','验证组']]} value={mode} set={set} disabled={d.auto}/></header>
  <div className="controlbody">
  {views.map(k=>{
    const n=num(d.counts,k,mode), max=k==='top'?3:mode==='train'?20:5
    return <div key={k} className="counter"><b>{names[k]}</b><div className="bar"><span style={{width:Math.min(n*100/max,100)+'%'}}/></div><code>{n} <small>/ {max}</small></code></div>
  })}
  <div className="row between wrap"><small>{!d.active?'请先新建标定任务':d.auto?'自动采集中，移动后静止等待保存':d.advice||'两腕分别计数，采样时保持静止'}</small><Switch label="提示音" checked={sound} toggle={()=>{localStorage.setItem('yam-sound',sound?'off':'on');enable(!sound)}}/></div>
  {!d.active?<button className="primary full" disabled={locked} onClick={openNew}>新建标定任务<ArrowRight/></button>:<div className="row tight wrap">
   <button className={'flex-1 '+(d.auto?'danger':'primary')} disabled={locked||(!ready&&!d.auto)} onClick={()=>act('auto',{enabled:!d.auto,split:mode})}>{d.auto?<Square/>:<ScanLine/>}{d.auto?'停止自动采集':'自动采集'}</button>
   <button disabled={blocked} onClick={capture} title="空格键采集">手动采集</button>
   <button title="撤销上一组" disabled={locked||d.auto||!count} onClick={()=>ask(true)}><Undo2/></button>
   <button title="每腕至少 15 个训练姿态和 3 个验证姿态" disabled={locked||d.auto||!canSolve} onClick={async()=>{if(await act('solve'))openResult()}}><ChartNoAxesCombined/>求解</button>
  </div>}
  {d.active&&count>0&&<>
   <div className="row between"><small>{en?'Latest samples':'最近采集'}</small>
   <button disabled={locked} onClick={()=>act('drop',{id:d.samples.find(x=>!x.excluded)?.id})}>{en?'Delete latest sample':'删除最近一条'}</button></div>
   <div className="three">{views.map(k=>{
     const v=d.samples.find(x=>x.side===k&&!x.excluded)
     return v?<section key={k}><img className="full" alt={names[k]} src={'/thumb/'+v.id}/><small>{names[k]} · {fmt(v.rms,2)} px</small>
     <button disabled={locked} onClick={()=>act('drop',{id:v.id})}>{en?'Delete':'删除'}</button></section>:<div key={k}/>
   })}</div></>}
  {d.message&&<small role="status">{d.message}</small>}
  </div>
  {undo&&<Modal title="撤销最近一组采集" close={()=>ask(false)}><p>将最近一组排除在求解之外，原始样本仍可在数据管理中查看。</p><button disabled={locked||d.auto} onClick={()=>{ask(false);act('undo')}}>确认撤销</button></Modal>}
 </article>
}

