# Run with isolated yam_teach and yam_stream definitions, without hardware.
from types import SimpleNamespace
from i2rt.motor_drivers.dm_driver import DMChainCanInterface
from i2rt.robots.utils import JointMapper

test_sock = socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
test_sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
test_sock.bind('\0yam-sync-test-'+str(os.getpid()))
threading.Thread(target=receive_joints,args=(test_sock,),daemon=True).start()
done = threading.Event()
chains=[]
for k,dev in enumerate(('can0','can1')):
    chain=SimpleNamespace(state_lock=threading.Lock(),state=object(),
        absolute_positions=np.asarray([.5+k]*7),motor_offset=np.zeros(7),motor_direction=np.ones(7))
    chain._joint_position_real_to_sim=DMChainCanInterface._joint_position_real_to_sim.__get__(chain)
    chains.append(chain)
    robot=SimpleNamespace(motor_chain=chain,remapper=JointMapper({6:(0,1)},7))
    threading.Thread(target=publish,args=(robot,dev,done),daemon=True).start()
for i in range(100):
    for chain in chains:
        with chain.state_lock:
            chain.state=object()
    time.sleep(.002)
done.set()
time.sleep(.01)
for k,s in enumerate(serials[1:]):
    rows=history[s]
    assert len(rows)>30 and rows[-1][-1][0]==.5+k, len(rows)
    mid=rows[len(rows)//2][2]
    frame=SimpleNamespace(get_timestamp=lambda:(time.time_ns()-time.monotonic_ns()+mid)/1e6,
        get_frame_timestamp_domain=lambda:rs.timestamp_domain.global_time,
        supports_frame_metadata=lambda field:False)
    obs=timing(frame,frame,s,100)
    assert 'bracket' in obs, obs
    print(s, 'PASS matched stationary interval', obs['bracket'][1][1]-obs['bracket'][0][2])
    for row in list(rows)[:len(rows)//2]:
        row[3][0]+=.1
    assert timing(frame,frame,s,100)['issue']=='moving'
    rows.clear()
    assert timing(frame,frame,s,100)['issue']=='joints'
print('PASS moving and missing rejected')

# 250 Hz observations span two periods; outer span 21 ms, inner gap 5 ms.
image = 1_000_000_000
def observation(ms):
    return (1, image+(ms-8)*1000000, image+ms*1000000, [0.]*7)
rows = deque(observation(t) for t in range(-98,10,4))
rows.append(observation(11))
def check(rows):
    return pair_joints(dict(image_ns=image), rows)
sample = check(rows)
assert sample['span_ms']==21 and sample['pair_ms']==5 and 'bracket' in sample, sample
assert check(deque())['issue']=='joints'
assert check(deque([observation(-30)]))['issue']=='stale'
assert check(deque([observation(-2), observation(31)]))['issue']=='gap'
assert check(deque([observation(-2), observation(11)]))['issue']=='history'
rows.pop()
assert check(rows)['issue']=='late'
threading.Timer(.003, rows.append, args=(observation(11),)).start()
assert 'bracket' in check(rows)
print('PASS timing bounds, missing, stale, delayed feedback')
