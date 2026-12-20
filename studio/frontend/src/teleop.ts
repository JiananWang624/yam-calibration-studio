export const cameraIds = ['top', 'left_wrist', 'right_wrist'] as const
export type CameraId = typeof cameraIds[number]
export type Arm = 'left' | 'right'
export type HomeArm = Arm | 'both'
export type Command =
  | {cmd: 'pause' | 'resume' | 'save' | 'discard'}
  | {cmd: 'home'; arm: HomeArm}
  | {cmd: 'start'; task: string}
export type SetupAction = 'monitor_start' | 'monitor_stop' | 'adb_reverse' | 'open_headset_page' | 'turn_start' | 'turn_stop'
export type StopState = 'idle' | 'stopping' | 'stopped' | 'timeout' | 'refused' | 'not_running'
export type ArmStatus = {
  measured_rad: number[] | null
  measured_gripper_native: number | null
  measured_gripper_dataset: number | null
  target_rad: number[] | null
  target_gripper_native: number | null
  target_gripper_dataset: number | null
  state_age_s: number | null
  grip_held: boolean
  frozen: boolean
  rest_rad: number[]
}
export type HostStatus = {
  t: number
  seq_last: number
  paused: boolean
  paused_since: number | null
  resume_block_reason: string | null
  homing: {active: boolean; arms: Arm[]; progress: number; return_to_paused: boolean}
  arms: Record<Arm, ArmStatus>
  quest: {xr_frame_age_s: number | null}
  cameras: Partial<Record<CameraId, {last_new_frame_age_s: number | null}>>
  recording: {
    active: boolean; frames: number; task: string; started: number; saved: number
    discarded: number; last_message: string | null; last_event: string | null
  }
  loop_hz: number
  server_ok: boolean
  console_error: string | null
  dataset_root: string | null
}
export type TeleopStatus = {
  mode: 'idle' | 'teleop' | 'preview'
  runtime: 'remote' | 'local'
  preview_running: boolean
  session: {
    alive: boolean; pgid: number | null; started_at: number | null
    stop: {state: StopState; message: string | null; elapsed_s: number | null}
  }
  link: {
    host_reachable: boolean
    iface: string | null
    speed_mbps: number | null
    speed_warn: boolean
    control_tunnel: boolean | null
    relay_tunnel: boolean | null
    monitoring?: boolean
    relay_page: boolean
    relay_port?: number
    host_status_age_s: number | null
    host_ok: boolean
    can?: Record<'can0' | 'can1', string | null>
  }
  quest: {
    adb_state: 'device' | 'unauthorized' | 'offline' | 'absent'
    serial: string | null
    reverse: Record<'8443' | '3478', boolean>
    page_open: boolean
  }
  turn: {running: boolean; owned: boolean; listening: boolean; binary_found: boolean}
  host: HostStatus | null
}
export const setupStepIds = ['quest_usb', 'host_link', 'port_forward', 'turn', 'session', 'headset_page'] as const
export type SetupStep = {
  id: typeof setupStepIds[number]; state: 'ok' | 'warn' | 'fail' | 'unknown'; detail: string
}
type Reply = {ok: boolean; message: string; pgid?: number; path?: string}
type CommandReply = {accepted: boolean; reason: string | null; seq: number | null}
type ApiError = {ok: false; message: string}

export function teleopApi(access: () => {control: boolean; token?: string}, request = fetch) {
  async function get<T>(endpoint: string, signal?: AbortSignal): Promise<T> {
    const response = await request('/api/teleop/' + endpoint, {cache: 'no-store', signal})
    if (!response.ok) throw Error('status_unavailable')
    return response.json()
  }

  async function post<T>(endpoint: string, body = {}): Promise<T | ApiError> {
    const {control, token} = access()
    if (!control || !token) return {ok: false, message: 'read-only window'}
    try {
      const response = await request('/api/teleop/' + endpoint, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-YAM-Token': token},
        body: JSON.stringify(body),
      })
      const result = await response.json()
      // Host command rejections can have an HTTP error status and still carry a reason.
      if (response.ok || result.accepted === false) return result
      return {ok: false, message: result.message || result.detail || 'request_failed'}
    } catch {
      return {ok: false, message: 'request_failed'}
    }
  }

  return {
    status: (signal?: AbortSignal) => get<TeleopStatus>('status', signal),
    setupChecks: (signal?: AbortSignal) => get<{steps: SetupStep[]}>('setup-checks', signal),
    command: (command: Command) => post<CommandReply>('command', command),
    stop: () => post<Reply>('stop'),
    startSession: (task: string) => post<Reply>('start-session', {task}),
    exitVr: () => post<Reply>('exit-vr'),
    setupAction: (action: SetupAction) => post<Reply>('setup-action', {action}),
    pullDataset: (name: string) => post<Reply>('pull-dataset', {name}),
  }
}
export type TeleopApi = ReturnType<typeof teleopApi>

export function poll<T>(read: (signal: AbortSignal) => Promise<T>, update: (value: T | null) => void, interval: number) {
  const lifetime = new AbortController()
  let next: ReturnType<typeof setTimeout>
  async function tick() {
    const timeout = AbortSignal.timeout(5000)
    const signal = AbortSignal.any([lifetime.signal, timeout])
    try {
      const value = await read(signal)
      if (!lifetime.signal.aborted) update(value)
    } catch {
      if (!lifetime.signal.aborted) update(null)
    } finally {
      if (!lifetime.signal.aborted) next = setTimeout(tick, interval)
    }
  }
  void tick()
  return () => {
    lifetime.abort()
    clearTimeout(next)
  }
}

export const LINK_TIMEOUT_S = 1.5
export type StatusSample = {status: TeleopStatus; receivedAt: number}
export function hostStatusAge(sample: StatusSample | null, now: number) {
  const age = sample?.status.link.host_status_age_s
  return age == null || !sample ? null : age + Math.max(0, now - sample.receivedAt) / 1000
}
export function linkLost(sample: StatusSample | null, now: number, sessionSeenAt: number) {
  return !!sample?.status.session.alive &&
    (hostStatusAge(sample, now) ?? Math.max(0, now - sessionSeenAt) / 1000) > LINK_TIMEOUT_S
}
export const defaultExpanded = (status?: TeleopStatus) => !status?.session.alive
export const previewActive = (status?: TeleopStatus) => status?.mode === 'preview' || !!status?.preview_running
export function runtimeSetup(status?: TeleopStatus) {
  return status?.runtime === 'local'
    ? {link: 'can', forwarding: 'adb', pullDataset: false} as const
    : {link: 'ethernet', forwarding: 'tunnels', pullDataset: true} as const
}
export const datasetName = (path?: string | null) => path?.match(/(?:^|\/)(\d{8}-\d{6})\/?$/)?.[1]

export type Confirmation =
  | {kind: 'stop'}
  | {kind: 'home'; arm: HomeArm}
  | {kind: 'discard'; frames: number}
  | {kind: 'start-session'; task: string}

export function createConfirmation(send: (intent: Confirmation) => void) {
  let state: {intent: Confirmation; checked: boolean} | null = null
  return {
    get state() { return state },
    get canConfirm() { return !!state?.checked },
    open(intent: Confirmation) { state = {intent, checked: false} },
    check(checked: boolean) { if (state) state = {...state, checked} },
    cancel() { state = null },
    confirm() {
      if (!state?.checked) return
      const {intent} = state
      state = null
      send(intent)
    },
  }
}
export function sendConfirmed(api: TeleopApi, intent: Confirmation) {
  switch (intent.kind) {
    case 'stop': return api.stop()
    case 'home': return api.command({cmd: 'home', arm: intent.arm})
    case 'discard': return api.command({cmd: 'discard'})
    case 'start-session': return api.startSession(intent.task)
  }
}

export type RelayState = 'connecting' | 'open' | 'offline'
type RelayObserver = {
  state: (state: RelayState) => void
  stream: (camera: CameraId, stream: MediaStream) => void
  engaged: (engaged: boolean) => void
  cameras: (ids: CameraId[]) => void
}
type RelayMessage =
  | {type: 'webrtc_request'; enabled_cameras: CameraId[]}
  | {type: 'webrtc_answer'; sdp: string; sdp_type: 'answer'}
  | {type: 'camera_toggle'; camera_id: CameraId; enabled: boolean}

function waitForIce(peer: RTCPeerConnection, signal: AbortSignal) {
  if (signal.aborted) return Promise.reject(signal.reason)
  if (peer.iceGatheringState === 'complete') return Promise.resolve()
  return new Promise<void>((resolve, reject) => {
    function cleanup() {
      peer.removeEventListener('icegatheringstatechange', complete)
      signal.removeEventListener('abort', abort)
    }
    function complete() {
      if (peer.iceGatheringState !== 'complete') return
      cleanup()
      resolve()
    }
    function abort() {
      cleanup()
      reject(signal.reason)
    }
    peer.addEventListener('icegatheringstatechange', complete)
    signal.addEventListener('abort', abort, {once: true})
    complete()
  })
}

export function connectRelay(
  initial: readonly CameraId[],
  observer: RelayObserver,
  openSocket = (url: string) => new WebSocket(url),
  makePeer = (config: RTCConfiguration) => new RTCPeerConnection(config),
  port = 8443,
) {
  const enabled = new Set(initial)
  const socket = openSocket(`ws://127.0.0.1:${port}/ws`)
  const lifetime = new AbortController()
  let peer: RTCPeerConnection | null = null
  let negotiated = false
  let requested: CameraId[] = []
  let deadline: ReturnType<typeof setTimeout>
  const send = (message: RelayMessage) => {
    if (socket.readyState === 1) socket.send(JSON.stringify(message))
  }
  function cleanup() {
    clearTimeout(deadline)
    lifetime.abort()
    peer?.close()
    peer = null
  }
  observer.state('connecting')
  socket.onopen = () => {
    observer.state('open')
    requested = cameraIds.filter(id => enabled.has(id))
    send({type: 'webrtc_request', enabled_cameras: requested})
    deadline = setTimeout(() => socket.close(), 10000)
  }
  socket.onclose = () => {
    cleanup()
    observer.state('offline')
  }
  socket.onmessage = async event => {
    if (lifetime.signal.aborted) return
    let message
    try { message = JSON.parse(event.data) } catch { return }
    if (!message) return
    if (message.type === 'ik_state' && typeof message.engaged === 'boolean') {
      observer.engaged(message.engaged)
    }
    if ((message.type === 'camera_list' || message.type === 'webrtc_offer') && Array.isArray(message.cameras)) {
      const advertised = message.cameras as ({id?: string} | null)[]
      observer.cameras(cameraIds.filter(id => advertised.some(camera => camera?.id === id)))
    }
    if (message.type !== 'webrtc_offer' || message.sdp_type !== 'offer' || typeof message.sdp !== 'string' || peer) return

    try {
      const connection = makePeer({iceServers: []})
      peer = connection
      connection.ontrack = event => {
        const stream = event.streams[0]
        const id = cameraIds.find(id => id === stream?.id)
        if (id && !lifetime.signal.aborted) observer.stream(id, stream)
      }
      connection.onconnectionstatechange = () => {
        if (!lifetime.signal.aborted && connection.connectionState === 'failed') socket.close()
      }
      await connection.setRemoteDescription({type: 'offer', sdp: message.sdp})
      await connection.setLocalDescription(await connection.createAnswer())
      await waitForIce(connection, lifetime.signal)
      if (lifetime.signal.aborted || !connection.localDescription) return
      send({type: 'webrtc_answer', sdp: connection.localDescription.sdp, sdp_type: 'answer'})
      clearTimeout(deadline)
      negotiated = true
      for (const id of cameraIds) {
        // The relay treats an empty enabled_cameras list as its default (all on).
        const wasEnabled = requested.length === 0 || requested.includes(id)
        if (wasEnabled !== enabled.has(id)) send({type: 'camera_toggle', camera_id: id, enabled: enabled.has(id)})
      }
    } catch {
      if (!lifetime.signal.aborted) socket.close()
    }
  }
  return {
    toggle(id: CameraId, on: boolean) {
      if (enabled.has(id) === on) return
      if (on) enabled.add(id)
      else enabled.delete(id)
      if (negotiated) send({type: 'camera_toggle', camera_id: id, enabled: on})
    },
    close() {
      socket.onopen = socket.onclose = socket.onmessage = null
      cleanup()
      socket.close()
    },
  }
}
