import {jsxDEV as create} from 'react/jsx-dev-runtime'
import {localize} from './jsx-runtime'
export {Fragment,type JSX} from 'react/jsx-dev-runtime'
export const jsxDEV:typeof create=(type,props,...args)=>create(type,localize(props),...args)
