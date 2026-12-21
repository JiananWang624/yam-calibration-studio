import {createRoot} from 'react-dom/client'
import {useState,useEffect,Suspense,lazy} from 'react'
import {Activity,AlertTriangle,Bot,Camera,Check,ChevronDown,ChevronUp,ChevronsUpDown,CircleHelp,Database,Focus,Gamepad2,LayoutDashboard,Plus,Radio,Settings2,Terminal,Unplug,Wifi} from 'lucide-react'
import {JointTargets} from './JointTargets'
import {Cameras} from './Cameras'
import {CameraSync} from './CameraSync'
import {ArmControls,Capture,Joints,teaching} from './Controls'
import {canStopDuringWork,movingArm,devices,names,num,online,useStudio,views,type State,type Action} from './model'
import {useLang,setLanguage,t} from './i18n'
import {AutoCalibration} from './AutoCalibration'
import {Teleop,type TeleopDataset} from './Teleop'
import {Badge,Modal,Tabs} from './ui'
import './style.css'
import './i18n/layout.css'
const Results=lazy(()=>import('./Library').then(m=>({default:m.Results})))
const Library=lazy(()=>import('./Library').then(m=>({default:m.Library})))
const nav=[['工作台','实时工作台',LayoutDashboard],['标定','手眼标定',Focus],['机械臂','机械臂状态',Bot],['数据','数据管理',Database],['遥操作','遥操作',Gamepad2],['设置','设备与诊断',Settings2]] as const

function Settings({s,act,locked,linked}:{s:State,act:Action,locked:boolean,linked:boolean}){
 return <div className="stack"><div className="two">
 <article className="panel"><header className="row between"><h2><Wifi/>机器人连接</h2><Badge tone={linked&&s.connected?'green':'muted'}>{!linked?'状态未知':s.connected?(s.network==='本机已连接'?'本机已连接':'SSH 在线'):'等待连接'}</Badge></header>
 <div className="spec"><span>主机</span><code>{s.host||'—'}</code><span>网络</span><code>{!linked?'状态未知':s.network||'—'}</code><span>左臂</span><code>can0 · YAM-26070294</code><span>右臂</span><code>can1 · YAM-26070293</code></div>
 <div className="row wrap"><button disabled={locked||teaching(s)} onClick={()=>act('connect')}>连接检查</button><button disabled={locked||!s.connected||teaching(s)} onClick={()=>act('check')}>示教预检</button><button disabled={locked||teaching(s)||s.teach==='fault'||s.camera!=='off'} onClick={()=>act('disconnect')}><Unplug/>断开并恢复网络</button></div></article>
 <article className="panel"><header><h2><Camera/>相机与标定板</h2></header><div className="spec">{views.map(k=><div className="contents" key={k}><span>{names[k]}</span><code>{s.cameras[k]?.serial||devices[k]}</code></div>)}<span>采集规格</span><code>848 × 480 · 15 FPS</code><span>ChArUco</span><code>14 × 9 · 20 / 16 mm</code><span>标记字典</span><code>DICT_5X5_100</code></div></article>
 </div><CameraSync s={s} act={act} locked={locked} linked={linked}/>
 <article className="panel"><h2><Terminal/>后台日志</h2><pre>{s.logs.slice(-60).join('\n')||'暂无日志'}</pre></article></div>
}
function App(){
 const {state:s,linked,locked,act,claim,toast,pending,endPending}=useStudio()
 const [page,go]=useState(location.hash==='#teleop'?4:location.hash==='#data'?3:0),[logs,expand]=useState(false),[adding,create]=useState(false),[name,edit]=useState('')
 const lang=useLang()
 const [tab,display]=useState<'auto'|'manual'|'results'>('auto')
 const [help,tips]=useState(false)
 const [quit,setQuit]=useState(false)
 const [sharedVideo,setSharedVideo]=useState(false)
 const [teleopDataset,rememberTeleopDataset]=useState<TeleopDataset|null>(null)
 useEffect(()=>{
   function key(e:KeyboardEvent){
     if(e.code!=='KeyQ'||e.repeat||e.ctrlKey||e.metaKey||e.altKey||endPending||!s||(locked&&!canStopDuringWork(s,linked))||!teaching(s)||s.teach==='stopping')return
     if(document.querySelector('[role=dialog]:not(.wide)')||(e.target instanceof HTMLElement&&e.target.matches('input,textarea,[contenteditable]')))return
     e.preventDefault()
     if(s.sequence?.active||movingArm(s))void act('halt')
     go(2);setQuit(true)
   }
   window.addEventListener('keydown',key)
   return()=>window.removeEventListener('keydown',key)
 },[locked,s?.teach,s?.armActive,s?.busy,s?.control,s?.arms,s?.sequence?.active,linked,endPending,act])
 useEffect(()=>{create(false);setQuit(false)},[linked,s?.token])
 if(!s)return <div className="loader"><Radio size={36}/>正在连接 YAM Studio 后台…</div>
 const motion=movingArm(s), sequencing=!!s.sequence?.active, paused=s.sequence?.phase==='paused'
 const live=teaching(s),d=s.data,props={s,act,locked:locked||!!motion||sequencing,linked,endPending}
 const count=s.camera!=='running'?0:views.filter(k=>online(s.cameras[k])).length
 const active=d.datasets.find(ds=>ds.id===d.active)
 const openNew=()=>{edit(t('双臂标定')+' '+new Date().toLocaleString('sv-SE').replaceAll(':','-'));create(true)}
 const openResult=()=>{go(1);display('results')}
 const step=!s.connected?0:!views.every(k=>(s.cameras[k]?.board?.corners??0)>=6)?1:!views.every(k=>num(d.counts,k,'train')>=(k==='top'?3:15)&&num(d.counts,k,'holdout')>=3)?2:!d.result||d.result.stale?3:4
 const alert=!linked?'后台连接中断，状态未知。请现场核对双臂，正在重连。':s.teach==='fault'?(live?'驱动异常，另一臂可能仍在运行。请现场核实两臂状态。':'示教进程已退出，卸力未确认。核实两臂和网络后重新预检。'):!s.control?'另一个窗口正在控制设备。':''
 return <>
 <header className="topbar"><div className="brand"><svg viewBox="0 0 36 36" role="img" aria-label="YAM"><path fill="#4be6c4" d="M1 4h9l8 12-5 7zM26 4h9L16 33H7z"/></svg>YAM <em>Studio</em></div>
 {((page!==4&&!sharedVideo)||live)&&<div className="row topstate"><Badge tone={linked&&s.connected?'green':'muted'}>{linked&&s.connected?(s.network==='本机已连接'?'本机已连接':'SSH 在线'):'未连接'}</Badge><Badge tone={linked&&count===3?'green':'muted'}>相机 {linked?count:0}/3</Badge><Badge tone={linked&&live?'amber':'muted'}>{!linked?'状态未知':s.teach==='fault'?'示教异常':live?'补偿会话开启':'示教未启动'}</Badge></div>}
 <div className="row push">{motion||sequencing?<button className="danger" disabled={!linked||!s.control} onClick={()=>act('halt')}>{sequencing?'暂停自动标定':motion==='left'?'暂停左臂运动':'暂停右臂运动'}</button>:null}{s.demo&&<b className="demo">模拟设备</b>}<span className="access">{s.control&&linked?'控制端':'只读端'}</span><label className="language" translate="no">
 <span>{lang==='en'?'Language':'语言'} ▾</span>
 <select aria-label={lang==='en'?'Language':'语言'} value={lang} onChange={e=>setLanguage(e.target.value==='zh'?'zh':'en')}>
  <option value="en" translate="no" lang="en">English</option>
  <option value="zh" translate="no" lang="zh-CN">简体中文</option>
 </select>
 </label><button disabled={!!motion||sequencing} className="icon" title="操作指南" onClick={()=>tips(true)}><CircleHelp/></button></div>
 </header>
 <aside>{nav.map(([label,,Icon],i)=><button key={i} aria-current={page===i?'page':undefined} onClick={()=>{go(i);display('auto')}}><Icon/>{label}</button>)}</aside>
 <main>
 {alert&&<div className="warning"><AlertTriangle/>{alert}</div>}
 {page!==4&&linked&&!s.control&&s.canClaim&&<div className="row wrap"><button className="primary" disabled={!!motion||!!s.busy||['starting','stopping'].includes(s.teach)} onClick={claim}>在此窗口接管</button><small>{s.claimNotice||'原窗口转为只读，自动采集暂停，补偿状态不变。'}</small></div>}
 {linked&&(!s.bundle||s.staleBackend||!import.meta.url.endsWith('/'+s.bundle))&&<div className="warning" role="alert">
 {lang==='en'?'Studio version mismatch. End teaching, exit Studio from the system tray, reopen it and use the new tab.':'页面与后台版本不一致。请结束示教，从系统托盘退出 Studio，再重新打开并使用新页面。'}
 {s.jointLimits&&<strong>J2 ≥ {s.jointLimits[1][0]}° · {s.speedLimit}°/s</strong>}</div>}
 {(sequencing||paused)&&!(page===1&&tab==='auto')&&<button className="running" onClick={()=>{go(1);display('auto')}}>
   <Activity/>{paused?'自动标定已暂停':'自动标定中'} · {s.sequence?.index}/{s.sequence?.total} · 查看序列
 </button>}
 {live&&!sequencing&&!paused&&page!==0&&page!==2&&<button className="running" onClick={()=>go(2)}><Activity/>示教会话 · 查看双臂控制</button>}
 <div className="row between pagehead wrap"><h1>{nav[page][1]}</h1>
 {page!==4&&<div className="row wrap">{!s.connected&&<button className="primary" disabled={locked||live} onClick={()=>act('connect')}><Wifi/>连接机器人</button>}
 <button className="dataset" onClick={()=>go(3)}><Database/><span translate="no">{active?.name||d.active||t('尚未选择任务')}</span><ChevronsUpDown/></button>
 {!(page===1&&tab==='auto')&&<button disabled={props.locked||d.auto||paused} onClick={openNew}><Plus/>新建任务</button>}</div>}</div>
 {page===1&&<div className="row wrap calibration-tabs">
 <Tabs<'auto'|'manual'|'results'> value={tab} set={display} options={[['auto','自动标定'],['manual','手动标定'],['results','标定结果']]}/>
 </div>}
 {page===1&&tab==='manual'&&<><div className="steps">{['设备检查','标定板检查','姿态采集','求解外参','精度验证'].map((t,i)=><div key={i} className={step>=i?'done':''}><span>{i<step?<Check/>:i+1}</span>{t}</div>)}</div>
 <div className="row between wrap guide"><p>{['先连接机器人，检查相机与关节反馈。','固定同一块标定板，避开遮挡和反光。','改变观察距离和倾斜方向，每腕推荐 20 个训练姿态、5 个全新验证姿态。','满足最少数量，可继续增加姿态或求解候选外参。','查看留出误差并完成独立深度核验。'][step]}</p></div></>}
 {(page===0||page===4)&&<Teleop workspace={page===0} openTeleop={()=>go(4)} claim={claim} onShared={setSharedVideo} s={s} act={act} locked={props.locked} linked={linked} openSettings={()=>go(5)} lastDataset={teleopDataset} rememberDataset={rememberTeleopDataset}/>}
 <Suspense key={s.token} fallback={<p>正在载入…</p>}>
 {(page===0||(page===1&&tab==='manual'))&&<>
 {page!==0&&<Cameras {...props}/>}
 <div className="two work"><ArmControls {...props} details={()=>go(2)}/><Capture key={d.active} {...props} openNew={openNew} openResult={openResult}/></div>
 </>}
 {page===1&&tab==='auto'&&<div className="stack"><AutoCalibration s={s} act={act} locked={locked} linked={linked}/><Cameras {...props}/></div>}
 {page===1&&tab==='results'&&<Results s={s}/>}
 {page===2&&<div className="stack"><JointTargets {...props}/><ArmControls {...props} quit={quit} resetQuit={()=>setQuit(false)}/><Joints s={s} linked={linked}/></div>}
 {page===3&&<Library key={d.active} s={s} act={act} locked={props.locked} openNew={openNew}/>}

 {page===5&&<Settings linked={linked} s={s} act={act} locked={props.locked}/>}
 </Suspense>
 </main>
 <footer>{logs&&<pre>{s.logs.slice(-30).join('\n')||'暂无日志'}</pre>}<button onClick={()=>expand(!logs)}><Terminal/>运行日志{logs?<ChevronDown/>:<ChevronUp/>}<span>{!linked?'连接中断':s.busy||pending?'正在提交请求…':s.logs.at(-1)||'等待操作'}</span><code>{s.host}</code></button></footer>
 {toast&&<div className={'toast '+(toast.error?'bad':'')} role="status">{toast.text}</div>}
 {adding&&<Modal title="新建手眼标定任务" close={()=>create(false)}>
 <label className="field">任务名称<input value={name} maxLength={64} onChange={e=>edit(e.target.value)}/></label>
 <p>采样会保存现场 RGB-D、关节和时间数据。任务期间请固定标定板、相机支架和机械臂基座。</p>
 <div className="row end"><button onClick={()=>create(false)}>取消</button><button className="primary" disabled={!name.trim()||locked||d.auto} onClick={async()=>{if(await act('new',{name:name.trim()})){create(false);go(1);display('manual')}}}>创建任务</button></div></Modal>}
 {help&&<Modal title="操作指南" close={()=>tips(false)}>
 <details open={page!==4&&page!==3}><summary>1. 标定</summary><div className="stack">
 <p>1. 固定标定板 → 连接机器人 → 启动预览。</p>
 <p>2. 双臂分别具备防坠和独立承托后，启动重力补偿。无自动避碰。整臂保持作用于 J1–J6，不控制夹爪开合。保持和恢复拖动时均需托稳。</p>
 <p>3. 自动标定：双臂保持后预演轨迹，核对板位与路径，确认后自动新建任务。暂停只停止续发指令，不卸力。</p>
 <p>手动标定：新建任务，换姿态后静止约一秒。点击采样或在空白处按空格。训练与验证使用不同姿态。</p>
 <p>4. 先终止标定或停止采集，将两臂在补偿中放稳，托架承重后按 Q 打开结束确认，再停止相机。</p>
 <p>在标定结果中检查留出误差，导出 JSON 或 YAML。</p>
 </div></details>
 <details open={page===4||page===3}><summary>2. VR 遥操作与录制</summary><div className="stack">
 <p>1. 结束标定示教。将 Quest 接到运行 Studio 的电脑，按遥操作页清单检查连接。</p>
 <p>2. 确认工作区安全后启动会话，打开头显页面并点击 Start Teleop。启动会话不会自动录制。</p>
 <p>3. 填写任务，点击开始录制。每条示范结束后点击保存本条。暂停不会停止录制。</p>
 <p>4. 停放并断电会丢弃未保存的示范。会话结束后，在笔记本拉回数据集，或在机器人电脑直接查看。</p>
 <p>5. 在数据管理 → 遥操作录制刷新列表，回放视频或下载关节 CSV。</p>
 </div></details>
 <p className="warning">刷新或关闭网页不会结束示教。失联或驱动异常可能导致卸力。网页不具备硬件急停功能。</p>
 </Modal>}
 </>
}
createRoot(document.getElementById('root')!).render(<App/>)

