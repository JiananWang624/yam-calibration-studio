// Mirror studio.motion.trajectory (degrees, seconds), without transport latency.
export function profile(delta:number,speed:number){
 const peak=Math.min(speed,Math.sqrt(60*delta))
 const ramp=peak/60
 const total=delta?delta/peak+ramp:0
 const duration=Math.ceil(Math.max(.32,total)/.04)*.04
 return {duration,fraction:(u:number)=>{
   if(!delta)return 1
   const t=total*Math.max(0,Math.min(1,u)),edge=Math.min(t,total-t)
   const travel=edge<ramp?30*edge*edge:peak*(edge-ramp/2)
   return t<=total/2?travel/delta:1-travel/delta
 }}
}
