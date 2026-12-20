import {useSyncExternalStore} from 'react'
import catalog from './en.json'
import diagnostics from './zh.json'
type Language='en'|'zh'
const key='yam-language'
let language:Language=localStorage.getItem(key)==='zh'?'zh':'en'
const listeners=new Set<()=>void>()
function subscribe(fn:()=>void){
 listeners.add(fn)
 return ()=>{listeners.delete(fn)}
}
function updateDocument(){
 document.documentElement.lang=language==='zh'?'zh-CN':'en'
 document.title='YAM Studio · '+(language==='zh'?'双臂标定工作站':'Dual-arm calibration')
}
updateDocument()
export function useLang(){return useSyncExternalStore(subscribe,()=>language)}
export function setLanguage(next:Language){
 language=next
 localStorage.setItem(key,language)
 updateDocument()
 listeners.forEach(fn=>fn())
}
const messages:Record<Language,Record<string,string>>={en:catalog,zh:diagnostics}
// Status messages can contain times, measurements, device IDs and multiple
// phrases. Match longest first and leave unknown diagnostics intact.
const pattern=(dict:Record<string,string>)=>new RegExp(Object.keys(dict).filter(k=>k.length>1)
 .sort((a,b)=>b.length-a.length).map(k=>k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'g')
const phrases={en:pattern(catalog),zh:pattern(diagnostics)}
export function t(value:string){
 if(language==='en'&&!/[\u3400-\u9fff]/.test(value))return value
 const dict=messages[language],phrase=value.trim()
 if(Object.hasOwn(dict,phrase))return value.replace(phrase,()=>dict[phrase])
 return value.replace(phrases[language],k=>dict[k])
}
