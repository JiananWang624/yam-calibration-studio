import type {ReactNode} from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import {X} from 'lucide-react'
export function Modal({title,children,close,wide=false}:{title:string,children:ReactNode,close:()=>void,wide?:boolean}){
 return <Dialog.Root open onOpenChange={v=>{if(!v)close()}}><Dialog.Portal><Dialog.Overlay className="backdrop"/><Dialog.Content aria-describedby={undefined} className={'modal '+(wide?'wide':'')}><header className="row between"><Dialog.Title>{title}</Dialog.Title><Dialog.Close className="icon" aria-label="关闭"><X/></Dialog.Close></header>{children}</Dialog.Content></Dialog.Portal></Dialog.Root>
}
export function Tabs<T extends string>({options,value,set,disabled=false}:{options:readonly (readonly [T,string])[],value:T,set:(v:T)=>void,disabled?:boolean}){
 return <div className="tabs">{options.map(([v,label])=><button disabled={disabled} key={v} aria-pressed={v===value} onClick={()=>set(v)}>{label}</button>)}</div>
}
export function Badge({tone='muted',children}:{tone?:string,children:ReactNode}){
 return <span className={'badge '+tone}><i className="dot"/>{children}</span>
}
export function Switch({checked,toggle,label,ariaLabel,disabled=false}:{checked:boolean,toggle:()=>void,label:string,ariaLabel?:string,disabled?:boolean}){
 return <button disabled={disabled} className="switch" role="switch" aria-label={ariaLabel} aria-checked={checked} onClick={toggle}><span/>{label}</button>
}

