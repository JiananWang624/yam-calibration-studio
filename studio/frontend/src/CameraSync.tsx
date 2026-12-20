import {useEffect,useState} from 'react'
import {RefreshCw,Save} from 'lucide-react'
import {useLang} from './i18n'
import {devices,names,views,type Action,type Result,type State} from './model'
import {Badge,Modal,Tabs} from './ui'

type Intrinsics=NonNullable<Result['intrinsics']>
type Snapshot={local:Intrinsics,live:Intrinsics|null,hash:string,changed:boolean,reason:string}

export async function readIntrinsics(signal:AbortSignal):Promise<Snapshot>{
 const response=await fetch('/intrinsics',{signal,cache:'no-store'})
 if(!response.ok)throw Error()
 return response.json()
}

function Comparison({local,live}:Snapshot){
 const en=useLang()==='en'
 const [stream,show]=useState<'color'|'depth'>('color')
 return <>
 <div className="row between wrap">
  <small>{en?'Local file vs. active stream · focal length and principal point in px':'本地文件与当前视频流对比 · 焦距和主点单位 px'}</small>
  <Tabs options={[['color','RGB 彩色'],['depth','深度']]} value={stream} set={show}/>
 </div>
 <div className="three">{views.map(side=>{
   const serial=devices[side],stored=local.cameras[serial],device=live?.cameras[serial]
   const a=stored[stream],b=device?.[stream]
   const changes=device?(['color','depth','depth_to_color'] as const).filter(k=>{
     const localValues=stored[k],liveValues=device[k]
     return Object.keys(localValues).some(field=>JSON.stringify(Reflect.get(localValues,field))!==JSON.stringify(Reflect.get(liveValues,field)))
   }).map(k=>({color:'RGB',depth:en?'Depth':'深度',depth_to_color:en?'Depth → RGB':'深度 → 彩色'})[k]):[]
   const rows=[
    [en?'Serial':'序列号',serial,device?serial:undefined],
    [en?'Camera':'相机',stored.model,device?.model],
    [en?'Firmware':'固件',stored.firmware,device?.firmware],
    [en?'Mode':'规格',a.width+'×'+a.height+' @ '+a.fps,b?b.width+'×'+b.height+' @ '+b.fps:undefined],
    ...(['fx','fy','ppx','ppy'] as const).map(k=>[k,a[k],b?.[k]]),
    [en?'Distortion':'畸变',a.model.replace('distortion.',''),b?.model.replace('distortion.','')],
    ...a.coeffs.map((v,i)=>['D['+i+']',v,b?.coeffs[i]]),
    ...(stream==='depth'?[[en?'m/unit':'米/单位',stored.depth_scale_m,device?.depth_scale_m]]:[])
   ]
   return <section className="sync-camera" key={side}>
    <h3>{names[side]}</h3>
    {changes.length>0&&<small className="amber">{en?'Changed: ':'有差异：'}{changes.join(' · ')}</small>}
    <table><thead><tr><th>{en?'Field':'参数'}</th><th>{en?'Local':'本地'}</th><th>{en?'Device':'设备'}</th></tr></thead>
    <tbody>{rows.map(([key,x,y])=><tr key={key}><th>{key}</th><td>{x}</td>
     <td className={y!==undefined&&x!==y?'amber':''}>{y??'—'}</td></tr>)}</tbody></table>
    <details><summary>{en?'All parameters · RGB + depth':'全部参数 · 彩色与深度'}</summary>
     <small>{en?'Local':'本地'}</small><pre>{JSON.stringify(stored,null,2)}</pre>
     {device&&<><small>{en?'Device':'设备'}</small><pre>{JSON.stringify(device,null,2)}</pre></>}
    </details>
   </section>
 })}</div>
 </>
}

export function CameraSync({s,act,locked,linked}:{s:State,act:Action,locked:boolean,linked:boolean}){
 const en=useLang()==='en'
 const [data,setData]=useState<Snapshot|null>(null),[revision,refresh]=useState(0)
 const [failed,fail]=useState(false),[confirm,ask]=useState<'closeTask'|'syncIntrinsics'|null>(null)
 const [restart,updated]=useState(false)
 useEffect(()=>{
   const controller=new AbortController()
   setData(null);fail(false);ask(null)
   if(linked)readIntrinsics(controller.signal).then(value=>{if(!controller.signal.aborted)setData(value)})
     .catch(()=>{if(!controller.signal.aborted)fail(true)})
   return()=>controller.abort()
 },[revision,s.camera,linked,s.staleBackend])
 const reasons:Record<string,string>={
  demo:en?'Demo uses local parameters only.':'演示模式仅使用本地参数。',
  preview:en?'Start the real camera preview on the dashboard, then read again.':'请在工作台启动实机预览，再读取内参。',
  stale:en?'Waiting for three fresh streams. Read again when all cameras are online.':'等待三路新画面，请在相机全部在线后重新读取。',
  invalid:en?'Unexpected device serial or stream parameters. Check the cameras.':'设备序列号或视频流参数不符，请检查相机。',
  restart:en?'Exit Studio from the tray and relaunch before calibration.':'请从托盘退出 Studio，重新启动后再标定。'
 }
 const reason=restart?'restart':data?.reason
 const busy=locked||s.demo||!linked||s.teach!=='off'||s.armActive||s.data.auto||s.sequence?.active||s.sequence?.phase==='paused'
 const blocked=busy||s.staleBackend||!!reason||!data?.live||!data.changed||!data.hash||s.camera!=='running'
 const active=s.data.active
 const close=confirm==='closeTask'
 async function submit(){
   ask(null)
   if(close)await act('closeTask',{confirmed:true})
   else if(data&&await act('syncIntrinsics',{hash:data.hash,confirmed:true})){
    updated(true);refresh(v=>v+1)
   }
 }
 return <article className="panel stack">
  <header className="row between wrap">
   <h2>{en?'Camera intrinsics':'相机内参'}</h2>
   <div className="row wrap">
    <button disabled={!linked||(!failed&&!data)} onClick={()=>refresh(v=>v+1)}><RefreshCw/>{en?'Read intrinsics':'读取内参'}</button>
    {active&&data?.live&&data.changed&&<button disabled={!!busy} onClick={()=>ask('closeTask')}>{en?'Close task':'关闭任务'}</button>}
    <button className="primary" disabled={!!blocked||!!active} onClick={()=>ask('syncIntrinsics')}><Save/>{en?'Update local file':'更新本地内参'}</button>
   </div>
  </header>
  {reason?<p className="amber">{reasons[reason]??reason}</p>:data?.live?<div className="row wrap">
   <Badge tone={data.changed?'amber':'green'}>{data.changed?(en?'Differences detected':'参数有差异'):(en?'Parameters match':'参数一致')}</Badge>
   <small>{en?'SDK snapshot at preview start. Restart preview to refresh the device profile.':'设备值来自启动预览时的 SDK 快照，重启预览可刷新设备参数。'}</small>
  </div>:<small>{!linked||failed?(en?'Read failed. Check the connection and retry.':'读取失败，请检查连接后重试。'):(en?'Reading…':'读取中…')}</small>}
  {!reason&&data?.changed&&(active||busy)&&<small className="amber">{en?'Before updating, end teaching and automatic capture, then close the task.':'更新前请结束示教与自动采集，并关闭当前任务。'}</small>}
  {data&&<Comparison {...data}/>}
  {confirm&&<Modal title={close?(en?'Close current task?':'关闭当前任务？'):(en?'Update all three cameras?':'更新三台相机内参？')} close={()=>ask(null)}>
   <p>{close?(en?'Samples and results stay on disk. No files will be deleted.':'采集样本与求解结果将保留在磁盘，不会删除。'):
    (en?'Studio will archive the previous file locally. Tasks bound to that file cannot resume with the new parameters. Exit Studio from the tray and restart before creating a new task.':'旧文件将在本地存档。绑定旧文件的任务无法在新参数下续采。请从托盘退出 Studio 并重启后再新建任务。')}</p>
   <button className="primary" disabled={close?!!busy||!active:!!blocked||!!active} onClick={submit}>{close?(en?'Close task':'关闭任务'):(en?'Confirm update':'确认更新')}</button>
  </Modal>}
 </article>
}
