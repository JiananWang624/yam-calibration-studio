// Translate presentation strings at JSX creation, not in the DOM. React
// owns all nodes. Values, keys, callbacks and control payloads stay intact.
import {jsx as single,jsxs as multiple} from 'react/jsx-runtime'
import {t} from './index'
export {Fragment,type JSX} from 'react/jsx-runtime'
export function localize(props:unknown){
 if(!props||typeof props!=='object')return props
 const source=props as Record<string,unknown>
 if(source.translate==='no')return props
 const out={...source}
 for(const key of ['title','aria-label','alt','placeholder']){
   const value=source[key]
   if(typeof value==='string')out[key]=t(value)
 }
 const children=source.children
 if(typeof children==='string')out.children=t(children)
 else if(Array.isArray(children)&&children.some(c=>typeof c==='string'))
   out.children=children.map(c=>typeof c==='string'?t(c):c)
 return out
}
export const jsx:typeof single=(type,props,key)=>single(type,localize(props),key)
export const jsxs:typeof multiple=(type,props,key)=>multiple(type,localize(props),key)
