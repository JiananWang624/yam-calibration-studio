"""Loopback-only Studio API. Page lifetime and hardware lifetime are independent."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import secrets
import re
import threading
import time

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from studio.teleop import Teleop, Config
from studio.devices import Devices, ROOT, SERIAL, view, launch
from studio.datasets import Library
from studio import intrinsics
from studio.auto_calibration import Sequence
from studio.planner import TEMPLATE
from studio.profiles import Profiles, DEFAULT, BUILTINS


def runtime_files():
    paths=[ROOT/'studio/frontend/dist/index.html',ROOT/'scripts/teach-console.py',
           ROOT/'scripts/remote/yam_teach.py',ROOT/'scripts/remote/yam_stream.py',
           ROOT/'config/station.json',ROOT/'config/camera_intrinsics.json',*(TEMPLATE.with_name(k+'.json') for k in BUILTINS)]
    for group in ('studio','calibration'):
        paths.extend(sorted((ROOT/group).glob('*.py')))
    return {p:p.stat().st_mtime_ns if p.is_file() else None for p in paths}


class Studio:
    def __init__(self, demo=False, root=None, teleop_config=None):
        self.loaded=runtime_files()
        self.stale=False
        index=ROOT/'studio/frontend/dist/index.html'
        bundle=re.search(r'assets/(index-[\w-]+\.js)',index.read_text(encoding='utf8')) if index.exists() else None
        self.bundle=bundle[1] if bundle else ''
        self.logs = deque(maxlen=60)
        self.devices = Devices(self.log, demo)
        self.library = Library(root or ROOT/('demo-datasets' if demo else 'datasets'))
        self.token = ''
        self.auto_owner = ''
        self.key = secrets.token_urlsafe(32)
        self.busy = ''
        self.gate = threading.Lock()
        self.lifecycle = threading.Lock()
        self.closed = threading.Event()
        self.clients = {}
        self.notify = None
        self.profiles = Profiles(self.library.root/'profiles' if root else TEMPLATE.parent/'local')
        self.sequence = Sequence(self)
        self.teleop = None
        if not demo or teleop_config is not None:
            self.teleop = Teleop(self, teleop_config or Config())
            self.devices.require_teleop_idle = self.teleop.require_idle

    def log(self, msg):
        self.logs.append(time.strftime('%H:%M:%S')+'  '+str(msg)[:500])

    def claim(self,token):
        if not self.gate.acquire(False):
            return '设备操作进行中，请稍后接管'
        try:
            if token not in self.clients or self.closed.is_set():
                return '页面已断开，请重新连接'
            if self.sequence.active or self.devices.motion.side or self.devices.teach in ('starting','stopping'):
                return '请等待运动暂停或示教切换完成'
            if token!=self.token:
                self.pause()
                self.token=token
                self.log('控制权已转交，未改变电机状态')
            return ''
        finally:
            self.gate.release()

    def pause(self):
        if self.library.state()['auto']:
            self.log(self.library.action('auto',dict(enabled=False)))

    def sample_tick(self):
        if not self.library.state()['auto']:
            return
        if (not self.token or self.auto_owner != self.token or
                self.devices.camera!='running' or not self.devices.feedback_ready()):
            self.pause()
            self.log('控制页面或设备反馈改变，已暂停自动采集')
        else:
            self.library.tick()

    def tick(self):
        while not self.closed.wait(.4):
            try:
                if not self.stale and self.loaded!=runtime_files():
                    self.stale=True
                    self.log('Studio update detected. End teaching, exit the tray app and reopen.')
                state = self.devices.state()
                self.sample_tick()
                if self.notify:
                    self.notify(state)
            except Exception as e:
                self.log('状态检查异常 '+str(e))

    def watch_link(self):
        while not self.closed.wait(15):
            if self.gate.acquire(False):
                try:
                    if self.devices.camera!='running':
                        self.devices.ping()
                finally:
                    self.gate.release()

    def invoke(self, name, data, token):
        d = self.devices
        enabled = data.get('enabled')
        if self.stale and (name in ('move','home','sequence','continue','new','resume','solve','capture','saveProfile')
                           or (name in ('auto','teach','camera') and enabled)):
            raise ValueError('Studio update detected. End teaching, exit the tray app and reopen.')
        if name in ('halt','abort'):
            if self.sequence.active or self.sequence.phase=='paused':
                self.sequence.cancel(name=='abort')
                return 'Sequence interrupted'
            return d.motion.halt()
        if self.sequence.active:
            if name=='teach' and enabled is False and data.get('confirmed') is True:
                self.sequence.cancel(True)
            else:
                raise ValueError('Pause the sequence first')
        if name=='home':
            # Both arms back to the hold pose recorded when the task started; allowed when
            # idle, paused, stopped or done. Continue re-validates the route afterwards.
            if self.library.state()['auto']:
                raise ValueError('请先暂停自动采集')
            if d.motion.side:
                raise ValueError('请先暂停运动')
            if self.sequence.phase=='paused':
                self.sequence.attempt=None
            return self.sequence.go_home(token)
        if name in ('sequence','continue'):
            if not d.demo:
                intrinsics.require_match()
            return self.sequence.start(data,token,name=='continue')
        if self.sequence.phase=='paused':
            if name=='teach' and enabled is False and data.get('confirmed') is True:
                self.sequence.cancel(True)
            elif name!='move':
                raise ValueError('End the paused sequence first')
        if name=='move':
            if self.library.state()['auto']:
                raise ValueError('请先暂停自动采集')
            if self.sequence.phase=='paused':
                # Cooling or repositioning break. Continue re-validates the remaining
                # route from the new pose; the interrupted step's start no longer applies.
                self.sequence.attempt=None
            return d.motion.start(data,lambda: self.token==token and not self.closed.is_set()
                                  and time.monotonic()-self.clients.get(token,0)<1.)
        if d.motion.side:
            if name=='teach' and enabled is False and data.get('confirmed') is True:
                d.motion.halt()
            else:
                raise ValueError('请先暂停运动')
        if name=='syncIntrinsics':
            return intrinsics.sync(self,data)
        if name in ('profile','saveProfile'):
            return self.sequence.configure(data, name=='saveProfile')
        if name in ('teach','camera','auto') and type(enabled) is not bool:
            raise ValueError('未指定目标状态')
        if name=='connect':
            return d.connect()
        if name=='disconnect':
            if d.teach!='off':
                raise ValueError('示教未退出，不能断开网络')
            self.pause()
            return d.disconnect()
        if name=='camera':
            if not enabled:
                self.pause()
            return d.video(enabled)
        if name=='check':
            if not d.connected:
                raise ValueError('请先连接设备')
            return d.check()
        if name=='teach':
            if data.get('confirmed') is not True:
                raise ValueError('需要现场确认')
            if enabled:
                return d.start(authorized=lambda: token==self.token and not self.closed.is_set())
            self.pause()
            return d.end()
        if name in ('wrist','pose'):
            if type(data.get('hold')) is not bool or data.get('side') not in ('both','left','right'):
                raise ValueError('无效的末轴请求')
            return d.wrist(data['side'],data['hold'],full=name=='pose')
        if name=='capture' or (name=='auto' and enabled):
            if d.camera!='running' or not d.feedback_ready():
                raise ValueError('请先启动相机和双臂补偿并等待反馈')
            if not d.demo:
                intrinsics.require_match()
            if name=='auto':
                self.auto_owner=token
        return self.library.action(name,data)

    def execute(self,name,data,token):
        # A long, read-only solve/resume must not monopolize the confirmed arm exit.
        # Hold lifecycle across admission and the priority exit, never across disk work.
        if not self.lifecycle.acquire(False):
            raise ValueError('另一项操作进行中，请稍后再试')
        try:
            if self.closed.is_set() or not self.token or token!=self.token:
                raise ValueError('当前页面无控制权')
            if name in ('halt','abort'):
                return self.invoke(name,data,token)
            if (name=='teach' and data.get('enabled') is False and
                    self.busy in ('solve','resume','profile','saveProfile') and not self.library.state()['auto']):
                result=self.invoke(name,data,token)
                self.log(result)
                return result
            if not self.gate.acquire(False):
                raise ValueError('另一项操作进行中，请稍后再试')
            self.busy=name
        finally:
            self.lifecycle.release()
        try:
            result=self.invoke(name,data,token)
            self.log(result)
            return result
        finally:
            self.busy=''
            self.gate.release()

    def startup(self):
        if not self.gate.acquire(False):
            return
        try:
            self.busy='connect'
            self.log(self.devices.connect())
            self.busy='camera'
            self.log(self.devices.video(True))
        except Exception as exc:
            self.log(str(exc))
        finally:
            self.busy=''
            self.gate.release()

    def close(self):
        if not self.gate.acquire(False):
            return False
        try:
            if self.sequence.active or self.devices.teach!='off' or self.devices.arm_proc:
                return False
            self.pause()
            self.devices.video(False)
            if self.devices.owns_link:
                self.devices.disconnect()
            self.closed.set()
            return True
        finally:
            self.gate.release()


def create_app(studio, port, auto_start=True):
    host = f'127.0.0.1:{port}'
    origin = 'http://'+host
    cookie = 'yam_'+str(port)

    @asynccontextmanager
    async def lifespan(app):
        launch(studio.tick)
        launch(studio.watch_link)
        if auto_start:
            launch(studio.startup)
        try:
            yield
        finally:
            studio.closed.set()
            if studio.teleop:
                await asyncio.to_thread(studio.teleop.close)

    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)

    relay = ''
    if studio.teleop:
        app.include_router(studio.teleop.router)
        relay = f' ws://127.0.0.1:{studio.teleop.cfg.relay_port}'

    @app.middleware('http')
    async def secure(request:Request, call_next):
        if request.headers.get('host')!=host:
            return PlainTextResponse('Invalid host',403)
        if request.url.path=='/health':
            return PlainTextResponse('YAM Studio')
        if request.url.path=='/open' and request.query_params.get('key')==studio.key:
            response=RedirectResponse('/',303)
            response.set_cookie(cookie,studio.key,httponly=True,samesite='strict')
        elif request.cookies.get(cookie)!=studio.key:
            return PlainTextResponse('请双击 YAM Studio 启动或重新打开工作台。',403)
        elif request.method!='GET' and (request.headers.get('origin')!=origin or
                not studio.token or request.headers.get('x-yam-token')!=studio.token):
            if request.url.path.startswith('/api/teleop/'):
                return JSONResponse(dict(ok=False, message='read-only window'), status_code=403)
            return PlainTextResponse('Read only',403)
        else:
            response=await call_next(request)
        response.headers.update({'Cache-Control':'no-store','X-Frame-Options':'DENY',
            'Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
            'Content-Security-Policy':f"default-src 'self'; connect-src 'self' ws://{host}{relay}; media-src 'self' blob:; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})
        return response

    @app.websocket('/ws')
    async def stream(ws:WebSocket):
        if ws.headers.get('host')!=host or ws.headers.get('origin')!=origin or ws.cookies.get(cookie)!=studio.key:
            await ws.close(code=1008)
            return
        await ws.accept()
        token=secrets.token_urlsafe(24)
        studio.clients[token]=0.
        notice=''
        async def visibility():
            nonlocal notice
            try:
                while True:
                    msg=await ws.receive_text()
                    if msg=='claim':
                        notice=await asyncio.to_thread(studio.claim,token)
                        continue
                    studio.clients[token]=time.monotonic() if msg=='visible' else 0.
                    if msg!='visible' and token==studio.token and studio.sequence.active:
                        studio.sequence.stop.set()
                    if msg!='visible' and token==studio.token and studio.devices.motion.side:
                        studio.devices.motion.cancel.set()
            except WebSocketDisconnect:
                studio.clients[token]=0.
        reader=asyncio.create_task(visibility())
        if not studio.token:
            studio.token=token
        try:
            while not reader.done() and not studio.closed.is_set():
                owner=studio.token==token
                await ws.send_json(dict(**studio.devices.state(),control=owner,token=token if owner else '',
                    canClaim=True,claimNotice=notice if not owner else '',
                    bundle=studio.bundle,staleBackend=studio.stale,sequence=studio.sequence.state(),busy=studio.busy,logs=list(studio.logs),data=studio.library.state()))
                await asyncio.sleep(.05 if studio.devices.motion.side else .10 if studio.devices.teach=="running" else .35)
        except (WebSocketDisconnect,RuntimeError,OSError):
            pass
        finally:
            reader.cancel()
            studio.clients.pop(token,None)
            if studio.token==token:
                studio.token=next(iter(studio.clients),'')

    @app.post('/api/{name}')
    def action(name:str, payload:dict, request:Request):
        try:
            return dict(message=studio.execute(name,payload,request.headers['x-yam-token']))
        except Exception as e:
            studio.log(str(e))
            raise HTTPException(409,str(e)) from e

    @app.get('/usage/{task}')
    def usage(task:str):
        if not any(row['id']==task for row in studio.library.state()['datasets']):
            raise HTTPException(404,'Task not found')
        folder=studio.library._folder(task)
        return dict(bytes=sum(f.stat().st_size for f in folder.rglob('*') if f.is_file() and not f.is_symlink()))

    @app.get('/intrinsics')
    def camera_intrinsics():
        return intrinsics.inspect(studio)

    @app.get('/profiles')
    def profiles():
        return dict(profiles=studio.profiles.catalog())

    @app.get('/template')
    def template(profile:str=DEFAULT):
        try:
            raw = studio.profiles.path(profile).read_bytes()
        except (ValueError, OSError) as exc:
            raise HTTPException(404,'Profile unavailable') from exc
        return Response(raw,media_type='application/json',
                        headers={'Content-Disposition':f'attachment; filename="{profile}.json"'})

    @app.get('/clearance')
    def clearance(side:str,start:str,end:str):
        from studio.workspace import check_path
        from studio.motion import check_limits
        try:
            angles=[[float(x) for x in values.split(',')] for values in (start,end)]
            check_limits(angles[0],start=True)
            check_limits(angles[1])
            peer=studio.devices.arms.get('right' if side=='left' else 'left')
            if peer and studio.devices.teach=='running':
                from studio.workspace import check_dual
                check_dual(side,*np.radians(angles),peer[1]['q'])
                return dict(ok=True,message='Modeled table, post, overhead envelope and arm checks passed')
            check_path(side,*np.radians(angles))
            return dict(ok=True,message='路径通过桌面和立柱模型检查，未检查其他障碍')
        except Exception as exc:
            return dict(ok=False,message=str(exc))

    @app.get('/frame/{side}')
    def frame(side:str,mode:str='rgb',overlay:int=1):
        item=view.latest.get(SERIAL.get(side))
        if not item or time.monotonic()-item[1]>2:
            raise HTTPException(404,'No fresh frame')
        jpeg=item[2][0 if overlay else 1]
        if mode!='both':
            picture=cv2.imdecode(np.frombuffer(jpeg,np.uint8),cv2.IMREAD_COLOR)
            jpeg=cv2.imencode('.jpg',picture[480:] if mode=='depth' else picture[:480])[1].tobytes()
        return Response(jpeg,media_type='image/jpeg')

    @app.get('/thumb/{sample}')
    def thumbnail(sample:str):
        try:
            return Response(studio.library.thumbnail(sample),media_type='image/jpeg')
        except (ValueError,OSError) as exc:
            raise HTTPException(404,str(exc)) from exc

    @app.get('/export/{fmt}')
    def export(fmt:str):
        try:
            payload=studio.library.export(fmt)
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc
        return Response(payload,media_type='application/octet-stream',
                        headers={'Content-Disposition':f'attachment; filename="yam-candidate.{fmt}"'})

    app.mount('/robot',StaticFiles(directory=ROOT/'config/robot'),name='robot')
    app.mount('/', StaticFiles(directory=ROOT/'studio/frontend/dist',html=True,check_dir=False), name='ui')
    return app
