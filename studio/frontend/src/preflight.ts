import type {State} from './model'

// Mirror the observable admission checks. Only the backend can approve movement.
export function blockers(s:State,en:boolean,linked:boolean,locked:boolean,speed:number,offset:number[]|null){
 const issues:string[]=[]
 if(!linked)return [en?'Connection lost. Wait for Studio to reconnect.':'后台连接中断，请等待 Studio 重连。']
 if(!s.control||!s.token)return [en?'Read-only. Take control in this window first.':'当前只读，请先在此窗口接管控制。']
 if(s.staleBackend)return [en?'Studio changed. End teaching, exit the tray app and reopen.':'后台已更新，请结束示教，从托盘退出后重新打开。']
 if(s.sequence?.phase==='paused'&&(!s.sequence.task||s.sequence.task!==s.data.active))
   issues.push(en?'The paused task is unavailable. End the sequence before starting again.':'暂停中的任务不可用，请先终止标定再重新开始。')
 if(s.data.auto)issues.push(en?'Manual calibration → Stop auto capture.':'到「手动标定」停止自动采集。')
 if(s.camera!=='running')issues.push(en?'Start camera preview below and wait for three streams.':'请在下方启动相机预览，等待三路画面上线。')
 else {
   const missing=(['left','top','right'] as const).filter(k=>(s.cameras[k]?.age??Infinity)>1)
   if(missing.length)issues.push((en?'Wait for fresh frames: ':'请等待实时画面：')+missing.map(k=>en?k:{left:'左腕',top:'顶部',right:'右腕'}[k]).join(' / '))
   if(!s.demo){
     const board=s.cameras.top?.board
     if(!offset||offset.length!==3||!offset.every(Number.isFinite))issues.push(en?'Place the fixed board in the overhead camera view.':'请让顶部相机看到固定标定板。')
     else if(Math.hypot(...offset)>15)issues.push(en?'Restore the board to the template position (total offset ≤ 15 mm).':'请将标定板恢复至模板位置（总偏移 ≤ 15 mm）。')
     if(board&&(board.corners<12||(board.rms_px??Infinity)>2))issues.push(en?'Overhead view needs ≥12 corners and RMS ≤2 px. Check focus and occlusion.':'顶部需至少 12 个角点、RMS ≤ 2 px，请检查清晰度和遮挡。')
   }
 }
 if(s.teach!=='running')issues.push(en?'Arms → start gravity compensation, then Hold both.':'到「机械臂」启动重力补偿，再点「双臂保持」。')
 else for(const side of ['left','right'] as const){
   const label=en?(side==='left'?'Left: ':'Right: '):(side==='left'?'左臂：':'右臂：')
   const a=s.arms[side]
   if(!a||a.age>.65||a.q.length!==6)issues.push(label+(en?'Wait for fresh six-axis feedback.':'请等待六轴实时反馈。'))
   else if(a.motion==='moving')issues.push(label+(en?'Wait for motion to finish.':'请等待当前运动结束。'))
   else if(!a.hold||a.status!=='POSE'||!a.motionReady||a.goal?.length!==6)
     issues.push(label+(en?'Arms → Hold both (all six joints).':'到「机械臂」点击「双臂保持」，需保持全部六轴。'))
   else if(a.q.some((x,i)=>Math.abs(x-a.goal![i])>.04))
     issues.push(label+(en?'Hold error too large. Check the held pose.':'保持偏差过大，请检查保持姿态。'))
 }
 if(speed>(s.speedLimit??3))issues.push((en?'Reduce speed to ≤ ':'请降低速度至 ≤ ')+(s.speedLimit??3)+' °/s')
 if(locked&&!issues.length)issues.push(en?'Wait for the previous operation to finish.':'请等待上一项操作完成。')
 return issues
}

export function routeAdvice(error:string,en:boolean){
 if(error.includes('Start pose:'))return en?'Check the starting posture in Arms. Adjust the starting pose and hold both arms again; changing a target alone cannot clear this check.':'请在「机械臂」核对起始姿态。调整起始姿态后重新双臂保持；只改目标不能解决起点干涉。'
 if(error.includes('Target pose:'))return en?'Adjust the conflicting target pose and preview again.':'请调整发生干涉的目标姿态，重新预演。'
 if(error.includes('Path:'))return en?'Check clearance along the entire segment. Adjust the start or target and preview again.':'请检查整段路径的净空，调整起点或目标后重新预演。'
 if(error.includes('overlap:'))return en?'Check the highlighted links in the starting pose and planned path.':'请核对起始姿态和计划轨迹中提示的连杆。'
 return ''
}
