import {Recordings} from './Recordings'
import {useLang,t} from './i18n'
import {lazy,Suspense,useEffect,useRef,useState} from 'react'
import {ClipboardCopy,Download,FolderOpen,Plus} from 'lucide-react'
import * as chart from 'echarts/core'
import {BarChart} from 'echarts/charts'
import {TooltipComponent,GridComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {views,names,devices,num,fmt,deg,type Action,type Dataset,type State,type Sample} from './model'
import {readIntrinsics} from './CameraSync'
import {Badge,Modal,Tabs} from './ui'
chart.use([BarChart,GridComponent,TooltipComponent,CanvasRenderer])
function ErrorPlot({samples}:{samples:Sample[]}){
 const ref=useRef<HTMLDivElement>(null)
 const data=JSON.stringify(samples.filter(v=>!v.excluded&&Number.isFinite(v.error)).map(v=>[t(names[v.side]),v.error]))
 useEffect(()=>{
   if(!ref.current)return
   const c=chart.init(ref.current)
   const rows=JSON.parse(data)
   c.setOption({grid:{left:44,right:20,bottom:32,top:16},tooltip:{trigger:'axis'},xAxis:{type:'category',data:rows.map((r:string[],i:number)=>r[0]+' #'+(i+1)),axisLabel:{color:'#96a4b5'}},yAxis:{type:'value',splitLine:{lineStyle:{color:'#263444'}},axisLabel:{color:'#96a4b5'}},series:[{type:'bar',name:t('误差 px'),barMaxWidth:35,data:rows.map((r:number[])=>({value:r[1],itemStyle:{color:r[1]>5?'#ffb865':'#3bcdc4',borderRadius:[4,4,0,0]}}))}]})
   const ob=new ResizeObserver(()=>c.resize());ob.observe(ref.current)
   return()=>{ob.disconnect();c.dispose()}
 },[data])
 return data==='[]'?null:<article className="panel"><h2>样本误差 · px</h2><div ref={ref} style={{height:176}}/></article>
}
const Axes=lazy(()=>import('./Axes'))
function downloadJson(filename:string,data:unknown){
 const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)+'\n'],{type:'application/json'}))
 const link=document.createElement('a')
 link.href=url
 link.download=filename
 link.click()
 window.setTimeout(()=>URL.revokeObjectURL(url),30000)
}
function Intrinsics({result}:{result?:State['data']['result']}){
 const en=useLang()==='en'
 const [local,setLocal]=useState<NonNullable<State['data']['result']>['intrinsics']>()
 const [failed,fail]=useState(false)
 useEffect(()=>{
   if(result)return
   const controller=new AbortController()
   readIntrinsics(controller.signal).then(data=>setLocal(data.local)).catch(()=>{if(!controller.signal.aborted)fail(true)})
   return()=>controller.abort()
 },[!!result])
 // Never present today's device parameters as a historical calibration snapshot.
 const intrinsics=result?result.intrinsics:local
 const [stream,setStream]=useState<'color'|'depth'>('color')
 const [copied,setCopied]=useState('')
 const [manual,setManual]=useState('')
 async function copy(key:string,data:unknown){
   const text=JSON.stringify(data,null,2)
   setManual('');setCopied('')
   try{await navigator.clipboard.writeText(text);setCopied(key)}
   catch{setManual(text)}
 }
 if(!intrinsics)return <article className="panel">{result||failed?(en?'Intrinsics unavailable. Check the configuration in Settings.':'内参不可用，请在设置中检查配置。'):(en?'Loading intrinsics…':'正在读取内参…')}</article>
 return <article className="panel">
  <header className="row between wrap"><h2>{result?(en?'Camera intrinsics & extrinsics':'相机内参与外参'):'相机内参'}</h2>
   <Tabs options={[['color','RGB 彩色'],['depth','深度']]} value={stream}
    set={v=>{setStream(v);setCopied('');setManual('')}}/>
   {!result&&<button onClick={()=>downloadJson('camera_intrinsics.json',intrinsics)}><Download/>下载三机全部内参 JSON</button>}
  </header>
  <p><small>{en?'RealSense SDK · configuration snapshot · focal length & principal point in px · full precision on copy':'RealSense SDK · 配置快照 · 焦距与主点单位 px · 复制保留完整精度'}</small></p>
  <div className="three">{views.map(side=>{
   const serial=devices[side], camera=intrinsics.cameras[serial], p=camera[stream]
   const K=[[p.fx,0,p.ppx],[0,p.fy,p.ppy],[0,0,1]]
   const key=side==='top'?'left_base_T_top_color':side+'_gripper_T_color'
   const T=result?.transforms_m[key]
   const data={extrinsics:T?{frame:key,matrix_m:T,optical:'color',depth_to_color:camera.depth_to_color,version:result?.version,stale:result?.stale,simulation:result?.simulation,status:'candidate'}:undefined,serial,camera:camera.model,stream,...p,K,source:intrinsics.source,
     depth_scale_m:stream==='depth'?camera.depth_scale_m:undefined}
   return <section key={side} style={{minWidth:0,overflowWrap:'anywhere'}}>
    <h3>{names[side]} · {camera.model}</h3>
    {result&&<p><strong className={result.holdout[side].median_le_5?'green':'amber'}>{fmt(result.holdout[side].median_px,2)} px</strong>　P95 {fmt(result.holdout[side].p95_px,2)} px<br/><small>{result.holdout[side].points} {en?'holdout corners · median ≤ 5 px':'个留出角点 · 中位数 ≤ 5 px'}</small></p>}
    <small>{serial} · {p.width} × {p.height} · {p.fps} FPS</small>
    <p>fx {fmt(p.fx,3)}　fy {fmt(p.fy,3)}<br/>cx {fmt(p.ppx,3)}　cy {fmt(p.ppy,3)}</p>
    <pre>{K.map(row=>row.map(v=>v===0||v===1?String(v):fmt(v,3)).map(v=>v.padStart(8)).join(' ')).join('\n')}</pre>
    <small>畸变 · {p.model.replace('distortion.','')}<br/>{p.coeffs.map(v=>Number(v.toPrecision(6))).join(' · ')}</small>
    {T&&<details open><summary>{en?'Color extrinsics · m':'彩色外参 · m'}</summary><small>{key}</small>
    <pre style={{overflowX:'auto'}}>{T.map(row=>row.map(v=>fmt(v,5).padStart(9)).join(' ')).join('\n')}</pre></details>}
    {stream==='depth'&&<p>深度尺度 {fmt(camera.depth_scale_m*1000,4)} mm / 单位</p>}
    <div className="row wrap" style={{marginTop:12}}>
     <button onClick={()=>copy(side+'K',K)}><ClipboardCopy/>{copied===side+'K'?'已复制 K':'复制 K'}</button>
     <button disabled={result?.stale} onClick={()=>copy(side,data)}>{copied===side?'已复制 JSON':'复制参数 JSON'}</button>
     <button disabled={result?.stale} onClick={()=>downloadJson(side+'_'+serial+'_'+stream+'.json',data)}><Download/>下载{stream==='color'?' RGB':'深度'} JSON</button>
    </div>
   </section>
  })}</div>
  {manual&&<label>剪贴板不可用，请选中后手动复制<textarea readOnly style={{width:'100%'}} rows={5} value={manual} onFocus={e=>e.target.select()}/></label>}
 </article>
}
export function Results({s}:{s:State}){
 const r=s.data.result
 const en=useLang()==='en'
 if(!r)return <div className="stack"><Intrinsics/><article className="panel"><h2>尚无求解结果</h2><p>每腕至少采集 15 个训练姿态、3 个验证姿态，顶部每组 3 帧。完成后在采集面板点击求解。</p></article></div>
 return <div className="stack">
 <article className="panel"><header className="row between wrap"><h2>{s.demo?"模拟候选外参":"候选外参"} <small>版本 {r.version||1}</small></h2><div className="row"><Badge tone="amber">{r.stale?'数据已更改，请重新求解':'仅供验证 · 尚未部署'}</Badge>{!r.stale&&['json','yaml'].map(k=><a className="button" href={'/export/'+k} key={k} download><Download/>{s.demo?"模拟 · ":""}{en?"Full ":"完整 "}{k.toUpperCase()}</a>)}</div></header>
 </article>
 <Intrinsics result={r}/>
 <ErrorPlot samples={s.data.samples}/>
 <Suspense fallback={<p>正在载入坐标系…</p>}><Axes key={r.version} samples={s.data.samples} frames={r.transforms_m} arms={s.arms} board={r.board_world} intrinsics={r.intrinsics}/></Suspense>
 <details className="panel"><summary>{en?'Right base → left base':'右基座 → 左基座'} · m</summary><pre>{r.transforms_m.left_base_T_right_base.map(row=>row.map(v=>fmt(v,6).padStart(10)).join(' ')).join('\n')}</pre></details>
 </div>
}

export function Library({s,act,locked,openNew}:{s:State,act:Action,locked:boolean,openNew:()=>void}){
 const [resume,set]=useState<Dataset|null>(null),[shot,show]=useState<Sample|null>(null)
 const [filter,change]=useState<string>('all')
 const en=useLang()==='en'
 const [trash,toggle]=useState(false)
 const [target,select]=useState<Dataset|null>(null)
 const [typed,type]=useState('')
 const [usage,size]=useState<number|null>(null)
 useEffect(()=>{
   size(null)
   if(!target)return
   const ctl=new AbortController()
   fetch('/usage/'+encodeURIComponent(target.id),{signal:ctl.signal}).then(r=>r.ok?r.json():null)
     .then(v=>{if(!ctl.signal.aborted)size(v?.bytes??null)}).catch(()=>{})
   return()=>ctl.abort()
 },[target])
 const d=s.data,off=locked||d.auto||!!s.sequence?.active
 const tasks=d.datasets.filter(x=>!!x.trashed===trash)
 return <div className="stack">
 {!s.demo&&<Recordings/>}
 <article className="panel"><header className="row between"><h2><FolderOpen/>标定任务</h2><button onClick={()=>toggle(!trash)}>{trash?(en?'All tasks':'全部任务'):(en?'Trash':'回收站')}</button><button disabled={off} onClick={openNew}><Plus/>新建任务</button></header>
 <div className="scroll"><table><thead><tr><th>任务 / 时间</th><th>左腕</th><th>顶部</th><th>右腕</th><th>状态</th><th>操作</th></tr></thead>
 <tbody>{tasks.map(ds=><tr key={ds.id}><td><b translate="no">{ds.name}</b><br/><small>{ds.created}</small></td>{views.map(k=><td key={k}>{num(ds.counts,k,'train')} 训练 · {num(ds.counts,k,'holdout')} 验证</td>)}<td>{ds.solved?'已求解':'采集中'}</td><td>{trash?<button disabled={off} onClick={()=>act('restore',{id:ds.id,confirmed:true})}>{en?'Restore':'恢复'}</button>:ds.id===d.active?<Badge tone="green">当前任务</Badge>:<button disabled={off} onClick={()=>set(ds)}>打开任务</button>} <button className="danger" disabled={off} onClick={()=>{type('');select(ds)}}>{trash?(en?'Delete forever':'永久删除'):(en?'Delete':'删除')}</button></td></tr>)}</tbody></table></div>
 {target&&<Modal title={target.trashed?(en?'Delete permanently':'永久删除'):(en?'Move to trash':'移至回收站')} close={()=>select(null)}>
 <p translate="no">{target.name} · {usage===null?"…":(usage/1048576).toFixed(1)+" MiB"}</p>
 <p>{views.reduce((n,k)=>n+num(target.counts,k,'train')+num(target.counts,k,'holdout'),0)} {en?'active samples':'个有效样本'} · {target.solved?'已求解':'采集中'}</p>
 {target.trashed&&<label>{en?'All files will be lost. Type the task name to confirm.':'将永久清除全部文件。输入任务名确认。'}<input value={typed} onChange={e=>type(e.target.value)}/></label>}
 <button className="danger" disabled={off||!!target.trashed&&typed!==target.name} onClick={()=>{act(target.trashed?'purge':'trash',{id:target.id,name:typed,confirmed:true});select(null)}}>{en?'Confirm':'确认'}</button></Modal>}
 {!tasks.length&&<p>{trash?(en?'Trash is empty':'回收站为空'):'暂无任务，新建后即可开始采集。'}</p>}</article>
 <article className="panel"><header className="row between wrap"><h2>当前任务样本 · {d.samples.length}</h2><Tabs value={filter} set={change} options={[['all','全部'],['left','左腕'],['top','顶部'],['right','右腕'],['excluded','已排除']]}/></header>
 <div className="samples">{d.samples.filter(v=>filter==='all'||filter===v.side||(filter==='excluded'&&v.excluded)).map((v,i)=><button key={v.id} className={'shot '+(v.excluded?'excluded':'')} onClick={()=>show(v)}>
 <img loading="lazy" alt={names[v.side]} src={'/thumb/'+encodeURIComponent(v.id)}/><b>#{i+1}　{names[v.side]} · {v.excluded?'已排除':v.split==='train'?'训练':'验证'}</b><small>RMS {fmt(v.rms,2)} px</small></button>)}</div>
 {!d.samples.length&&<p>当前任务没有样本。</p>}
 </article>
 {d.result&&<Results s={s}/>}
 {resume&&<Modal title="打开历史任务" close={()=>set(null)}><p translate="no">{resume.name}</p><p className="warning">续采前请核实标定板、相机支架和基座均未移动，设备与配置一致。有变化请新建任务。</p><button disabled={off} onClick={()=>{set(null);act('resume',{id:resume.id,confirmed:true})}}>确认打开</button></Modal>}
 {shot&&<Modal title={names[shot.side]+' · '+(shot.split==='train'?'训练样本':'验证样本')} close={()=>show(null)}>
 <img className="full" alt="样本预览" src={'/thumb/'+encodeURIComponent(shot.id)}/>
 <small>时间戳 ns　{shot.stamp}</small><p>RMS {fmt(shot.rms,2)} px　重投影误差 {fmt(shot.error,2)} px</p>
 {!!shot.q?.length&&<p>J1–J6 °　{shot.q.map(v=>fmt(deg(v),2)).join('　')}</p>}
 <button disabled={off} onClick={()=>{show(null);act('exclude',{id:shot.id,excluded:!shot.excluded})}}>{shot.excluded?'恢复样本':'从求解中排除'}</button></Modal>}
 </div>
}

