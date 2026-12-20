import {Fragment, lazy, Suspense, useEffect, useRef, useState, type ReactNode} from 'react'
import {Activity, AlertTriangle, CameraOff, ChevronDown, ChevronUp, CircleStop, ClipboardCheck, Gamepad2, Scan, Video} from 'lucide-react'
import {t} from './i18n'
import {Cameras} from './Cameras'
import {deg, fmt, names, type Action, type State} from './model'
import {QuestDiagram} from './QuestDiagram'
import {Badge, Modal, Switch} from './ui'
import {
  cameraIds, connectRelay, createConfirmation, datasetName, defaultExpanded, hostStatusAge, linkLost, poll,
  previewActive, runtimeSetup, sendConfirmed, setupStepIds, teleopApi,
  type Arm, type ArmStatus, type CameraId, type Confirmation, type HomeArm, type RelayState,
  type SetupAction, type SetupStep, type StatusSample, type StopState, type TeleopStatus,
} from './teleop'

const Twin = lazy(() => import('./Twin').then(m => ({default: m.Twin})))
const arms = ['left', 'right'] as const
const armNames = {left: '左臂', right: '右臂', both: '双臂'}
const cameraOrder = ['left_wrist', 'top', 'right_wrist'] as const
const cameraNames = {left_wrist: names.left, top: names.top, right_wrist: names.right}
const cameraChannels = {left_wrist: 'L', top: 'T', right_wrist: 'R'}
const labels = {
  stop: '停放并断电',
  home: '回初始位（保持上电）',
  discard: '丢弃本条',
  'start-session': '启动会话',
}
const checks = {
  stop: '两臂会回停放位并断电。我已确认两臂不在中间立柱附近、没有交叉。',
  home: '两臂会缓慢回到初始位并保持上电。我已确认两臂不在中间立柱附近、没有交叉，操作员已松开两侧握键。',
  discard: '当前这条录制（{frames} 帧）会被删除，无法恢复。',
  'start-session': '两臂会上电并保持当前姿态。已有人守在急停旁。',
}
const homeNote = 'HOME 与 STOP 的目标姿态相同。HOME 保持上电，会话和录制继续。'
const stopNote = 'STOP 会断电并结束会话，未保存的录制会被丢弃。HOME 保持上电，会话和录制继续。'
const setupBadges = {
  ok: ['green', '就绪'],
  warn: ['amber', '请检查'],
  fail: ['red', '未就绪'],
  unknown: ['muted', '状态未知'],
}
const stopStates: Record<StopState, string> = {
  idle: '—',
  stopping: '正在停放并断电',
  stopped: '会话已结束',
  timeout: '仍未退出，请拍急停',
  refused: '停放请求被拒绝',
  not_running: '会话未运行',
}
const responseLabels: Record<string, string> = {
  accepted: '已入队，执行结果见状态。',
  started: '会话已启动',
  stopping: '正在停放并断电',
  not_running: '会话未运行',
  session_running: '请在会话结束后拉回数据集。',
  link_down: '控制链路中断',
  grips_held: '请松开两侧握键。',
  homing: '正在回初始位。',
  state_unavailable: '机械臂反馈不可用。',
  state_out_of_bounds: '机械臂反馈超出关节限位。',
  not_paused: '会话未暂停。',
  invalid_command: '命令参数无效。',
  unknown_command: '未知遥操作命令。',
  request_failed: '请求未完成，请检查遥操作状态。',
}
const stateLabel = (value?: boolean | null) => value == null ? '—' : value ? '已连接' : '未连接'
const yesNo = (value?: boolean) => value == null ? '—' : value ? '是' : '否'
const seconds = (value?: number | null) => value == null ? '—' : fmt(value, 2) + ' s'
const speed = (link?: TeleopStatus['link']) => link?.speed_mbps == null ? '—' : `${link.speed_mbps} Mb/s`
const slowLink = (link?: TeleopStatus['link']) =>
  !!link && (link.speed_warn || (link.speed_mbps != null && link.speed_mbps < 1000))
const angle = (value?: number) => typeof value === 'number' && Number.isFinite(value) ? fmt(deg(value)) + '°' : '—'
const noOp = () => {}

export type TeleopDataset = {path: string; runtime: TeleopStatus['runtime']; pgid: number | null}
type Props = {
  workspace: boolean
  claim: () => void
  openTeleop: () => void
  onShared: (active: boolean) => void
  s: State
  act: Action
  locked: boolean
  linked: boolean
  openSettings: () => void
  lastDataset: TeleopDataset | null
  rememberDataset: (dataset: TeleopDataset) => void
}

function Specs({rows}: {rows: [string, ReactNode][]}) {
  return <dl className="spec teleop-spec">{rows.map(([label, value]) =>
    <Fragment key={label}><dt>{label}</dt><dd>{value}</dd></Fragment>)}</dl>
}

function Foldout({title, icon, expanded, toggle, children}: {
  title: string; icon: ReactNode; expanded: boolean; toggle: () => void; children: ReactNode
}) {
  return <article className="panel teleop-foldout">
    <h2><button className="row between" aria-expanded={expanded} onClick={toggle}>
      <span className="row">{icon}{title}</span>{expanded ? <ChevronUp/> : <ChevronDown/>}
    </button></h2>
    {expanded && children}
  </article>
}

function SetupChecklist({status, steps, locked, startDisabled, startSession, openSettings, setup}: {
  status?: TeleopStatus; steps: SetupStep[]; locked: boolean; startDisabled: boolean
  startSession: () => void; openSettings: () => void; setup: (action: SetupAction) => void
}) {
  const runtime = runtimeSetup(status)
  const link = status?.link
  const quest = status?.quest
  const turn = status?.turn
  const reverseRows: [string, ReactNode][] = [
    ['adb reverse · 8443', stateLabel(quest?.reverse['8443'])],
    ['adb reverse · 3478', stateLabel(quest?.reverse['3478'])],
  ]
  if (runtime.forwarding === 'tunnels') reverseRows.push(
    ['控制隧道 · 18450', stateLabel(link?.control_tunnel)], ['中继隧道 · 8443', stateLabel(link?.relay_tunnel)],
  )
  const content: Record<typeof setupStepIds[number], {title: string; description: string; facts: ReactNode; action?: ReactNode}> = {
    quest_usb: {
      title: '连接 Meta Quest 2',
      description: '用 USB-C 线将 Quest 接到这台电脑。戴上头显，在 “Allow USB debugging” 提示中点允许。',
      facts: <Specs rows={[['ADB', <code translate="no">{[quest?.serial, quest?.adb_state].filter(Boolean).join(' · ') || '—'}</code>]]}/>,
    },
    host_link: runtime.link === 'can' ? {
      title: '检查 CAN 接口',
      description: '确认机器人电脑上的 can0 和 can1 都为 UP。接口由主机启动脚本拉起。',
      facts: <Specs rows={[['can0', link?.can?.can0 ?? '—'], ['can1', link?.can?.can1 ?? '—']]}/>,
    } : {
      title: '连接机器人电脑的网线',
      description: '用专用网线连接机器人电脑，检查 192.168.50.1 是否可达。',
      facts: <Specs rows={[
        ['192.168.50.1', stateLabel(link?.host_reachable)],
        ['网卡速率', <code className={slowLink(link) ? 'amber' : undefined} translate="no">
          {link?.iface ? link.iface + ' · ' : ''}{speed(link)}
        </code>],
      ]}/>,
      action: <button onClick={openSettings}>连接检查</button>,
    },
    port_forward: {
      title: runtime.forwarding === 'adb' ? 'ADB 端口转发' : '端口转发与 SSH 隧道',
      description: runtime.forwarding === 'adb'
        ? '为 Quest 转发 8443 和 3478，检查 adb reverse --list。'
        : '为 Quest 转发 8443 和 3478，检查 adb reverse --list 及控制和中继隧道。',
      facts: <Specs rows={reverseRows}/>,
      action: <button disabled={locked} onClick={() => setup('adb_reverse')}>设置 ADB 转发</button>,
    },
    turn: {
      title: 'TURN 中继',
      description: '打开 Quest 的 Wi-Fi，再检查用户态 coturn 与 127.0.0.1:3478 监听。',
      facts: <Specs rows={[
        ['进程运行', yesNo(turn?.running)], ['3478 监听', yesNo(turn?.listening)], ['找到 coturn 程序', yesNo(turn?.binary_found)],
      ]}/>,
      action: <>
        <button disabled={locked || !turn?.binary_found || turn.running} onClick={() => setup('turn_start')}>启动 coturn</button>
        <button disabled={locked || !turn?.running || !turn.owned} onClick={() => setup('turn_stop')}>停止 coturn</button>
      </>,
    },
    session: {
      title: labels['start-session'],
      description: '确认急停旁有人值守，再在机器人电脑上启动遥操作会话。',
      facts: <Specs rows={[['进程组', status?.session.alive
        ? <code translate="no">{status.session.pgid ?? '—'}</code>
        : status ? '会话未运行' : '—']]}/>,
      action: <button className="primary" disabled={startDisabled} onClick={startSession}>{labels['start-session']}</button>,
    },
    headset_page: {
      title: '在头显打开遥操作',
      description: '在 Quest 打开 http://localhost:8443/?xr=vr，然后在头显中点 Start Teleop。',
      facts: <Specs rows={[
        ['头显页面已打开', yesNo(quest?.page_open)], ['Quest 帧年龄', seconds(status?.host?.quest.xr_frame_age_s)],
      ]}/>,
      action: <button disabled={locked} onClick={() => setup('open_headset_page')}>打开头显页面</button>,
    },
  }

  return <ol className="teleop-checklist">{setupStepIds.map((id, index) => {
    const step = steps.find(step => step.id === id)
    const info = content[id]
    const [tone, label] = setupBadges[step?.state ?? 'unknown']
    const detail = runtime.link === 'can' && (id === 'host_link' || id === 'port_forward') ? null : step?.detail
    return <li key={id}>
      <div className="row between wrap"><h3 className="row tight"><span className="channel" aria-hidden="true">{index + 1}</span>{info.title}</h3><Badge tone={tone}>{label}</Badge></div>
      <p>{info.description}</p>
      {id === 'quest_usb' && quest?.adb_state === 'unauthorized' &&
        <p className="amber">ADB 未授权。请戴上头显并允许 USB 调试。</p>}
      {info.facts}
      {detail && <small className="teleop-detail">{detail}</small>}
      {info.action && <div className="row wrap">{info.action}</div>}
    </li>
  })}</ol>
}

function CameraTile({id, stream, advertised, enabled, disabled, toggle}: {
  id: CameraId; stream?: MediaStream; advertised: boolean | undefined
  enabled: boolean; disabled: boolean; toggle: () => void
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  useEffect(() => {
    const video = ref.current!
    setPlaying(false)
    video.srcObject = enabled ? stream ?? null : null
    if (!video.srcObject) return
    // A disconnected WebRTC track can leave the last image on screen indefinitely.
    let timeout: ReturnType<typeof setTimeout>
    let callback: number
    const frame = () => {
      setPlaying(true)
      clearTimeout(timeout)
      timeout = setTimeout(() => setPlaying(false), 3000)
      callback = video.requestVideoFrameCallback(frame)
    }
    callback = video.requestVideoFrameCallback(frame)
    return () => {
      clearTimeout(timeout)
      video.cancelVideoFrameCallback(callback)
      video.srcObject = null
    }
  }, [enabled, stream])
  const live = enabled && !!stream && playing
  const placeholder = !enabled ? '画面已关闭' : advertised === false ? '中继未提供该相机' : '等待相机信号'
  return <article className="camera">
    <header className="row between wrap">
      <div className="row"><span className="channel">{cameraChannels[id]}</span><h3>{cameraNames[id]}</h3></div>
      <Switch checked={enabled} disabled={disabled} toggle={toggle} label="画面" ariaLabel={cameraNames[id] + " · 显示画面"}/>
    </header>
    <div className="frame teleop-frame">
      <video ref={ref} muted autoPlay playsInline aria-label={cameraNames[id]} style={{visibility: live ? 'visible' : 'hidden'}}/>
      {!live && <div className="blank"><span><CameraOff size={24}/></span>{placeholder}</div>}
    </div>
  </article>
}

function JointReadings({arm, state}: {arm: Arm; state?: ArmStatus}) {
  return <article className="panel">
    <header className="row between"><h2>{armNames[arm]}</h2><small>{seconds(state?.state_age_s)}</small></header>
    <table className="teleop-joints">
      <thead><tr><th scope="col">关节</th><th scope="col">实测</th><th scope="col">下发目标</th></tr></thead>
      <tbody>{Array.from({length: 6}, (_, i) => <tr key={i}>
        <th scope="row">J{i + 1}</th><td>{angle(state?.measured_rad?.[i])}</td><td>{angle(state?.target_rad?.[i])}</td>
      </tr>)}
      <tr><th scope="row">夹爪（原生）</th><td>{fmt(state?.measured_gripper_native, 3)}</td><td>{fmt(state?.target_gripper_native, 3)}</td></tr>
      <tr><th scope="row">夹爪（数据集）</th><td>{fmt(state?.measured_gripper_dataset, 3)}</td><td>{fmt(state?.target_gripper_dataset, 3)}</td></tr></tbody>
    </table>
  </article>
}

function StatusPanel({status, age, relay, engaged, enabled}: {
  status?: TeleopStatus; age: number | null; relay: RelayState; engaged: boolean | null; enabled: ReadonlySet<CameraId>
}) {
  const {session, host, link, quest, turn} = status ?? {}
  const stop = session?.stop
  const rows: [string, ReactNode][] = [
    ['会话进程', session?.alive ? <>{t('运行中')} · {session.pgid ?? '—'}</> : session ? '会话未运行' : '—'],
    ['停放状态', stop ? <span className={stop.state === 'timeout' || stop.state === 'refused' ? 'red' : undefined}>
      {t(stopStates[stop.state])}{stop.elapsed_s != null && ' · ' + seconds(stop.elapsed_s)}
    </span> : '—'],
    ['暂停状态', yesNo(host?.paused)],
    ['Quest 帧年龄', seconds(host?.quest.xr_frame_age_s)],
    ['录制状态', host ? host.recording.active ? '录制中' : '空闲' : '—'],
    ['主机状态年龄', seconds(age)],
    ['控制服务', stateLabel(link?.host_ok)],
    ['中继页面', stateLabel(link?.relay_page)],
    ['中继 WebSocket', relay === 'connecting' ? '正在连接' : stateLabel(relay === 'open')],
    ['中继 IK 离合', yesNo(engaged ?? undefined)],
    ['ADB', <code translate="no">{quest?.adb_state ?? '—'}</code>],
    ['coturn', turn ? `${t(turn.running ? '运行中' : '未启动')} · ${t(turn.listening ? '3478 已监听' : '3478 未监听')}` : '—'],
  ]
  if (runtimeSetup(status).link === 'ethernet') rows.push(
    ['控制隧道 · 18450', stateLabel(link?.control_tunnel)],
    ['中继隧道 · 8443', stateLabel(link?.relay_tunnel)],
    ['网卡速率', <code className={slowLink(link) ? 'amber' : undefined}>{speed(link)}</code>],
  )
  for (const id of cameraOrder) {
    const frameAge = seconds(host?.cameras[id]?.last_new_frame_age_s)
    rows.push([cameraNames[id], enabled.has(id) ? frameAge : t('画面已关闭') + ' · ' + frameAge])
  }
  return <article className="panel">
    <header><h2><Activity/>遥操作状态</h2></header>
    <Specs rows={rows}/>
    {stop?.message && <p>{responseLabels[stop.message] ?? stop.message}</p>}
    {host?.console_error && <p className="red">{host.console_error}</p>}
    {host?.resume_block_reason && <p className="amber">{responseLabels[host.resume_block_reason] ?? host.resume_block_reason}</p>}
    <table className="teleop-joints">
      <thead><tr><th scope="col">机械臂</th><th scope="col">握键按住</th><th scope="col">冻结</th><th scope="col">归位</th></tr></thead>
      <tbody>{arms.map(arm => {
        const homing = host?.homing
        const selected = homing?.active && homing.arms.includes(arm)
        return <tr key={arm}><th scope="row">{armNames[arm]}</th>
          <td>{yesNo(host?.arms[arm].grip_held)}</td><td>{yesNo(host?.arms[arm].frozen)}</td>
          <td>{selected ? fmt(homing.progress * 100, 0) + '%' : yesNo(homing ? false : undefined)}</td>
        </tr>
      })}</tbody>
    </table>
  </article>
}

export function Teleop({workspace, claim, openTeleop, onShared, s, act, locked: deviceLocked, linked, openSettings, lastDataset, rememberDataset}: Props) {
  const canControl = linked && s.control && !!s.token
  const access = useRef({control: canControl, token: s.token})
  access.current = {control: canControl, token: s.token}
  const [api] = useState(() => teleopApi(() => access.current))
  const [sample, setSample] = useState<StatusSample | null>(null)
  const [statusFailed, setStatusFailed] = useState(false)
  const [steps, setSteps] = useState<SetupStep[]>([])
  const [now, setNow] = useState(() => performance.now())
  const sessionSeenAt = useRef(0)
  const [task, setTask] = useState('')
  const [homeArm, setHomeArm] = useState<HomeArm>('both')
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  const [feedback, setFeedback] = useState<{text: string; error: boolean; path?: string} | null>(null)
  const [enabled, setEnabled] = useState(() => new Set<CameraId>(cameraIds))
  const enabledRef = useRef(enabled)
  const relayRef = useRef<ReturnType<typeof connectRelay> | null>(null)
  const [relay, setRelay] = useState<RelayState>('offline')
  const [streams, setStreams] = useState<Partial<Record<CameraId, MediaStream>>>({})
  const [advertised, setAdvertised] = useState<CameraId[] | null>(null)
  const [engaged, setEngaged] = useState<boolean | null>(null)
  const status = sample?.status
  const alive = !!status?.session.alive
  const monitoring = !!status?.link.monitoring
  const shared = alive || monitoring
  useEffect(() => {
    onShared(shared)
    return () => onShared(false)
  }, [shared, onShared])
  const preview = previewActive(status) || s.camera === 'running' || s.camera === 'starting'
  const age = hostStatusAge(sample, now)
  const lost = linkLost(sample, now, sessionSeenAt.current)
  const host = status?.host
  const recording = host?.recording
  const datasetPath = host?.dataset_root
  const runtime = status?.runtime
  const pgid = status?.session.pgid ?? null
  const observedPath = datasetPath || (lastDataset?.runtime === runtime && (!alive || lastDataset?.pgid === pgid) ? lastDataset?.path : null)
  const pullName = datasetName(observedPath)

  const [setupOpen, setSetupOpen] = useState(true)
  const [diagramOpen, setDiagramOpen] = useState(true)
  useEffect(() => {
    const expanded = defaultExpanded(status)
    setSetupOpen(expanded && !preview && !monitoring)
    setDiagramOpen(expanded)
  }, [alive, preview, monitoring])

  useEffect(() => {
    const stopStatus = poll(api.status, value => {
      setStatusFailed(!value)
      if (!value) return
      const receivedAt = performance.now()
      if (value.session.alive) {
        if (sessionSeenAt.current === 0 || value.host) sessionSeenAt.current = receivedAt
      } else {
        sessionSeenAt.current = 0
      }
      setSample({status: value, receivedAt})
      setNow(receivedAt)
    }, 400)
    const stopChecks = poll(api.setupChecks, value => setSteps(value?.steps ?? []), 1800)
    const clock = setInterval(() => setNow(performance.now()), 100)
    return () => { stopStatus(); stopChecks(); clearInterval(clock) }
  }, [api])

  useEffect(() => {
    if (datasetPath && runtime) rememberDataset({path: datasetPath, runtime, pgid})
  }, [datasetPath, runtime, pgid, rememberDataset])

  useEffect(() => {
    if (!feedback || feedback.error) return
    const timer = setTimeout(() => setFeedback(null), feedback.error || feedback.path ? 7500 : 3300)
    return () => clearTimeout(timer)
  }, [feedback])

  const relayPort = s.demo ? status?.link.relay_port : 8443
  const relayReady = !preview && !!status?.link.relay_page && (!s.demo || !!relayPort)
  useEffect(() => {
    if (!relayReady) return
    let retry: ReturnType<typeof setTimeout>
    function open() {
      relayRef.current = connectRelay([...enabledRef.current], {
        state(state) {
          setRelay(state)
          if (state === 'offline') {
            setStreams({})
            setAdvertised(null)
            setEngaged(null)
            retry = setTimeout(open, 1200)
          }
        },
        stream(id, stream) { setStreams(previous => ({...previous, [id]: stream})) },
        cameras: setAdvertised,
        engaged: setEngaged,
      }, undefined, undefined, relayPort)
    }
    open()
    return () => {
      clearTimeout(retry)
      relayRef.current?.close()
      relayRef.current = null
      setRelay('offline')
      setStreams({})
      setAdvertised(null)
      setEngaged(null)
    }
  }, [relayReady, relayPort])

  const locked = !canControl || busy
  const active = alive && !preview && status.session.stop.state !== 'stopping'
  const allowHost = !locked && active && !lost && !!status?.link.host_ok && !!host
  const startReason = !linked || statusFailed ? '控制链路中断'
    : !s.control ? '当前窗口只读，接管后可启动会话。'
    : busy ? '正在处理请求，请稍候。'
    : !status ? '正在连接'
    : !status.link.host_reachable ? '请先在设置中连接机器人。'
    : s.teach !== 'off' || s.sequence?.active || s.data.auto ? '请先结束示教或自动采集。'
    : s.camera === 'starting' ? '相机正在启动，请稍候。'
    : ''
  const allowStart = !locked && !startReason && !alive
  const allowDiscard = allowHost && !!recording?.active
  const allowHome = allowHost && !host.homing.active
  const allowed = (intent: Confirmation) => ({
    stop: canControl,
    home: allowHome,
    discard: allowDiscard,
    'start-session': allowStart,
  })[intent.kind]

  async function perform(request: () => Promise<Awaited<ReturnType<typeof sendConfirmed>>>, stop = false) {
    if (!access.current.control || (!stop && sending.current)) return
    if (!stop) {
      sending.current = true
      setBusy(true)
    }
    setFeedback(null)
    try {
      const result = await request()
      const accepted = 'accepted' in result
      const ok = accepted ? result.accepted : result.ok
      const message = accepted ? result.reason ?? (ok ? 'accepted' : 'request_failed') : result.message
      setFeedback({text: responseLabels[message] ?? message, error: !ok, path: 'path' in result ? result.path : undefined})
    } finally {
      if (!stop) {
        sending.current = false
        setBusy(false)
      }
    }
  }

  const confirmed = useRef<(intent: Confirmation) => void>(noOp)
  confirmed.current = intent => {
    if (!allowed(intent)) return
    void perform(async () => {
      if (intent.kind === 'start-session' && preview) {
        if (!await act('camera', {enabled:false})) return {ok:false, message:'无法释放标定相机，请查看运行日志。'}
        if (!access.current.control) return {ok:false, message:'当前页面无控制权'}
      }
      return sendConfirmed(api, intent)
    }, intent.kind === 'stop')
  }
  const [confirmation] = useState(() => createConfirmation(intent => confirmed.current(intent)))
  const [dialog, setDialog] = useState(confirmation.state)
  function openDialog(intent: Confirmation) {
    if (!allowed(intent)) return
    confirmation.open(intent)
    setDialog(confirmation.state)
  }
  function closeDialog() {
    confirmation.cancel()
    setDialog(confirmation.state)
  }

  useEffect(() => {
    if (!canControl || workspace) {
      confirmation.cancel()
      setDialog(null)
    }
  }, [canControl, workspace, confirmation])
  const startSession = () => openDialog({kind: 'start-session', task: task.trim()})
  const setupAction = (action: SetupAction) => {
    const success = {
      monitor_start: '双端预览已启动',
      monitor_stop: '双端预览已停止',
      adb_reverse: '已设置 ADB 转发',
      open_headset_page: '已发送打开头显页面的请求',
      turn_start: 'coturn 已启动',
      turn_stop: 'coturn 已停止',
    }
    void perform(async () => {
      if (action === 'monitor_start' && status?.quest.adb_state === 'device') {
        const forward = await api.setupAction('adb_reverse')
        if (!forward.ok) return forward
        if (!status.turn.listening) {
          const turn = await api.setupAction('turn_start')
          if (!turn.ok) return turn
        }
      }
      const result = await api.setupAction(action)
      return result.ok ? {...result, message: success[action]} : result
    })
  }
  function toggleCamera(id: CameraId) {
    if (!access.current.control) return
    const next = new Set(enabledRef.current)
    const on = !next.delete(id)
    if (on) next.add(id)
    enabledRef.current = next
    setEnabled(next)
    relayRef.current?.toggle(id, on)
  }

  const left = host?.arms.left.measured_rad
  const right = host?.arms.right.measured_rad
  const sessionLabel = !status || lost || statusFailed ? '状态未知'
    : status.session.stop.state === 'stopping' ? stopStates.stopping
    : !alive ? '会话未运行' : !status.link.host_ok ? '正在连接'
    : host?.paused ? '暂停' : '运行中'
  const twinReady = !lost && left?.length === 6 && right?.length === 6 && left.every(Number.isFinite) && right.every(Number.isFinite)
  return <div className="stack teleop">
    {workspace && shared && <div className="row between wrap">
      <Badge tone={relay === 'open' ? 'green' : 'muted'}>电脑与 Quest 同步监看</Badge>
      <button className="primary" onClick={openTeleop}>进入遥操作</button>
    </div>}
    {!workspace && <>
    {lost && <div className="warning teleop-link-lost" role="alert"><AlertTriangle/>控制链路中断</div>}
    {statusFailed && !lost && <div className="warning" role="status"><AlertTriangle/>暂时无法读取遥操作状态。</div>}
    {!s.demo && <div className="panel row between wrap">
      <div>
        <h2><Video/>{monitoring || alive ? '电脑与 Quest 同步监看' : '双端预览'}</h2>
        <small>{alive ? '两端独立显示，关闭电脑画面不会停止录制。'
          : monitoring ? '仅共享画面，机械臂未由预览启动。开始会话时画面会短暂重连。'
          : '自动切换到共享画面，不启动机械臂。'}</small>
      </div>
      <div className="row wrap">
        {!alive && <button className={monitoring ? 'outline' : 'primary'}
          disabled={locked || deviceLocked || !status || statusFailed || (!monitoring && !status.link.host_reachable)}
          onClick={() => setupAction(monitoring ? 'monitor_stop' : 'monitor_start')}>
          {monitoring ? '停止双端预览' : '开启双端预览'}
        </button>}
        {(monitoring || alive) && <button disabled={locked || !status?.link.relay_page || status.quest.adb_state !== 'device'}
          onClick={() => setupAction('open_headset_page')}>打开头显页面</button>}
      </div>
    </div>}
    {preview && <small>确认启动会话后将自动切换相机，无需手动停止预览。</small>}
    <Foldout title="连接检查清单" icon={<ClipboardCheck/>} expanded={setupOpen} toggle={() => setSetupOpen(!setupOpen)}>
      <SetupChecklist status={status} steps={steps} locked={locked} startDisabled={!allowStart}
        startSession={startSession} setup={setupAction} openSettings={openSettings}/>
    </Foldout>

    <article className="panel">
      <header className="row between wrap"><h2><Gamepad2/>会话控制</h2>
        <div className="row wrap">
        <Badge tone={active && !lost && !statusFailed && status?.link.host_ok ? 'green' : 'muted'}>{sessionLabel}</Badge>
        <Badge tone="muted">{runtime === 'local' ? '本机模式' : runtime === 'remote' ? '远程模式' : '状态未知'}</Badge></div>
      </header>
      {(!alive || !canControl) && startReason && <div className="row wrap warning">
        <span>{startReason}</span>
        {linked && !s.control && s.canClaim && <button className="primary" disabled={!!s.busy || !!s.sequence?.active || !!s.armActive}
          onClick={claim}>在此窗口接管</button>}
        {canControl && status && !status.link.host_reachable && <button onClick={openSettings}>连接检查</button>}
        {s.claimNotice && <small>{s.claimNotice}</small>}
      </div>}
      <div className="row between wrap teleop-session">
        <div className="row wrap">
          <button className="primary" disabled={!allowStart} onClick={startSession}>{labels['start-session']}</button>
          <button className="teleop-pause" disabled={!allowHost || (host.paused && !host.homing.active)}
            onClick={() => perform(() => api.command({cmd: 'pause'}))}>暂停</button>
          <button disabled={!allowHost || !host.paused || host.homing.active}
            onClick={() => perform(() => api.command({cmd: 'resume'}))}>恢复遥操作</button>
          <label className="row tight">归位手臂<select disabled={!canControl} value={homeArm} onChange={e => setHomeArm(e.target.value as HomeArm)}>
            {(['both', ...arms] as const).map(arm => <option key={arm} value={arm}>{armNames[arm]}</option>)}
          </select></label>
          <button className="teleop-home" disabled={!allowHome} onClick={() => openDialog({kind: 'home', arm: homeArm})}>{labels.home}</button>
          <button disabled={locked || status?.quest.adb_state !== 'device'} onClick={() => perform(api.exitVr)}>退出 VR</button>
        </div>
        <div className="teleop-stop">
          <button className="danger" disabled={!canControl} onClick={() => openDialog({kind: 'stop'})}><CircleStop/>{labels.stop}</button>
        </div>
      </div>
      <p>暂停会冻结两臂、保持上电并忽略 Quest，录制继续。恢复前松开两侧握键，恢复后重新握键。</p>
      <p>操作台失联时，会话不会自动暂停。退出 VR 后，机器人仍上电保持。</p>
    </article>

    </>}
    {preview || (workspace && !shared) ? <Cameras s={s} act={act} locked={deviceLocked} linked={linked}/> : <div>
      <header className="toolbar row between wrap"><h2><Scan/>遥操作画面</h2>
        {!s.demo && !alive && !monitoring && s.connected && <button disabled={deviceLocked || !linked} onClick={()=>act('camera',{enabled:true})}>启动预览</button>}
        {s.demo && <small>模拟模式仅演示控制流程，不提供真机视频或录制文件。</small>}
      </header>
      <div className="three">{cameraOrder.map(id => <CameraTile key={id} id={id} stream={preview ? undefined : streams[id]}
        advertised={advertised?.includes(id)} enabled={enabled.has(id)} disabled={!canControl || preview} toggle={() => toggleCamera(id)}/>)}</div>
    </div>}

    {!workspace && <>
    <div className="two">
      <article className="panel">
        <header className="row between"><h2><Video/>录制</h2><Badge tone={recording?.active ? 'amber' : 'muted'}>
          {recording?.active ? '录制中' : recording ? '空闲' : '状态未知'}
        </Badge></header>
        <div className="controlbody">
          <label className="field">任务描述<input disabled={!canControl} value={task} onChange={e => setTask(e.target.value)}/></label>
          <small>启动会话时设定默认任务。开始录制时留空则使用会话默认任务。</small>
          <div className="row wrap">
            <button disabled={!allowHost || !!recording?.active} className="primary"
              onClick={() => perform(() => api.command({cmd: 'start', task: task.trim()}))}>开始录制</button>
            <button disabled={!allowDiscard || !recording.frames} onClick={() => perform(() => api.command({cmd: 'save'}))}>保存本条</button>
            <button disabled={!allowDiscard} onClick={() => openDialog({kind: 'discard', frames: recording?.frames ?? 0})}>{labels.discard}</button>
          </div>
        </div>
        <Specs rows={[
          ['本条帧数', recording?.frames ?? '—'],
          ['开始 / 保存 / 丢弃', recording ? `${recording.started} / ${recording.saved} / ${recording.discarded}` : '—'],
          ['当前任务', <span translate="no">{recording?.task || '—'}</span>],
          ['数据集路径', <code translate="no">{observedPath ?? '—'}</code>],
        ]}/>
        {recording?.active && <p>请先保存或丢弃当前录制，再开始下一条。</p>}
        {status && runtimeSetup(status).pullDataset && <button disabled={locked || alive || statusFailed || !pullName}
          onClick={() => { if (pullName) void perform(() => api.pullDataset(pullName)) }}>拉回数据集</button>}
      </article>
      <StatusPanel status={status} age={age} relay={relay} engaged={engaged} enabled={enabled}/>
    </div>

    <div className="two">{arms.map(arm => <JointReadings key={arm} arm={arm} state={host?.arms[arm]}/>)}</div>
    {twinReady && <Suspense fallback={<p>正在载入…</p>}>
      <Twin route side="left" actual={{left: left.map(deg), right: right.map(deg)}} target={[]}
        valid={false} moving speed={0} onReady={noOp}/>
    </Suspense>}

    <Foldout title="Quest 2 手柄示意图" icon={<Gamepad2/>} expanded={diagramOpen} toggle={() => setDiagramOpen(!diagramOpen)}>
      <QuestDiagram/>
    </Foldout>

    {feedback && <div className={'toast ' + (feedback.error ? 'bad' : '')} role="status">
      {feedback.error && <button onClick={()=>setFeedback(null)}>关闭</button>}
      {feedback.text}{feedback.path && <> · <code translate="no">{feedback.path}</code></>}
    </div>}

    {dialog && <Modal title={labels[dialog.intent.kind]} close={closeDialog}>
      {dialog.intent.kind === 'start-session' && <p>确认后将切换相机并启动双臂控制，画面会短暂重连。</p>}
      {dialog.intent.kind === 'stop' && <p>{stopNote}</p>}
      {dialog.intent.kind === 'home' && <>
        <p>{homeNote}</p>
        <p>{t('归位手臂')} · {t(armNames[dialog.intent.arm])}</p>
        {dialog.intent.arm !== 'both' && <p>指定手臂归位，另一臂保持不动。</p>}
        <p>归位期间忽略 Quest。可用暂停停在当前姿态，从暂停状态开始的归位完成后仍保持暂停。</p>
      </>}
      <label className="teleop-confirm">
        <input type="checkbox" checked={dialog.checked} onChange={event => {
          confirmation.check(event.target.checked)
          setDialog(confirmation.state)
        }}/>
        <span translate="no">{t(checks[dialog.intent.kind]).replace('{frames}',
          String(dialog.intent.kind === 'discard' ? recording?.frames ?? dialog.intent.frames : ''))}</span>
      </label>
      <div className="row end wrap">
        <button onClick={closeDialog}>取消</button>
        <button className={dialog.intent.kind === 'stop' || dialog.intent.kind === 'discard' ? 'danger' : 'primary'}
          disabled={!confirmation.canConfirm || !allowed(dialog.intent)} onClick={() => {
            confirmation.confirm()
            setDialog(confirmation.state)
          }}>确认</button>
      </div>
    </Modal>}
    </>}
  </div>
}
