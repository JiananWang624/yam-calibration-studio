import {useEffect,useRef,useState} from 'react'
import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {STLLoader} from 'three/addons/loaders/STLLoader.js'
import {Box,Maximize2,Minimize2,Play,RotateCcw} from 'lucide-react'
import './Twin.css'
import station from '../../../config/station.json'
import {profile} from './profile'
import {useLang} from './i18n'

type Side='left'|'right'
type Pose=Record<Side,number[]>
type Board=number[][]|null|undefined  // 4x4 left_base_T_board (board origin at its corner), metres
type Props={route?:boolean,side:Side,actual:Pose,target:number[],valid:boolean,moving:boolean,speed:number,onReady:(ok:boolean)=>void,
 boards?:{target:Board,current:Board}}
const BOARD=[.28,.18]  // 14 x 9 squares of 20 mm
function boardMarkers(scene:T.Scene){
 const group=new T.Group(),disposables:{dispose:()=>void}[]=[]
 const make=(color:string,opacity:number)=>{
   const g=new T.Group();g.matrixAutoUpdate=false;g.visible=false
   const geometry=new T.PlaneGeometry(BOARD[0],BOARD[1]),edges=new T.EdgesGeometry(geometry)
   const fill=new T.MeshBasicMaterial({color,transparent:true,opacity,depthWrite:false,side:T.DoubleSide})
   const line=new T.LineBasicMaterial({color})
   const plane=new T.Mesh(geometry,fill),edge=new T.LineSegments(edges,line)
   plane.position.set(BOARD[0]/2,BOARD[1]/2,.003);edge.position.copy(plane.position)
   g.add(plane,edge);group.add(g);disposables.push(geometry,edges,fill,line);return g
 }
 const target=make('#62ff90',.22),current=make('#ffbd75',.4)
 const link=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:'#ffbd75'}))
 link.visible=false;group.add(link);scene.add(group)
 const center=new T.Vector3(BOARD[0]/2,BOARD[1]/2,.004)
 const place=(g:T.Group,m:Board)=>{
   g.visible=!!m&&m.length===4&&m.every(r=>r.length===4&&r.every(Number.isFinite))
   if(g.visible){g.matrix.set(...(m!.flat() as [number,number,number,number,number,number,number,number,number,number,number,number,number,number,number,number]));g.matrixWorldNeedsUpdate=true}
 }
 return {update(b?:{target:Board,current:Board}){
   place(target,b?.target);place(current,b?.current)
   link.visible=target.visible&&current.visible
   if(link.visible)link.geometry.setFromPoints([center.clone().applyMatrix4(current.matrix),center.clone().applyMatrix4(target.matrix)])
 },dispose(){disposables.forEach(d=>d.dispose());link.geometry.dispose();(link.material as T.Material).dispose()}}
}
const source='/robot/station/yam_station_linear_4310_d405/yam_station_linear_4310_d405.urdf'
const sides:Side[]=['left','right']
const degrees=(n:number)=>n*Math.PI/180
const {post,table_z_mm,clearance_mm}=station
function workspace(scene:T.Scene){
 const z=table_z_mm/1000, margin=clearance_mm/1000
 const size=2.2, radius=post.radius_mm/1000+margin
 const table=new T.Mesh(new T.BoxGeometry(size,size,.035),new T.MeshStandardMaterial({color:'#344755',roughness:.85}))
 table.position.set(0,-station.base_spacing_mm/2000,z-.0175)
 const shade=(geometry:T.BufferGeometry,opacity:number)=>new T.Mesh(geometry,new T.MeshBasicMaterial({
   color:'#fb695e',transparent:true,opacity,depthWrite:false,side:T.DoubleSide
 }))
 const surface=shade(new T.PlaneGeometry(size,size),.09)
 surface.position.set(0,table.position.y,z+margin)
 const guard=post.center_x_mm===null
   ?shade(new T.BoxGeometry(size,2*radius,1.05),.095)
   :shade(new T.CylinderGeometry(radius,radius,1.05,48).rotateX(Math.PI/2),.19)
 guard.position.set((post.center_x_mm??0)/1000,post.center_y_mm/1000,z+.525)
 const edges=new T.LineSegments(new T.EdgesGeometry(guard.geometry),new T.LineBasicMaterial({color:'#fb695e',transparent:true,opacity:.55}))
 guard.add(edges)
 // Overhead camera head: vertical cylinder on the post axis, same volume as studio/workspace.py
 const {radius_mm,min_z_mm,max_z_mm}=station.overhead
 const head=shade(new T.CylinderGeometry(radius_mm/1000+margin,radius_mm/1000+margin,(max_z_mm-min_z_mm)/1000+2*margin,48).rotateX(Math.PI/2),.16)
 head.position.set(guard.position.x,guard.position.y,(min_z_mm+max_z_mm)/2000)
 scene.add(table,surface,guard,head)
 return ()=>{edges.material.dispose();for(const part of [table,surface,guard,head,edges])part.geometry.dispose()}
}
const vec=(text?:string|null)=>{
 const a=(text??'0 0 0').trim().split(/\s+/).map(Number)
 if(a.length!==3||!a.every(Number.isFinite))throw Error('无效的 URDF 变换')
 return new T.Vector3().fromArray(a)
}
function origin(obj:T.Object3D,xml:Element){
 const offset=xml.querySelector('origin')
 obj.position.copy(vec(offset?.getAttribute('xyz')))
 const r=vec(offset?.getAttribute('rpy'))
 obj.rotation.set(r.x,r.y,r.z,'ZYX')
}
async function model(signal:AbortSignal,meshes:Map<string,T.BufferGeometry>){
 const response=await fetch(source,{signal})
 if(!response.ok)throw Error('未找到双臂 URDF')
 const xml=new DOMParser().parseFromString(await response.text(),'application/xml')
 const links=Array.from(xml.querySelectorAll('robot > link')).filter(l=>l.id!=='top_camera'&&l.getAttribute('name')!=='top_camera')
 const loader=new STLLoader()
 const file=(link:Element)=>link.querySelector('visual mesh')!.getAttribute('filename')!
 const files=new Set(links.map(file))
 await Promise.all(Array.from(files,async path=>{
   const stl=await fetch(new URL(path,response.url),{signal})
   if(!stl.ok)throw Error('模型缺少网格')
   const data=await stl.arrayBuffer()
   if(!signal.aborted)meshes.set(path,loader.parse(data))
 }))
 if(signal.aborted)throw Error('加载已取消')
 const root=new T.Group(), nodes=new Map<string,T.Group>()
 for(const link of links){
   const group=new T.Group(), name=link.getAttribute('name')!
   group.name=name
   const mesh=new T.Mesh(meshes.get(file(link)),new T.MeshStandardMaterial({roughness:.55,metalness:.18}))
   origin(mesh,link.querySelector('visual')!)
   group.add(mesh);nodes.set(name,group)
 }
 const hinges=new Map<string,{pivot:T.Group,axis:T.Vector3}>()
 for(const joint of xml.querySelectorAll('robot > joint')){
   const name=joint.getAttribute('name')!
   if(name==='top_camera_joint')continue
   const node=(tag:string)=>nodes.get(joint.querySelector(tag)!.getAttribute('link')!)!
   const fixed=new T.Group(),pivot=new T.Group()
   origin(fixed,joint)
   // Keep the manufacturer's direction and orientation, override spacing only.
   if(name==='right_base_joint')fixed.position.y=-station.base_spacing_mm/1000
   node('parent').add(fixed);fixed.add(pivot);pivot.add(node('child'))
   if(joint.getAttribute('type')==='revolute'){
     const axis=vec(joint.querySelector('axis')!.getAttribute('xyz')).normalize()
     hinges.set(name,{pivot,axis})
   }
 }
 root.add(nodes.get('left_base')!)
 if(hinges.size!==12||nodes.size!==20)throw Error('不匹配的双臂模型')
 function apply(angles:Pose,selected:Side){
   for(const side of sides){
     for(let i=0;i<6;i++){
       const {pivot,axis}=hinges.get(side+'_joint'+(i+1))!
       pivot.quaternion.setFromAxisAngle(axis,degrees(angles[side][i]))
     }
   }
   for(const [name,group] of nodes){
     const part=group.children[0] as T.Mesh<T.BufferGeometry,T.MeshStandardMaterial>
     const active=name.startsWith(selected+'_')
     const bright=/link[23]$/.test(name)
     const dark=/camera|tip|base/.test(name)
     part.material.color.set(dark?'#475869':active?(bright?'#68ead3':'#269f99'):bright?'#c4d6eb':'#6987a6')
   }
 }
 return {root,apply}
}

export function Twin(props:Props){
 const en=useLang()==='en'
 const mount=useRef<HTMLDivElement>(null),current=useRef(props)
 current.current=props
 const [status,set]=useState('加载双臂模型…')
 const [big,enlarge]=useState(false)
 useEffect(()=>{
   if(!big)return
   const close=(e:KeyboardEvent)=>{if(e.key==='Escape')enlarge(false)}
   addEventListener('keydown',close)
   return()=>removeEventListener('keydown',close)
 },[big])
 const actions=useRef<{draw:()=>void,reset:()=>void,play:()=>void}|null>(null)
 const markers=useRef<{update:(b?:{target:Board,current:Board})=>void,render:()=>void}|null>(null)
 const {actual,target,side,valid}=props
 const changed=valid&&target.some((v,i)=>Math.abs(v-actual[side]?.[i])>.01)
 useEffect(()=>{
   const node=mount.current!, abort=new AbortController()
   let renderer:T.WebGLRenderer
   try{renderer=new T.WebGLRenderer({antialias:true,alpha:true})}
   catch{set('WebGL 不可用，无法预览');current.current.onReady(false);return}
   node.appendChild(renderer.domElement)
   renderer.setPixelRatio(Math.min(devicePixelRatio,2))
   const scene=new T.Scene(),camera=new T.PerspectiveCamera(39,1,.01,30)
   camera.up.set(0,0,1)
   const controls=new OrbitControls(camera,renderer.domElement)
   controls.minDistance=.14;controls.maxDistance=6
   const grid=new T.GridHelper(5,50,0x37526b,0x23394b)
   grid.rotation.x=Math.PI/2;grid.position.z=table_z_mm/1000+.001
   const disposeWorkspace=workspace(scene)
   const light=new T.DirectionalLight(0xffffff,2.1)
   light.position.set(-1,1,3)
   scene.add(grid,new T.HemisphereLight(0xffffff,0xaec8ec,1.7),light)
   const geometries=new Map<string,T.BufferGeometry>()
   let frame=0
   const render=()=>renderer.render(scene,camera)
   controls.addEventListener('change',render)
   const boards=boardMarkers(scene)
   boards.update(current.current.boards)
   markers.current={update:boards.update,render}
   const resize=new ResizeObserver(()=>{
     if(!node.clientHeight)return
     camera.aspect=node.clientWidth/node.clientHeight
     camera.updateProjectionMatrix()
     renderer.setSize(node.clientWidth,node.clientHeight,false);render()
   })
   resize.observe(node)
   const lost=()=>{current.current.onReady(false);set('图形上下文丢失，请重新打开此页')}
   renderer.domElement.addEventListener('webglcontextlost',lost)
   model(abort.signal,geometries).then(robot=>{
     if(abort.signal.aborted)return
     scene.add(robot.root)
     const ghost=robot.root.clone()
     const twins=new Map<string,T.Object3D>()
     ghost.traverse(o=>{if(o.name)twins.set(o.name,o)})
     ghost.traverse(o=>{if(o instanceof T.Mesh)o.material=new T.MeshBasicMaterial({color:'#62ff90',transparent:true,opacity:.36,depthWrite:false})})
     const path=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:'#66b7ff'}))
     scene.add(ghost,path)
     function draw(t=1){
       const {actual,target,side,valid}=current.current
       if(!sides.every(k=>actual[k]?.length===6&&actual[k].every(Number.isFinite)))return
       const moving=valid&&target.length===6&&target.every(Number.isFinite)&&target.some((v,i)=>Math.abs(v-actual[side][i])>.01)
       ghost.visible=moving
       path.visible=moving
       if(moving){
         const at=(f:number)=>({...actual,[side]:target.map((v,i)=>actual[side][i]+(v-actual[side][i])*f)})
         const gripper=robot.root.getObjectByName(side+'_gripper')!
         const points=Array.from({length:25},(_,i)=>{
           robot.apply(at(i/24),side)
           return gripper.getWorldPosition(new T.Vector3())
         })
         path.geometry.setFromPoints(points)
         path.geometry.computeBoundingSphere()
         robot.apply(at(t),side)
         robot.root.traverse(o=>{
           if(!o.name)return
           const node=twins.get(o.name)!
           node.children[0].visible=o.name.startsWith(side+'_')
           const pivot=o.parent!
           node.parent!.quaternion.copy(pivot.quaternion)
         })
       }
       robot.apply(actual,side)
       render()
     }
     function reset(){
       const box=new T.Box3().setFromObject(robot.root)
       const center=box.getCenter(new T.Vector3())
       const r=Math.max(.35,box.getSize(new T.Vector3()).length()/2)
       controls.target.copy(center)
       camera.position.copy(center).addScaledVector(new T.Vector3(-1,.27,.55).normalize(),r*2.85/Math.min(camera.aspect||1,1))
       controls.update();render()
     }
     let replayKey=''
     const pathKey=()=>JSON.stringify([current.current.side,current.current.valid,current.current.target,current.current.speed,current.current.moving])
     actions.current={reset,draw:()=>{
       if(replayKey&&pathKey()===replayKey)return
       replayKey='';cancelAnimationFrame(frame);draw()
     },play:()=>{
       cancelAnimationFrame(frame)
       replayKey=pathKey()
       const start=performance.now()
       const {side,target,actual,speed}=current.current
       const delta=Math.max(...target.map((x,i)=>Math.abs(x-actual[side][i])))
       const pathProfile=profile(delta,speed)
       const duration=1000*pathProfile.duration
       function step(now:number){
         const t=Math.min(1,Math.max(0,(now-start)/duration))
         draw(pathProfile.fraction(t))
         if(t<1)frame=requestAnimationFrame(step)
         else replayKey=''
       }
       frame=requestAnimationFrame(step)
     }}
     draw();reset();set('');current.current.onReady(true)
   }).catch(e=>{if(!abort.signal.aborted){set('模型加载失败：'+e.message);current.current.onReady(false)}})
   return()=>{
     abort.abort();cancelAnimationFrame(frame);resize.disconnect();controls.dispose()
     renderer.domElement.removeEventListener('webglcontextlost',lost)
     scene.traverse(o=>{if(o instanceof T.Mesh)o.material.dispose()
       if(o instanceof T.Line&&!(o instanceof T.LineSegments)){o.geometry.dispose();o.material.dispose()}})
     markers.current=null;boards.dispose()
     disposeWorkspace();grid.dispose();geometries.forEach(g=>g.dispose());renderer.dispose();renderer.domElement.remove()
   }
 },[])
 const pose=JSON.stringify([actual,target,side,valid,props.moving,props.speed])
 useEffect(()=>{actions.current?.draw()},[pose])
 const boardKey=JSON.stringify(props.boards??null)
 useEffect(()=>{markers.current?.update(props.boards);markers.current?.render()},[boardKey])
 return <article className={'panel twin'+(big?' expanded':'')}>
   <header className="row between"><h2><Box/>双臂预演</h2><div className="row tight">
     <button className="icon" title={big?(en?'Exit full view (Esc)':'退出放大（Esc）'):(en?'Enlarge':'放大')} onClick={()=>enlarge(!big)}>{big?<Minimize2/>:<Maximize2/>}</button>
     {!props.route&&<button disabled={!!status||!changed||props.moving} onClick={()=>actions.current?.play()}><Play/>模拟动作</button>}
     <button className="icon" title="视角复位" onClick={()=>actions.current?.reset()}><RotateCcw/></button>
   </div></header>
   <div className="twin-stage" ref={mount}>
     {status&&<span>{status}</span>}
     {!status&&<div className="twin-legend"><b>{side==='left'?'左':'右'}臂 · {props.moving?'实时反馈':props.route?(en?'Route preview':'轨迹预演'):'当前'}</b>{changed&&<b style={{color:'#62ff90'}}>目标</b>}<b>另一臂</b></div>}
   </div>
   <small>拖动旋转 · 滚轮缩放 · 模拟仅示意路径，不代表实际速度</small>
   <small>基座间距 {station.base_spacing_mm} mm · 桌面 Z {table_z_mm} mm · 预留 {clearance_mm} mm</small>
   {props.boards&&<small><b style={{color:'#62ff90'}}>{en?'Green board: template position':'绿色板：目标位置（模板）'}</b> · <b style={{color:'#ffbd75'}}>{en?'Orange board: current (overhead camera)':'橙色板：当前位置（顶部相机估计）'}</b> · {en?'move the real board until they overlap':'挪动实物使两者重合'}</small>}
   <small>{en?'Red: post exclusion radius':'红色：立柱保护半径'} {post.radius_mm+clearance_mm} mm · {en?'Blue: planned gripper path':'蓝色：夹爪规划路径'}</small>
 </article>
}
