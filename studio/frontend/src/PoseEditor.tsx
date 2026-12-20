import {lazy,Suspense,useState} from 'react'
import {ChevronLeft,ChevronRight,RotateCcw} from 'lucide-react'
import {useLang} from './i18n'
import {type Action,type Wrist} from './model'
import {Modal} from './ui'

const Twin=lazy(()=>import('./Twin').then(m=>({default:m.Twin})))
export type Step={side:Wrist,split:'train'|'holdout'|'transit',degrees:number[]}
export type PoseProfile={id:string,name:string,builtin:boolean}
export const neutral=[0,90,90,0,0,0]
type Props={current:PoseProfile,profiles:PoseProfile[],steps:Step[],hash:string,initial:number,
 limits:[number,number][],disabled:boolean,act:Action,close:()=>void}

export function PoseEditor({current,profiles,steps,hash,initial,limits,disabled,act,close}:Props){
 const en=useLang()==='en'
 const [index,seek]=useState(initial)
 // Untouched joints always retain the exact source value, not the rounded input text.
 const [edits,update]=useState<Record<number,Record<number,string>>>({})
 const [name,rename]=useState(current.builtin?'':current.name)
 const [saving,setSaving]=useState(false)
 const label=(v:Step,j:number)=>{
   const arm=en?(v.side==='left'?'Left':'Right'):(v.side==='left'?'左臂':'右臂')
   const split=en?{train:'Train',holdout:'Holdout',transit:'Transit'}:{train:'训练',holdout:'留出',transit:'过渡'}
   return [String(j+1).padStart(2,'0'),arm,split[v.split]].join(' · ')
 }
 const draft=steps.map(({side,split,degrees},j)=>({side,split,degrees:degrees.map((value,k)=>{
   const field=edits[j]?.[k]
   return field===undefined?value:field.trim()===''?NaN:Number(field)
 })}))
 const invalid=(value:number,k:number)=>!Number.isFinite(value)||value<limits[k][0]||value>limits[k][1]
 const step=draft[index],bad=step.degrees.some(invalid)
 const pose={left:neutral,right:neutral}
 for(const v of draft.slice(0,index+1))if(!v.degrees.some(invalid))pose[v.side]=v.degrees
 const overwrite=!current.builtin&&name.trim()===current.name
 const duplicate=!overwrite&&profiles.some(p=>p.name.toLowerCase()===name.trim().toLowerCase())
 const dirty=Object.keys(edits).length>0
 async function save(){
   setSaving(true)
   const ok=await act('saveProfile',{profile:current.id,template:hash,steps:draft,name:name.trim(),overwrite})
   setSaving(false)
   if(ok)close()
 }
 function discard(){
   if(!saving&&(!dirty||window.confirm(en?'Discard all unsaved poses?':'放弃所有未保存的姿态改动？')))close()
 }
 return <Modal wide title={(en?'Edit poses · ':'编辑姿态 · ')+current.name} close={discard}>
  <div className="pose-editor">
   <section className="stack">
    <div className="row wrap">
     <button disabled={bad||index===0} onClick={()=>seek(index-1)} aria-label={en?'Previous pose':'上一个姿态'}><ChevronLeft/></button>
     <select aria-label={en?'Pose':'姿态'} value={index} disabled={bad} onChange={e=>seek(+e.target.value)}>
      {steps.map((v,j)=><option key={j} value={j}>{label(v,j)}{edits[j]?' *':''}</option>)}
     </select>
     <button disabled={bad||index===steps.length-1} onClick={()=>seek(index+1)} aria-label={en?'Next pose':'下一个姿态'}><ChevronRight/></button>
     <button disabled={!edits[index]} onClick={()=>{const next={...edits};delete next[index];update(next)}}><RotateCcw/>{en?'Reset pose':'重置本姿态'}</button>
    </div>
    <div className="pose-grid">
    {limits.map(([lo,hi],k)=><label key={k}>J{k+1} (°) <small>{lo} – {hi}</small>
     <input type="number" min={lo} max={hi} step="any" value={edits[index]?.[k]??Number(steps[index].degrees[k].toFixed(4))}
       aria-invalid={invalid(step.degrees[k],k)}
       onChange={e=>update({...edits,[index]:{...edits[index],[k]:e.target.value}})}/>
    </label>)}
    </div>
    {bad&&<small className="amber">{en?'Correct the marked angles before changing poses.':'请先修正标红的关节角度。'}</small>}
    <label>{en?'Profile name':'配置名称'}
     <input value={name} maxLength={48} placeholder={en?'New profile name':'输入新配置名称'} onChange={e=>rename(e.target.value)}/>
    </label>
    <small>{duplicate?(en?'Name already in use.':'配置名称已存在。'):current.builtin?(en?'Built-in profiles are read-only. Save a copy.':'内置配置只读，请另存副本。'):(en?'Enter a different name to save a copy.':'输入新名称可另存副本。')}</small>
    <div className="row wrap">
     <button className="primary" disabled={saving||disabled||bad||duplicate||!name.trim()||(overwrite&&!dirty)} onClick={save}>
      {saving?(en?'Checking route…':'检查轨迹中…'):overwrite?(en?'Update profile':'更新配置'):(en?'Save as & select':'另存并选用')}
     </button>
     <button disabled={saving} onClick={discard}>{en?'Cancel':'取消'}</button>
    </div>
   </section>
   <section>
    <small>{en?'Simulation from example start · editing and saving do not move hardware.':'示例起点模拟 · 编辑和保存不会移动真机。'}</small>
    <Suspense fallback={null}><Twin route actual={pose} side={step.side} target={pose[step.side]} valid={!bad} moving={false} speed={3} onReady={()=>{}}/></Suspense>
   </section>
  </div>
 </Modal>
}
