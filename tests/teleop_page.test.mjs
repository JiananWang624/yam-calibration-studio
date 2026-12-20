import assert from 'node:assert/strict'
import {execFile} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {promisify} from 'node:util'
import test from 'node:test'

const frontend = new URL('../studio/frontend/', import.meta.url)
const {stdout: bundle} = await promisify(execFile)(fileURLToPath(new URL('node_modules/.bin/esbuild', frontend)), [
  'src/teleop.ts', '--bundle', '--format=esm', '--platform=browser',
], {cwd: frontend, encoding: 'buffer'})
const {
  cameraIds, connectRelay, createConfirmation, datasetName, defaultExpanded, hostStatusAge,
  linkLost, poll, previewActive, runtimeSetup, sendConfirmed, teleopApi,
} = await import('data:text/javascript;base64,' + bundle.toString('base64'))

// T051 section 3.2 status and setup checks, with the section 3.1 host status expanded.
const remote = {
  mode: 'teleop', runtime: 'remote', preview_running: false,
  session: {
    alive: true, pgid: 12345, started_at: 1766267900.0,
    stop: {state: 'idle', message: null, elapsed_s: null},
  },
  link: {
    host_reachable: true, iface: 'enp0s31f6', speed_mbps: 1000, speed_warn: false,
    control_tunnel: true, relay_tunnel: true, relay_page: true, host_status_age_s: 0.12, host_ok: true,
  },
  quest: {
    adb_state: 'device', serial: '1WMHH…', reverse: {8443: true, 3478: true}, page_open: true,
  },
  turn: {running: true, owned: true, listening: true, binary_found: true},
  host: {
    t: 1766268000.12, seq_last: 17, paused: false, paused_since: null, resume_block_reason: null,
    homing: {active: false, arms: [], progress: 0.0, return_to_paused: false},
    arms: {
      left: {
        measured_rad: [0.01, 0.52, 0.48, 0.0, 0.0, 0.0], measured_gripper_native: 0.98,
        measured_gripper_dataset: 0.02, target_rad: [0.01, 0.52, 0.48, 0.0, 0.0, 0.0],
        target_gripper_native: 1.0, target_gripper_dataset: 0.0, state_age_s: 0.004,
        grip_held: true, frozen: false, rest_rad: [0, 0, 0, 0, 0, 0],
      },
      right: {
        measured_rad: null, measured_gripper_native: null, measured_gripper_dataset: null,
        target_rad: null, target_gripper_native: null, target_gripper_dataset: null,
        state_age_s: null, grip_held: false, frozen: false, rest_rad: [0, 0, 0, 0, 0, 0],
      },
    },
    quest: {xr_frame_age_s: 0.011},
    cameras: {
      top: {last_new_frame_age_s: 0.02}, left_wrist: {last_new_frame_age_s: 0.03},
      right_wrist: {last_new_frame_age_s: null},
    },
    recording: {
      active: true, frames: 412, task: 'pick the screwdriver', started: 3,
      saved: 1, discarded: 1, last_message: 'started', last_event: 'started',
    },
    loop_hz: 29.9, server_ok: true, console_error: null, dataset_root: '/workspace/datasets/20261220-221500',
  },
}
const local = {
  ...remote, runtime: 'local',
  link: {
    ...remote.link, iface: null, speed_mbps: null, control_tunnel: null, relay_tunnel: null,
    can: {can0: 'up', can1: 'up'},
  },
}
const setup = {
  steps: [
    {id: 'quest_usb', state: 'ok', detail: '1WMHH… device'},
    {id: 'host_link', state: 'warn', detail: '192.168.50.1 reachable · 100 Mb/s'},
    {id: 'port_forward', state: 'fail', detail: 'adb reverse 3478 missing'},
    {id: 'turn', state: 'ok', detail: 'turnserver pid 4242 on 127.0.0.1:3478'},
    {id: 'session', state: 'unknown', detail: 'not started'},
    {id: 'headset_page', state: 'fail', detail: 'page not open'},
  ],
}

function mockApi(status = remote) {
  const calls = []
  const authority = {control: true, token: 'control-window'}
  const replies = {
    status,
    'setup-checks': setup,
    command: {accepted: true, reason: null, seq: 18},
    stop: {ok: true, message: 'stopping'},
    'start-session': {ok: true, message: 'started', pgid: 12345},
    'exit-vr': {ok: true, message: '已退出 VR（机器人仍上电保持）'},
    'setup-action': {ok: true, message: 'ready'},
    'pull-dataset': {ok: true, message: 'pulled', path: 'teleop-datasets/20261220-221500'},
  }
  const api = teleopApi(() => authority, async (url, init) => {
    calls.push({url, ...init})
    assert.ok(Object.hasOwn(replies, url.split('/').at(-1)))
    return new Response(JSON.stringify(replies[url.split('/').at(-1)]))
  })
  return {api, authority, calls}
}

for (const [intent, endpoint, payload] of [
  [{kind: 'stop'}, 'stop', {}],
  [{kind: 'home', arm: 'right'}, 'command', {cmd: 'home', arm: 'right'}],
  [{kind: 'discard', frames: remote.host.recording.frames}, 'command', {cmd: 'discard'}],
  [{kind: 'start-session', task: remote.host.recording.task}, 'start-session', {task: remote.host.recording.task}],
]) {
  test(intent.kind + ' opens unchecked, cancels without I/O, and sends one confirmed request', async () => {
    const {api, calls} = mockApi()
    const replies = []
    const dialog = createConfirmation(command => replies.push(sendConfirmed(api, command)))
    dialog.check(true)
    dialog.confirm()
    assert.equal(dialog.state, null)
    assert.equal(calls.length, 0)

    // Both the Cancel button and Radix's Escape dismissal use cancel().
    for (const dismissal of ['Cancel', 'Escape']) {
      dialog.open(intent)
      assert.equal(dialog.state.checked, false, dismissal)
      assert.equal(dialog.canConfirm, false)
      dialog.confirm()
      assert.equal(calls.length, 0)
      dialog.check(true)
      assert.equal(dialog.canConfirm, true)
      dialog.cancel()
      assert.equal(dialog.state, null)
      dialog.confirm()
      assert.equal(calls.length, 0, dismissal)
    }

    dialog.open(intent)
    assert.deepEqual(dialog.state, {intent, checked: false})
    assert.equal(calls.length, 0)
    dialog.check(true)
    dialog.confirm()
    dialog.confirm()
    await Promise.all(replies)
    assert.equal(dialog.state, null)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, '/api/teleop/' + endpoint)
    assert.equal(calls[0].method, 'POST')
    assert.equal(calls[0].headers['X-YAM-Token'], 'control-window')
    assert.deepEqual(JSON.parse(calls[0].body), payload)
  })
}

for (const status of [remote, local]) {
  test(status.runtime + ' fixture selects setup and pull controls, and collapses only while running', async () => {
    const {api, authority, calls} = mockApi(status)
    authority.control = false
    assert.deepEqual(await api.status(), status)
    assert.deepEqual(await api.setupChecks(), setup)
    assert.deepEqual(calls.map(call => call.url), ['/api/teleop/status', '/api/teleop/setup-checks'])
    assert.ok(calls.every(call => call.headers === undefined))
    assert.deepEqual(runtimeSetup(status), status.runtime === 'remote'
      ? {link: 'ethernet', forwarding: 'tunnels', pullDataset: true}
      : {link: 'can', forwarding: 'adb', pullDataset: false})
    assert.equal(defaultExpanded(), true)
    assert.equal(defaultExpanded({...status, session: {...status.session, alive: false}}), true)
    assert.equal(defaultExpanded(status), false)
    assert.equal(previewActive(status), false)
    assert.equal(previewActive({...status, mode: 'preview'}), true)
    assert.equal(previewActive({...status, preview_running: true}), true)
  })
}

test('POST endpoints gate every request on current control ownership and token', async () => {
  const {api, authority, calls} = mockApi()
  const requests = [
    [() => api.command({cmd: 'pause'}), 'command', {cmd: 'pause'}],
    [() => api.startSession('task'), 'start-session', {task: 'task'}],
    [() => api.stop(), 'stop', {}],
    [() => api.exitVr(), 'exit-vr', {}],
    ...['adb_reverse', 'open_headset_page', 'turn_start', 'turn_stop'].map(action =>
      [() => api.setupAction(action), 'setup-action', {action}]),
    [() => api.pullDataset(datasetName(remote.host.dataset_root)), 'pull-dataset', {name: '20261220-221500'}],
  ]
  authority.control = false
  for (const [request] of requests) assert.equal((await request()).ok, false)
  authority.control = true
  authority.token = ''
  assert.equal((await api.stop()).ok, false)
  assert.equal(calls.length, 0)

  authority.token = 'new-token'
  for (const [request] of requests) await request()
  assert.deepEqual(calls.map(call => [
    call.url, call.method, call.headers['X-YAM-Token'], JSON.parse(call.body),
  ]), requests.map(([, endpoint, body]) => ['/api/teleop/' + endpoint, 'POST', 'new-token', body]))
})

test('a structured host rejection survives HTTP 502', async () => {
  const reason = {accepted: false, reason: 'link_down', seq: null}
  const api = teleopApi(() => ({control: true, token: 'token'}), async () =>
    new Response(JSON.stringify(reason), {status: 502}))
  assert.deepEqual(await api.command({cmd: 'resume'}), reason)
})

test('link loss uses advancing monotonic age, even when a status poll never returns', async () => {
  for (const status of [remote, local]) {
    const sample = {status, receivedAt: 1000}
    assert.equal(hostStatusAge(sample, 1200), 0.32)
    assert.equal(linkLost(sample, 2380, 1000), false)
    assert.equal(linkLost(sample, 2381, 1000), true)
    const unavailable = {...status, host: null, link: {...status.link, host_status_age_s: null}}
    assert.equal(linkLost({status: unavailable, receivedAt: 2501}, 2501, 1000), true)
    assert.equal(linkLost({status: {...unavailable, session: {...status.session, alive: false}}, receivedAt: 1000}, 2600, 1000), false)
  }

  const {api, calls} = mockApi()
  const dialog = createConfirmation(intent => sendConfirmed(api, intent))
  dialog.open({kind: 'stop'})
  dialog.check(true)
  dialog.confirm()
  assert.equal(calls[0].url, '/api/teleop/stop')
})

test('status polling recovers after failure and aborts when the page leaves', async () => {
  let reads = 0
  let lastSignal
  const updates = []
  await new Promise(resolve => {
    const stop = poll(async signal => {
      lastSignal = signal
      if (++reads === 1) throw Error('offline')
      return local
    }, value => {
      updates.push(value)
      if (value === local) { stop(); resolve() }
    }, 0)
  })
  assert.deepEqual(updates, [null, local])
  assert.equal(lastSignal.aborted, true)
})

class FakeSocket {
  readyState = 0
  sent = []
  send(message) { this.sent.push(JSON.parse(message)) }
  open() {
    this.readyState = 1
    this.onopen()
  }
  receive(message) { return this.onmessage({data: JSON.stringify(message)}) }
  close() {
    this.readyState = 3
    this.onclose?.()
  }
}
class FakePeer extends EventTarget {
  iceGatheringState = 'gathering'
  async setRemoteDescription(description) { this.remoteDescription = description }
  async createAnswer() { return {type: 'answer', sdp: 'initial answer'} }
  async setLocalDescription(description) { this.localDescription = description }
  gather() {
    this.iceGatheringState = 'complete'
    this.localDescription = {type: 'answer', sdp: 'answer with gathered ICE'}
    this.dispatchEvent(new Event('icegatheringstatechange'))
  }
  close() { this.closed = true }
}

test('relay negotiates non-trickle receive-only video and sends only the three allowed message types', async () => {
  const socket = new FakeSocket()
  const peer = new FakePeer()
  const streams = []
  const engagement = []
  const cameras = []
  const client = connectRelay(cameraIds, {
    state() {}, stream: (...args) => streams.push(args), engaged: state => engagement.push(state),
    cameras: ids => cameras.push(ids),
  }, url => {
    assert.equal(url, 'ws://127.0.0.1:8443/ws')
    return socket
  }, config => {
    assert.deepEqual(config, {iceServers: []})
    return peer
  })

  try {
    assert.deepEqual(socket.sent, [])
    socket.open()
    assert.deepEqual(socket.sent, [{type: 'webrtc_request', enabled_cameras: ['top', 'left_wrist', 'right_wrist']}])
    const advertised = cameraIds.map(id => ({id, label: id}))
    await socket.receive({type: 'camera_list', cameras: advertised})
    for (const type of ['xr_frame', 'config_update', 'haptic_calibrate', 'ice_candidate', 'request_settings']) {
      await socket.receive({type})
    }
    await socket.onmessage({data: 'invalid JSON'})
    await socket.receive({type: 'ik_state', engaged: true})
    assert.deepEqual(engagement, [true])
    assert.deepEqual(cameras, [cameraIds])
    assert.equal(socket.sent.length, 1)

    const answering = socket.receive({type: 'webrtc_offer', sdp: 'relay offer', sdp_type: 'offer', cameras: advertised})
    await new Promise(resolve => setImmediate(resolve))
    peer.dispatchEvent(new Event('icecandidate'))
    assert.equal(socket.sent.length, 1)
    assert.deepEqual(peer.remoteDescription, {type: 'offer', sdp: 'relay offer'})
    const stream = {id: 'left_wrist'}
    peer.ontrack({streams: [{id: 'unrelated'}]})
    peer.ontrack({streams: [stream]})
    peer.gather()
    await answering
    client.toggle('top', false)
    client.toggle('top', false)
    assert.deepEqual(streams, [['left_wrist', stream]])
    assert.deepEqual(socket.sent.slice(1), [
      {type: 'webrtc_answer', sdp: 'answer with gathered ICE', sdp_type: 'answer'},
      {type: 'camera_toggle', camera_id: 'top', enabled: false},
    ])
  } finally {
    client.close()
  }
  assert.equal(peer.closed, true)
  assert.equal(socket.readyState, 3)
})

test('reconnecting with all cameras off overrides the relay empty-list default', async () => {
  const socket = new FakeSocket()
  const peer = new FakePeer()
  peer.iceGatheringState = 'complete'
  const client = connectRelay([], {state() {}, stream() {}, engaged() {}, cameras() {}}, url => { assert.equal(url, 'ws://127.0.0.1:18443/ws'); return socket }, () => peer, 18443)
  try {
    socket.open()
    await socket.receive({type: 'webrtc_offer', sdp: 'relay offer', sdp_type: 'offer'})
    assert.deepEqual(socket.sent[0], {type: 'webrtc_request', enabled_cameras: []})
    assert.deepEqual(socket.sent.slice(2), cameraIds.map(camera_id => ({type: 'camera_toggle', camera_id, enabled: false})))
  } finally {
    client.close()
  }
})
