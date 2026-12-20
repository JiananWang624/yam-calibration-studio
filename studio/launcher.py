"""Windows tray and loopback server. Duplicate launches reopen the existing station."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

HOME = Path(os.environ['LOCALAPPDATA'])/'YAM'
HOME.mkdir(exist_ok=True)
if sys.stdout is None:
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
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--headless',action='store_true')
    parser.add_argument('--offline',action='store_true')
    args=parser.parse_args()
    port=8767 if args.demo else 8766
    base=f'http://127.0.0.1:{port}'
    state=HOME/f'studio-{port}.json'
    sock=socket.socket()
    sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
    try:
        sock.bind(('127.0.0.1',port))
    except OSError:
        sock.close()
        for _ in range(40):
            try:
                with urllib.request.urlopen(base+'/health',timeout=.4) as reply:
                    if reply.read(60)==b'YAM Studio':
                        key=json.loads(state.read_text())['key']
                        webbrowser.open(base+'/open?key='+key)
                        return
            except (OSError,ValueError,KeyError):
                pass
            time.sleep(.25)
        raise RuntimeError(f'本机端口 {port} 被占用，请检查 YAM Studio 托盘。')

    import uvicorn
    from studio.server import ROOT, Studio, create_app, launch
    if not (ROOT/'studio/frontend/dist/index.html').is_file():
        raise RuntimeError('缺少前端构建，请先运行 studio/setup.ps1')
    owner=Studio(args.demo)
    state.write_text(json.dumps(dict(pid=os.getpid(),key=owner.key)))
    app=create_app(owner,port,not args.offline)
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,
                                        proxy_headers=False,log_level='warning',ws='websockets-sansio',
                                        timeout_graceful_shutdown=4))
    def display(*_):
        webbrowser.open(base+'/open?key='+owner.key)
    tray=None
    if not args.headless:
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
            while not server.started and not server.should_exit:
                time.sleep(.1)
            if server.started:
                display()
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
    try:
        server.run(sockets=[sock])
    finally:
        server.should_exit=True
        if tray:
            tray.stop()
        if state.exists() and json.loads(state.read_text()).get('pid')==os.getpid():
            state.unlink(missing_ok=True)


if __name__=='__main__':
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        if '--headless' in sys.argv:
            raise
        ctypes.windll.user32.MessageBoxW(None, str(e)+'\n'+str(HOME/'studio.log'),'YAM Studio',16)
