import {useEffect,useState,useRef} from 'react'
import {CameraOff,Focus,Maximize2,Minus,Plus,RotateCcw,Scan,Video} from 'lucide-react'
import {type Action,type Camera,type Side,type State,views,fmt,names,online,devices} from './model'
import {Badge,Modal,Switch,Tabs} from './ui'

const modes=[['rgb','RGB'],['depth','深度'],['both','RGB-D']] as const
type Mode=typeof modes[number][0]
function Frame({side,mode,overlay,live,enlarged=false}:{side:Side,mode:Mode,overlay:boolean,live:boolean,enlarged?:boolean}){
 const ref=useRef<HTMLImageElement>(null)
 const [loaded,ready]=useState(false)
 const [scale,set]=useState(1)
 const [offset,move]=useState([0,0])
 function zoom(d:number){set(s=>Math.min(4,Math.max(1,s+d)))}
 useEffect(()=>{
   const img=ref.current;ready(false)
   if(!live||!img)return
   let timer=0,closed=false
   function next(){
     if(closed||!img)return
     if(document.hidden){timer=window.setTimeout(next,350);return}
     img.src='/frame/'+side+'?mode='+mode+'&overlay='+Number(overlay)+'&t='+Date.now()
   }
   img.onload=()=>{if(!closed){ready(true);timer=window.setTimeout(next,120)}}
   img.onerror=()=>{if(!closed){ready(false);timer=window.setTimeout(next,600)}}
   next()
   return()=>{closed=true;clearTimeout(timer);img.onload=img.onerror=null;img.removeAttribute('src')}
 },[side,mode,overlay,live])
 useEffect(()=>{
   const node=ref.current?.parentElement
   if(!enlarged||!node)return
   function wheel(e:WheelEvent){e.preventDefault();zoom(e.deltaY<0?.25:-.25)}
   node.addEventListener('wheel',wheel,{passive:false});return()=>node.removeEventListener('wheel',wheel)
 },[enlarged])
 const ok=live&&loaded
 return <div className={'frame '+mode+(enlarged?' enlarged':'')} onPointerDown={e=>{if(enlarged&&scale>1)e.currentTarget.setPointerCapture(e.pointerId)}} onPointerMove={e=>{
   if(!e.currentTarget.hasPointerCapture(e.pointerId))return
   const dx=e.movementX,dy=e.movementY
   const limit=[e.currentTarget.clientWidth,e.currentTarget.clientHeight].map(n=>n*(scale-1)/2)
   move(old=>[dx,dy].map((v,i)=>Math.min(limit[i],Math.max(-limit[i],old[i]+v))))
 }}>
   <img draggable={false} ref={ref} alt={names[side]} style={{visibility:ok?'visible':'hidden',transform:'translate('+(scale===1?0:offset[0])+'px,'+(scale===1?0:offset[1])+'px) scale('+scale+')'}}/>
   {!ok&&<div className="blank"><span><CameraOff size={24}/></span>{live?'正在接收画面':'等待相机信号'}</div>}
   {ok&&enlarged&&<div className="zoom row"><button aria-label="缩小" onClick={()=>zoom(-.25)}><Minus/></button>{Math.round(scale*100)}%<button aria-label="放大" onClick={()=>zoom(.25)}><Plus/></button><button aria-label="重置缩放" onClick={()=>{move([0,0]);set(1)}}><RotateCcw/></button></div>}
 </div>
}
function Metrics({cam}:{cam?:Camera}){
 const board=cam?.board
 return <><div className="metrics">
  <div>角点 <strong>{board?.corners??'—'}</strong><small> /104</small></div>
  <div>RMS <strong>{fmt(board?.rms_px,2)}</strong><small> px</small></div>
  <div>距离 <strong>{board?.distance_m?fmt(board.distance_m*1000,0):'—'}</strong><small> mm</small></div>
 </div>
 {cam?.pairMs!=null&&<small style={{display:'block',padding:'0 12px 8px'}} title="曝光前后关节时间点间隔，非硬件同步误差">配对间隔 {fmt(cam.pairMs,1)} ms · 反馈 {fmt(cam.jointHz??undefined,0)} Hz</small>}
 </>
}
export function Cameras({s,act,locked,linked}:{s:State,act:Action,locked:boolean,linked:boolean}){
 const [mode,change]=useState<Mode>('rgb'), [overlay,toggle]=useState(true), [zoom,expand]=useState<Side|null>(null)
 const active=s.camera==='running'
 const controls=<><Tabs<Mode> options={modes} value={mode} set={change}/><Switch label="标定叠加" checked={overlay} toggle={()=>toggle(!overlay)}/></>
 const cam=zoom&&linked&&active&&online(s.cameras[zoom])?s.cameras[zoom]:undefined
 return <>
  <header className="toolbar row between"><h2><Scan/>实时视野</h2><div className="row wrap">{controls}{s.camera==='error'&&<button disabled={locked||s.data.auto} onClick={()=>act('camera',{enabled:false})}>关闭异常预览</button>}<button className="outline" disabled={locked||(!active&&!s.connected)||s.camera==='starting'||s.data.auto} onClick={()=>act('camera',{enabled:!active})}><Video/>{active?'停止预览':s.camera==='starting'?'正在启动':'启动预览'}</button></div></header>
  <div className="three">{views.map((side,i)=>{
    const c=s.cameras[side],ok=linked&&active&&online(c)
    return <article className="camera" key={side}>
      <header className="row between"><div className="row"><span className="channel">{['L','T','R'][i]}</span><h3 title={c?.serial||devices[side]}>{names[side]}</h3><small>{side==='top'?'D435':'D405'}</small></div><div className="row tight"><Badge tone={ok?'green':'muted'}>{ok?fmt(c?.fps,1)+' FPS':'离线'}</Badge><button className="icon" title={'放大'+names[side]} onClick={()=>expand(side)}><Maximize2/></button></div></header>
      <div className="feed" onDoubleClick={()=>expand(side)}>
       <Frame side={side} mode={mode} overlay={overlay} live={ok}/>
       {ok&&<div className={'quality '+(c?.issue?'amber':'')} title={c?.issue}><Focus/>{c?.issue||(!c?.board?.corners?'未识别标定板':'已识别')}</div>}
      </div><Metrics cam={ok?c:undefined}/>
    </article>
  })}</div>
  {zoom&&<Modal title={names[zoom]+' · '+devices[zoom]} wide close={()=>expand(null)}>
   <div className="row between wrap">{controls}<small>滚轮缩放 · 拖动平移 · Esc 返回</small></div>
   <Frame key={zoom} mode={mode} side={zoom} overlay={overlay} live={linked&&active&&online(cam)} enlarged/>
   <div className="row between wrap"><Metrics cam={cam}/><small>画面年龄 {fmt(cam?.age,2)} s　缺帧 {cam?.gaps?.join(' / ')||'—'}　有效深度 {fmt(cam?.valid)}%</small></div>
  </Modal>}
 </>
}

