"""Loopback server with a Windows tray or a Linux foreground session."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import NamedTemporaryFile
import threading
import time
import traceback
import urllib.request
import webbrowser

WINDOWS = sys.platform == 'win32'
if WINDOWS:
    HOME = Path(os.environ['LOCALAPPDATA'])/'YAM'
else:
    from studio.linux import STATE_HOME as HOME

if sys.stdout is None:
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    sys.stdout = sys.stderr = (HOME/'studio.log').open('a',encoding='utf8',buffering=1)


def icon_image():
    from PIL import Image, ImageDraw
    img=Image.new('RGBA',(128,128))
    pen=ImageDraw.Draw(img)
    pen.rounded_rectangle((2,2,126,126),radius=28,fill='#0c1b26')
    for x in (32,96):
        pen.line([(x,34),(64,67),(64,98)],fill='#5ce1c5',width=13)
        pen.ellipse((x-11,23,x+11,45),fill='#5ce1c5')
    pen.ellipse((54,57,74,77),fill='#e8faff')
    return img


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--teleop-page', action='store_true', help='Open the Teleop workspace directly')
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--headless',action='store_true')
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--teleop-local', action='store_true',
                        help='Run KARMA on this robot PC without SSH')
    if not WINDOWS:
        parser.add_argument('--enable-teaching', action='store_true',
                            help='Prompt for the robot sudo password on this terminal')
    args=parser.parse_args()
    if not WINDOWS and args.enable_teaching and (args.demo or not sys.stdin.isatty()):
        parser.error('--enable-teaching requires a terminal and real-station mode')
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    port=8767 if args.demo else 18768 if args.teleop_local and args.teleop_page and os.getenv("YAM_SSH_PAGE") == "1" else 8768 if args.teleop_page else 8766
    fragment='#teleop' if args.teleop_page else ''
    base=f'http://127.0.0.1:{port}'
    state=HOME/f'studio-{port}.json'
    sock=socket.socket()
    option = socket.SO_EXCLUSIVEADDRUSE if WINDOWS else socket.SO_REUSEADDR
    sock.setsockopt(socket.SOL_SOCKET,option,1)
    try:
        sock.bind(('127.0.0.1',port))
        sock.listen()
    except OSError:
        sock.close()
        for _ in range(40):
            try:
                with urllib.request.urlopen(base+'/health',timeout=.4) as reply:
                    if reply.read(60)==b'YAM Studio':
                        if not WINDOWS and args.enable_teaching:
                            parser.error('Stop the running Studio before enabling teaching.')
                        key=json.loads(state.read_text())['key']
                        if WINDOWS or not args.headless:
                            webbrowser.open(base+'/open?key='+key+fragment)
                        return
            except (OSError,ValueError,KeyError):
                pass
            time.sleep(.25)
        raise RuntimeError(f'本机端口 {port} 被占用，请检查正在运行的 YAM Studio。')

    import uvicorn
    from studio.server import ROOT, Studio, create_app, launch
    if not (ROOT/'studio/frontend/dist/index.html').is_file():
        setup = 'studio/setup.ps1' if WINDOWS else 'studio/setup.sh'
        raise RuntimeError(f'缺少前端构建，请先运行 {setup}')
    cleanup = None
    config = None
    if args.demo and not WINDOWS:
        from tests.fake_karma import demo_config
        config, cleanup = demo_config(ROOT/'demo-datasets')
    elif args.teleop_local and not args.demo:
        from studio.teleop import Config
        config = Config(runtime='local')
    owner=Studio(args.demo, teleop_config=config)
    owner.devices.local_station = bool(args.teleop_local and not args.demo and not WINDOWS)
    if not WINDOWS and args.enable_teaching:
        from getpass import getpass
        password = getpass('Robot sudo password: ')
        if not password or '\r' in password or '\n' in password:
            parser.error('Enter a nonempty robot sudo password')
        owner.devices.teach_password = password.encode()
        del password
    app=create_app(owner,port,not args.offline)
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,
                                        proxy_headers=False,log_level='warning',ws='websockets-sansio',
                                        timeout_graceful_shutdown=4))
    def display(*_):
        if not webbrowser.open(base+'/open?key='+owner.key+fragment) and not WINDOWS:
            print('Could not open a browser. Rerun the launcher from a desktop session.', file=sys.stderr)

    def display_when_ready():
        while not server.started and not server.should_exit:
            time.sleep(.1)
        if server.started:
            display()

    tray=None
    if not WINDOWS:
        def finish():
            try:
                if owner.close():
                    server.should_exit=True
                else:
                    print('End teaching and wait for device operations before exiting Studio.', file=sys.stderr)
            except Exception as error:
                print(f'Unable to close Studio: {error}', file=sys.stderr)

        # Keep the console heartbeat alive until the same close checks as the Windows tray pass.
        def stop_foreground(signum, frame):
            launch(finish)

        server.handle_exit = stop_foreground
        if not args.headless:
            launch(display_when_ready)
        print(f'YAM Studio running at {base}. Press Ctrl+C to exit.', flush=True)
    elif not args.headless:
        import pystray
        def finish(icon,*_):
            try:
                if not owner.close():
                    icon.notify('请在工作台结束示教并等待设备操作完成。')
                    return
                server.should_exit=True
                icon.visible=False
            except Exception as e:
                icon.notify(str(e)[:160])
        name='YAM Studio'+(' · 演示' if args.demo else '')
        tray=pystray.Icon('yam'+str(port),icon_image(),name,pystray.Menu(
            pystray.MenuItem('打开工作台',display,default=True),
            pystray.MenuItem('退出工作台',finish)))
        def setup(icon):
            icon.visible=True
            display_when_ready()
        def notify(info):
            title=name+' · '+{'off':'示教关闭','starting':'启动中','running':'双臂补偿运行中',
                            'stopping':'退出中','fault':'请检查设备'}[info['teach']]
            if tray.title!=title:
                tray.title=title
            if not owner.clients and info['teach']!='off':
                if not notify.warned:
                    tray.notify('示教仍由后台管理，请双击托盘查看双臂状态。')
                    notify.warned=True
            else:
                notify.warned=False
        notify.warned=False
        owner.notify=notify
        # Win32 pystray.run_detached creates a non-daemon thread which can
        # outlive a fully closed server. Only the server owns app lifetime.
        threading.Thread(target=tray.run,kwargs={'setup':setup},daemon=True).start()
    state_data = json.dumps(dict(pid=os.getpid(),key=owner.key))
    if WINDOWS:
        state.write_text(state_data)
    else:
        with NamedTemporaryFile(mode='w',dir=HOME,delete=False) as pending:
            pending.write(state_data)
        Path(pending.name).replace(state)
    try:
        server.run(sockets=[sock])
    finally:
        server.should_exit=True
        if cleanup:
            cleanup()
        if tray:
            tray.stop()
        if state.exists() and json.loads(state.read_text()).get('pid')==os.getpid():
            state.unlink(missing_ok=True)


if __name__=='__main__':
    if not WINDOWS:
        main()
    else:
        try:
            main()
        except Exception as e:
            traceback.print_exc()
            if '--headless' in sys.argv:
                raise
            ctypes.windll.user32.MessageBoxW(None, str(e)+'\n'+str(HOME/'studio.log'),'YAM Studio',16)
