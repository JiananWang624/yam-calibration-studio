"""On-site launch gate for the installed I2RT Viser interface. No automatic motor start."""
from functools import partial
import os
from pathlib import Path
import signal
import threading
import time
import traceback
import viser
import websockets.asyncio.server as ws
from i2rt.robots.get_robot import get_yam_robot
from i2rt.robots.utils import ArmType, GripperType
from i2rt.utils.viser_control_interface import ViserControlInterface

IDLE_OFF_S = 10    # motors off: exit 10 s after the last page closes
IDLE_LIVE_S = 30   # arm live: exit (motors off, arm goes limp) 30 s after the last page closes
FIRST_PAGE_S = 120 # no page ever connected


def check_bus():
    bus = Path('/sys/class/net/can0')
    if (bus/'device/../serial').read_text().strip() != '2080378445465006':
        raise RuntimeError('can0 USB identity mismatch')
    if not int((bus/'flags').read_text(), 16) & 1:
        raise RuntimeError('can0 is down')
    for name in ('all', 'eff', 'err', 'fil', 'inv', 'sff'):
        for line in Path('/proc/net/can/rcvlist_'+name).read_text().splitlines():
            if line.split()[:1] in (['can0'], ['any']):
                raise RuntimeError('CAN busy: close the other controller first')


def main():
    check_bus()
    ws.serve = partial(ws.serve, origins=['http://localhost:8080','http://127.0.0.1:8080'])
    server = viser.ViserServer(host='127.0.0.1', port=18080, label='YAM | Left can0')
    if server.get_port() != 18080:
        raise RuntimeError('Port already in use')
    ready = threading.Event()
    quit_requested = threading.Event()
    with server.gui.add_folder('YAM · Left / 左臂 can0'):
        note = server.gui.add_markdown('**待连接 · Motors off**\n\n启动会使能左臂重力补偿，夹爪可能自动开合。右臂不启动。保持工作区清空。\n\n关闭网页 10 s 后自动退出并释放 can0。')
        start = server.gui.add_button('启动左臂 / Start left arm', color='blue')
        parked = server.gui.add_checkbox('已放稳，允许卸力 / Arm supported', False)
        stop = server.gui.add_button('结束并卸力 / Stop & exit', disabled=True, color='red')

    @start.on_click
    def begin(event):
        if not ready.is_set() and not quit_requested.is_set():
            start.disabled = True
            note.content = '**正在连接左臂… / Starting**'
            ready.set()

    @parked.on_update
    def confirm(event):
        stop.disabled = not parked.value

    @stop.on_click
    def finish(event):
        if parked.value and not stop.disabled:
            stop.disabled = True
            quit_requested.set()
            if ready.is_set():
                os.kill(os.getpid(), signal.SIGINT)

    def idle_exit():
        """Free can0 when no browser page is open: closing the page (or losing the tunnel) ends the session."""
        began = seen = time.monotonic()
        while not quit_requested.is_set():
            time.sleep(1)
            now = time.monotonic()
            if server.get_clients():
                seen = now
                continue
            never = seen == began  # no page has connected yet: allow time for the browser to open
            limit = IDLE_LIVE_S if ready.is_set() else (FIRST_PAGE_S if never else IDLE_OFF_S)
            if now-seen > limit:
                print('YAM_VISER_IDLE_EXIT', 'live' if ready.is_set() else 'motors off', flush=True)
                quit_requested.set()
                if ready.is_set():
                    os.kill(os.getpid(), signal.SIGINT)
                return
    threading.Thread(target=idle_exit, daemon=True).start()

    print('YAM_VISER_READY',flush=True)
    while not ready.wait(.1):
        if quit_requested.is_set():
            server.stop()
            return
    if quit_requested.is_set():
        server.stop()
        return
    robot = None
    try:
        check_bus()
        parked.value = False
        stop.disabled = True
        robot = get_yam_robot(channel='can0', arm_type=ArmType.YAM,
                              gripper_type=GripperType.LINEAR_4310, sim=False,
                              use_coulomb_friction=False)
        iface = ViserControlInterface.from_robot(robot, ee_site='grasp_site', dt=.02, port=18080)
        # Reuse the gate's loopback server. Leave the vendor callbacks and safety gate intact.
        viser.ViserServer = lambda *,port: server
        for client in server.get_clients().values():
            client.camera.position = (.55,.55,.45)
            client.camera.look_at = (0.,0.,.2)
        note.content = '**左臂已连接 · Live**\n\n核对姿态 → Alignment Confirmed → Enable Robot → Joint sliders。\n\n**关闭网页 30 s 后自动卸力退出并释放 can0，请先把左臂放回折叠位。** / Closing this page exits after 30 s and the arm goes limp: fold it first.'
        iface.run()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        traceback.print_exc()
        note.content = '**启动或运行失败 / Fault**\n\n'+str(exc)[:220]
        if robot is None:
            quit_requested.wait(45)
        raise
    finally:
        if robot is not None:
            robot.close()
        server.stop()


if __name__ == '__main__':
    main()

