import {useCallback,useEffect,useRef,useState} from 'react'
export const views=['left','top','right'] as const
export const arms=['left','right'] as const
export const names={left:'左腕 A',top:'顶部相机',right:'右腕 B'}
export const devices={left:'262622270090',top:'262522072199',right:'128422272457'} as const
export type Side=typeof views[number]
export type Wrist=typeof arms[number]
export type Split='train'|'holdout'
export type Counts=Record<Side,Record<Split,number>>
export type Arm={baseGrip?:number[][]|null,motionTarget?:number[]|null,q:number[],vel:number[],eff:number[],xyz:number[],rpy:number[],gripper:number,hold:boolean,error:number,errors?:number[],age:number,status:string,motion?:string,goal?:number[],motionReady?:boolean,temp?:(number|null)[]|null}
export type Camera={pairMs?:number|null,jointHz?:number|null,age:number,fps:number,valid:number,gaps:number[],board:{markers:number,corners:number,rms_px?:number,distance_m?:number,center_m?:number[],rvec_rad?:number[],tvec_m?:number[]},issue:string,serial:string}
export type Sample={baseGrip?:number[][],id:string,side:Side,split:Split,stamp:string,excluded:boolean,rms:number,q:number[],error:number|null}
export type Result={intrinsics?:typeof import('../../../config/camera_intrinsics.json'),board_world?:number[][],simulation?:boolean,holdout:Record<Side,{points:number,median_px:number,p95_px:number,median_le_5:boolean}>, transforms_m:Record<string,number[][]>,rotations?:Record<string,{quaternion_xyzw:number[],euler_xyz_rad:number[],translation_m:number[]}>,stale?:boolean,version?:string}
export type Dataset={trashed?:boolean,id:string,name:string,created:string,counts:Counts,solved:boolean}
export interface State {
 sequence?:{active:boolean,profile:string,template:string,phase:string,index:number,total:number,error:string,task:string,speed:number}
 bundle?:string;staleBackend?:boolean
 speedLimit?:number
 canClaim?:boolean; claimNotice?:string
 startLimits?:[number,number][]
 jointLimits?:[number,number][]
 control:boolean; token?:string; demo:boolean;connected:boolean;network:string;host:string;
 camera:string;teach:string;armActive:boolean;arms:Partial<Record<Wrist,Arm>>;cameras:Partial<Record<Side,Camera>>
 busy:string;logs:string[];
 data:{datasets:Dataset[],active:string|null,counts:Counts,auto:boolean,split:Split,message:string,advice:string,samples:Sample[],result:Result|null}
}
export type Action=(name:string,body?:Record<string,unknown>,onFailure?:(message:string)=>void)=>Promise<boolean>
export const fmt=(n?:number|null,d=1)=>typeof n==='number'&&Number.isFinite(n)?n.toFixed(d):'—'
export const deg=(v:number)=>v*180/Math.PI
export const movingArm=(s:State)=>arms.find(side=>s.arms[side]?.motion==='moving')
export const online=(c?:Camera)=>!!c&&c.age<2
export const canStopDuringWork=(s:State,linked:boolean)=>linked&&s.control&&['solve','resume','profile','saveProfile'].includes(s.busy)
export const num=(c:Counts|undefined,s:Side,k:Split)=>c?.[s]?.[k]??0
export function useStudio(){
 const [state,setState]=useState<State|null>(null)
 const [linked,setLinked]=useState(false)
 const [pending,setPending]=useState(false)
 const [toast,message]=useState<{text:string,error:boolean}|null>(null)
 const socket=useRef<WebSocket|null>(null)
 const sending=useRef(false)
 const ending=useRef(false)
 const [endPending,setEndPending]=useState(false)
 useEffect(()=>{
   let disposed=false, timer=0,last=0
   function open(){
     const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws')
     socket.current=ws;last=Date.now()
     ws.onmessage=e=>{if(disposed||ws.readyState!==WebSocket.OPEN)return;last=Date.now()
       const snapshot:State=JSON.parse(e.data)
       if(snapshot.jointLimits&&snapshot.control&&document.visibilityState==='visible'&&document.hasFocus())ws.send('visible')
       setState(snapshot);setLinked(true)}
     ws.onclose=()=>{if(disposed)return;setLinked(false);timer=window.setTimeout(open,1200)}
   }
   open()
   function blur(){if(socket.current?.readyState===WebSocket.OPEN)socket.current.send('hidden')}
   window.addEventListener('blur',blur)
   const watch=setInterval(()=>{if(Date.now()-last>5000){setLinked(false);socket.current?.close()}},1000)
   return()=>{disposed=true;window.removeEventListener('blur',blur);clearInterval(watch);clearTimeout(timer);socket.current?.close()}
 },[])
 useEffect(()=>{if(!toast)return;const timer=setTimeout(()=>message(null),toast.error?7500:3300);return()=>clearTimeout(timer)},[toast])
 const act:Action=useCallback(async(name,body={},onFailure)=>{
   if(!linked||!state?.control||!state.token||ending.current||socket.current?.readyState!==1)return false
   const stopping=name==='teach'&&body.enabled===false&&body.confirmed===true
   if(name==='halt'||name==='abort'){
     try{return (await fetch('/api/'+name,{method:'POST',headers:{'Content-Type':'application/json','X-YAM-Token':state.token},body:'{}'})).ok}
     catch{return false}
   }
   if(sending.current&&!(stopping&&canStopDuringWork(state,linked)))return false
   if(stopping){ending.current=true;setEndPending(true)}
   else{sending.current=true;setPending(true)}
   try{
     const r=await fetch('/api/'+name,{method:'POST',headers:{'Content-Type':'application/json','X-YAM-Token':state.token},body:JSON.stringify(body),signal:AbortSignal.timeout(['connect','check','teach','camera','move'].includes(name)?210000:60000)})
     const result=await r.json()
     if(!r.ok)throw Error(String(result.detail||'请求未成功'))
     if(result.message)message({text:result.message,error:false})
     return true
   }catch(e){
     const text=e instanceof Error&&e.name!=='TimeoutError'?e.message:'请求未完成，请检查后台状态'
     onFailure?.(text);message({text,error:true});return false
   }
   finally{
     if(stopping){ending.current=false;setEndPending(false)}
     else{sending.current=false;setPending(false)}
   }
 },[state?.token,state?.control,state?.busy,linked])
 function claim(){
   if(linked&&socket.current?.readyState===WebSocket.OPEN&&!state?.control)socket.current.send('claim')
 }
 return {state,linked,act,claim,toast,pending:pending||endPending,endPending,locked:!linked||!state?.control||pending||endPending||!!state.busy}
}

