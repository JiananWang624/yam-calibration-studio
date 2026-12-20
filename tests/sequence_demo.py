"""Opt-in full sequence, isolated synthetic cameras and simulated motors only.
Run from the repository root: python -B -m tests.sequence_demo
"""
from studio.server import Studio
from calibration import yam_preview as view
import tempfile,time,json,sys
with tempfile.TemporaryDirectory() as tmp:
 s=Studio(True,tmp)
 if len(sys.argv)>1:
  s.sequence.configure({'profile':sys.argv[1]},False)
 d=s.devices
 s.token='test'
 d.connect();d.video(True);d.start();d.wrist('both',True,True)
 try:
  for _ in range(100):
   if d.state()['camera']=='running':break
   time.sleep(.05)
  s.clients['test']=time.monotonic()
  print(s.execute('sequence',dict(confirmed=True,speed=20,template=s.sequence.digest),'test'))
  seq=s.sequence
  last=-1
  resumed=False
  while seq.active or (seq.phase=='paused' and not resumed and seq.index==1):
   if seq.index==1 and not resumed:
    s.execute('halt',{},'test')
    while seq.active or d.motion.side:time.sleep(.02)
    assert seq.phase=='paused'
    s.clients['test']=time.monotonic()
    s.execute('continue',dict(confirmed=True,speed=20,template=seq.digest),'test')
    resumed=True
    print('pause and resume PASS')
   s.clients['test']=time.monotonic()
   if last!=seq.index:print(seq.index,seq.phase,flush=True);last=seq.index
   time.sleep(.1)
  print(seq.state(),s.library.state()['counts'],list(s.logs)[-4:])
  print([(k,v[0]['board'].get('corners'),v[0]['board'].get('rms_px'),v[0]['sync'].get('issue')) for k,v in view.latest.items()])
  assert seq.phase=='done'
  print(json.loads(s.library.export('json'))['holdout'])
 finally:
  d.end();d.video(False)
