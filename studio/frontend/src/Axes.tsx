import {useEffect,useMemo,useRef,useState} from 'react'
import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {Maximize2,RotateCcw,X} from 'lucide-react'
import {fmt,devices,type State,type Sample,type Side,type Result} from './model'
import {useLang} from './i18n'
import {Switch} from './ui'
import pattern from '../../../config/charuco_board.json'

type Props={samples:Sample[],frames:Record<string,number[][]>,arms:State['arms'],board?:number[][],intrinsics?:Result['intrinsics']}
type Frame={id:string,label:string,pose:T.Matrix4,view?:Side}
function mat(rows:number[][]){return new T.Matrix4().fromArray(rows.flat()).transpose()}
function closest(samples:Sample[]){
 const usable=samples.filter(s=>s.baseGrip&&!s.excluded)
 const left=usable.filter(s=>s.side==='left'),right=usable.filter(s=>s.side==='right')
 let delta=Infinity,l=left[0],r=right[0]
 for(const a of left)for(const b of right){
   const dt=Math.abs(Number(a.stamp)-Number(b.stamp))
   if(dt<delta){delta=dt;l=a;r=b}
 }
 return {left:l?.baseGrip,right:r?.baseGrip,delta}
}
function frustum(side:Side,intrinsics:NonNullable<Result['intrinsics']>){
 // RGB optical coordinates: +Z forwards, +X right, +Y down. Undistorted pinhole outline.
 const k=intrinsics.cameras[devices[side]].color,z=side==='top'?.35:.17
 const corners=[[0,0],[k.width,0],[k.width,k.height],[0,k.height]].map(([u,v])=>
   new T.Vector3((u-k.ppx)*z/k.fx,(v-k.ppy)*z/k.fy,z))
 const edges=corners.flatMap((p,i)=>[new T.Vector3(),p,p,corners[(i+1)%4]])
 return new T.LineSegments(new T.BufferGeometry().setFromPoints(edges),
   new T.LineBasicMaterial({color:0x69ceff,transparent:true,opacity:.64}))
}
function addMarker(scene:T.Scene,f:Frame,intrinsics:Result['intrinsics']){
 const group=new T.Group()
 group.matrixAutoUpdate=false
 group.add(new T.AxesHelper(f.view?.058:.082))
 if(f.view&&intrinsics)group.add(frustum(f.view,intrinsics))
 if(f.id==='board'){
   const [w,h]=pattern.squares.map(n=>n*pattern.square_m)
   const board=new T.Mesh(new T.PlaneGeometry(w,h),
     new T.MeshBasicMaterial({color:0xecc781,transparent:true,opacity:.3,side:T.DoubleSide,depthWrite:false}))
   board.position.set(w/2,h/2,0);group.add(board)
 }
 const point=new T.Mesh(new T.SphereGeometry(.008),new T.MeshBasicMaterial({color:f.view?0x6eeed8:0xe5effc}))
 group.add(point)
 scene.add(group)
 return group
}

export default function Axes({samples,frames,arms,board,intrinsics}:Props){
 const en=useLang()==='en'
 const [cones,show]=useState(true),[chosen,choose]=useState(''),[unsupported,fail]=useState(false)
 const host=useRef<HTMLElement>(null),mount=useRef<HTMLDivElement>(null)
 const actions=useRef<{update:()=>void,reset:()=>void}|null>(null)
 const offline=useMemo(()=>closest(samples),[samples])
 const live=!!(arms.left?.baseGrip&&arms.right?.baseGrip&&arms.left.age<1&&arms.right.age<1)
 const bases={left:new T.Matrix4(),right:mat(frames.left_base_T_right_base)}
 const objects:Frame[]=[
   {id:'left_base',label:en?'Left base · World':'左基座 · 世界',pose:bases.left},
   {id:'right_base',label:en?'Right base':'右基座',pose:bases.right},
   {id:'top_color',label:en?'Top RGB':'顶部相机',pose:mat(frames.left_base_T_top_color),view:'top'}
 ]
 for(const side of ['left','right'] as const){
   const grip=live?arms[side]?.baseGrip:offline[side]
   if(!grip)continue
   const pose=bases[side].clone().multiply(mat(grip))
   const name=side==='left'?(en?'Left':'左'):(en?'Right':'右')
   objects.push({id:side+'_gripper',label:name+(en?' gripper':'夹爪'),pose})
   objects.push({id:side+'_color',label:name+(en?' wrist RGB':'腕相机'),view:side,
     pose:pose.clone().multiply(mat(frames[side+'_gripper_T_color']))})
 }
 if(board)objects.push({id:'board',label:en?'Board · reference':'标定板 · 参考',pose:mat(board)})
 const selected=objects.find(o=>o.id===chosen)
 const current=useRef({objects,cones,chosen})
 current.current={objects,cones,chosen}
 const layout=JSON.stringify([objects.map(o=>o.id),intrinsics?.cameras])
 useEffect(()=>{
   const node=mount.current
   if(!node||unsupported)return
   let renderer:T.WebGLRenderer
   try{renderer=new T.WebGLRenderer({antialias:true,alpha:true})}catch{fail(true);return}
   const scene=new T.Scene(),camera=new T.PerspectiveCamera(42,1,.005,40)
   renderer.setPixelRatio(Math.min(2,devicePixelRatio))
   node.appendChild(renderer.domElement)
   camera.up.set(0,0,1)
   const controls=new OrbitControls(camera,renderer.domElement)
   controls.minDistance=.1;controls.maxDistance=6
   const grid=new T.GridHelper(2.4,48,0x47627d,0x203043)
   grid.rotateX(Math.PI/2);grid.position.z=-.01;scene.add(grid)
   const marks=current.current.objects.map(f=>{
     const group=addMarker(scene,f,intrinsics)
     const button=document.createElement('button')
     button.style.cssText='position:absolute;padding:3px 7px;min-height:0;font-size:11px;background:#142335ef;white-space:nowrap;border:1px solid #40566a;border-radius:5px'
     button.onclick=()=>choose(old=>old===f.id?'':f.id)
     node.appendChild(button)
     return {group,button}
   })
   function draw(){
     renderer.render(scene,camera)
     const {clientWidth:w,clientHeight:h}=node!
     const taken:{x:number,y:number,w:number}[]=[]
     for(const {group,button} of marks){
       const p=new T.Vector3().setFromMatrixPosition(group.matrix).project(camera)
       button.hidden=p.z>1||p.z< -1||Math.abs(p.x)>1||Math.abs(p.y)>1
       if(button.hidden)continue
       const bw=button.offsetWidth,x=Math.max(4,Math.min(w-bw-4,(p.x+1)*w/2-bw/2))
       const y0=Math.max(4,Math.min(h-30,(1-p.y)*h/2-31))
       let y=y0
       for(const shift of [0,32,-28,60,-56,88,-84,116,-112]){
         const v=y0+shift
         if(v>1&&v<h-24&&!taken.some(r=>r.x<x+bw+3&&x<r.x+r.w+3&&Math.abs(v-r.y)<26)){y=v;break}
       }
       taken.push({x,y,w:bw})
       button.style.left=x+'px';button.style.top=y+'px'
     }
   }
   function update(){
     const {objects,cones,chosen}=current.current
     marks.forEach(({group,button},i)=>{
       const f=objects[i]
       group.matrix.copy(f.pose);group.matrixWorldNeedsUpdate=true
       if(f.view&&intrinsics)group.children[1].visible=cones
       if(button.textContent!==f.label)button.textContent=f.label
       button.style.borderColor=f.id===chosen?'#61e8d4':'#40566a'
     })
     draw()
   }
   function reset(){
     const bounds=new T.Box3().setFromPoints(current.current.objects.map(f=>new T.Vector3().setFromMatrixPosition(f.pose)))
     const r=bounds.getSize(new T.Vector3()).length()/2+.11
     controls.target.copy(bounds.getCenter(new T.Vector3()))
     camera.position.copy(controls.target).addScaledVector(new T.Vector3(1.55,-.53,.93).normalize(),2.9*r/Math.min(1,camera.aspect))
     controls.update();draw()
   }
   function resize(){
     const {clientWidth:w,clientHeight:h}=node!
     if(!w||!h)return
     renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();draw()
   }
   actions.current={update,reset}
   resize();update();reset()
   const observer=new ResizeObserver(resize)
   observer.observe(node);controls.addEventListener('change',draw)
   return()=>{
     actions.current=null;observer.disconnect();controls.dispose()
     scene.traverse(o=>{
       if(o instanceof T.Line||o instanceof T.Mesh){
         o.geometry.dispose()
         for(const m of [o.material].flat())m.dispose()
       }
     })
     renderer.dispose();node.replaceChildren()
   }
 },[layout,unsupported])
 const signature=JSON.stringify([en,chosen,cones,...objects.map(f=>f.pose.elements)])
 useEffect(()=>{actions.current?.update()},[signature])
 const numbers=selected?.pose.clone().transpose().toArray()
 return <article className="panel" ref={host} style={{overflow:'auto',background:'#111b28'}}>
 <header className="row between wrap"><h2>{en?'World coordinates':'统一坐标系'} · A_T_B</h2>
 <div className="row wrap">
 {intrinsics&&<Switch checked={cones} toggle={()=>show(v=>!v)} label={en?'Camera frusta':'显示视锥'}/>}
 <button onClick={()=>actions.current?.reset()}><RotateCcw/>{en?'Reset view':'复位视角'}</button>
 <button onClick={()=>document.fullscreenElement?document.exitFullscreen():host.current?.requestFullscreen()}><Maximize2/>{en?'Fullscreen':'全屏'}</button>
 </div></header>
 <small>{live?(en?'Live joints · candidate transforms':'实时关节 · 候选外参'):Number.isFinite(offline.delta)?
   (en?'Offline · closest recorded poses, not synchronized':'离线 · 最接近的记录姿态，非同步')+' · Δt '+fmt(offline.delta/1e6,1)+' ms':
   (en?'No paired wrist poses':'无双腕参考姿态')}</small>
 {unsupported?<p>WebGL {en?'unavailable':'不可用'}</p>:<div ref={mount} className="axes" style={{height:'clamp(360px,53vh,720px)'}}/>}
 <div className="row between wrap"><small>{en?'Click a label for its pose in the left base frame':'点击标签查看左基座系下的位姿'}</small>
 <small><b style={{color:'#ff7167'}}>X</b>　<b style={{color:'#4cdca1'}}>Y</b>　<b style={{color:'#54aeff'}}>Z</b>　{en?'Drag to rotate · Scroll to zoom':'拖动旋转 · 滚轮缩放'}</small></div>
 {selected&&numbers&&<div><header className="row between"><h3>left_base_T_{selected.id} · m</h3>
 <button className="icon" title={en?'Close':'关闭'} onClick={()=>choose('')}><X/></button></header>
 <pre>{[0,4,8,12].map(i=>numbers.slice(i,i+4).map(v=>fmt(v,6).padStart(10)).join(' ')).join('\n')}</pre></div>}
 </article>
}
