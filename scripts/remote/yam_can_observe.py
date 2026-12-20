"""Listen to existing SocketCAN traffic only; never enable, send or reset."""
import collections
import datetime
import json
import select
import socket
import struct
import subprocess
import time
from contextlib import ExitStack


def stats():
    return {row['ifname']:row['stats64'] for row in json.loads(subprocess.check_output(
        ['ip','-j','-s','link','show','type','can']))}


def observe(seconds=5):
    result=dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),seconds=seconds,
                host=socket.gethostname(),before=stats(),arms={})
    with ExitStack() as stack:
        readers={}
        for dev in ('can0','can1'):
            s=stack.enter_context(socket.socket(socket.AF_CAN,socket.SOCK_RAW,socket.CAN_RAW))
            s.bind((dev,))
            readers[s]=dev
            result['arms'][dev]={i:dict(requests=0,replies=0,status=collections.Counter(),
                                        mismatched_id=0,max_gap_ms=0) for i in range(1,8)}
        seen={}
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            for s in select.select(list(readers),[],[],.05)[0]:
                raw=s.recv(16)
                now=time.monotonic()
                ident,size,data=struct.unpack('=IB3x8s',raw)
                dev=readers[s]
                rows=result['arms'][dev]
                if ident in rows:
                    rows[ident]['requests']+=1
                elif ident-16 in rows and size==8:
                    m=ident-16
                    row=rows[m]
                    row['replies']+=1
                    row['status'][data[0]>>4]+=1
                    row['mismatched_id']+=int((data[0]&15)!=m)
                    if data[0]&15 == m:
                        pos = int.from_bytes(data[1:3], 'big')
                        for field,value in (('position_ticks',pos),('mos_c',data[6]),('rotor_c',data[7])):
                            lo,hi = row.get(field, (value,value))
                            row[field] = [min(lo,value),max(hi,value)]
                    if (dev,m) in seen:
                        row['max_gap_ms']=max(row['max_gap_ms'],round((now-seen[dev,m])*1000,3))
                    seen[dev,m]=now
    result['after']=stats()
    return result


if __name__=='__main__':
    print(json.dumps(observe()))

