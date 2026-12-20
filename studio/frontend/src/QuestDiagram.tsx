import {useId} from 'react'

function Controller({right = false}: {right?: boolean}) {
  return <g transform={right ? 'translate(540 0) scale(-1 1)' : undefined}>
    <ellipse className="quest-ring" cx="158" cy="75" rx="66" ry="45" transform="rotate(-13 158 75)"/>
    <path className="quest-button" d="M107 92q-27 6-22 29l10 16 15-13z"/>
    <path className="quest-shell" d="M108 85q12-15 42-15h37q36 0 37 28 1 16-21 28l-29 17-27 62q-7 15-25 14-25-1-25-21l8-60q-20-15-9-40z"/>
    <path className="quest-button" d="M112 143q9 3 20 2l-8 36q-2 8-10 6l-5-2z"/>
    <circle className="quest-button" cx="139" cy="103" r="14"/>
    <circle className="quest-shell" cx="139" cy="103" r="7"/>
    <circle className="quest-button" cx="199" cy="88" r="9"/>
    <circle className="quest-button" cx="182" cy="111" r="9"/>
    <circle className="quest-button" cx="158" cy="130" r="7"/>
    <path className="quest-vibration" d="M88 185q-8 11-5 23m-4-26q-11 14-8 30"/>
    <g className="quest-leaders" fill="none">
      <path d="M118 161H61l-17-15M92 112H65L44 97M139 103V47l-15-16M182 111h33l21 14M199 88h28l13-15"/>
      <path d={right ? 'M158 131l17 29h37l22 15M85 201H58l-14 10' : 'M85 201H58l-14 10'}/>
    </g>
  </g>
}

const annotations = [
  ['握键（侧面，中指）', '按住时该臂跟随，松开时该臂停住。'],
  ['扳机（食指）', '按住同一手的握键时，扳机控制夹爪开合。指向 VR 内的 “EXIT VR” 并扣扳机可退出。'],
  ['摇杆按下', '该臂缓慢回初始位并保持上电。注意别误按。'],
  ['A（右）/ X（左）', '按住启用精细模式。A 和 X 同按 1 秒退出 VR。'],
  ['B（右）/ Y（左）', '开始或保存录制，默认关闭。录制由 Studio 控制。'],
  ['Meta 键（右）', '打开系统菜单。'],
  ['振动', '接近关节限位、够不到、遇到奇异位形或夹爪有夹持力时会振动。请把手往回收。'],
] as const

export function QuestDiagram() {
  const title = useId()
  const markers = [[44, 146], [44, 97], [124, 27], [236, 125], [240, 73], [234, 175], [44, 211]]
  return <div className="teleop-quest">
    <svg viewBox="0 0 540 260" role="img" aria-labelledby={title}>
      <title id={title}>Meta Quest 2 左右手柄及按键位置</title>
      <Controller/><Controller right/>
      <g className="quest-face" textAnchor="middle" dominantBaseline="central">
        <text x="199" y="88">Y</text><text x="182" y="111">X</text>
        <text x="341" y="88">B</text><text x="358" y="111">A</text>
        <path d="M378 131c-5-9-9 3-3 3 3 0 4-7 6-7 3 0 4 7 1 7-2 0-3-2-4-3" fill="none" stroke="currentColor"/>
      </g>
      <g className="quest-markers" textAnchor="middle" dominantBaseline="central">
        {markers.map(([x, y], i) => <g key={i}>
          {i !== 5 && <><circle cx={x} cy={y} r="10"/><text x={x} y={y}>{i + 1}</text></>}
          <circle cx={540 - x} cy={y} r="10"/><text x={540 - x} y={y}>{i + 1}</text>
        </g>)}
      </g>
      <g className="quest-hands" textAnchor="middle">
        <text x="155" y="249">左手柄</text><text x="385" y="249">右手柄</text>
      </g>
    </svg>
    <ol className="teleop-quest-notes">{annotations.map(([label, note], i) => <li key={label}>
      <span className="channel">{i + 1}</span><div><h3>{label}</h3><p>{note}</p></div>
    </li>)}</ol>
  </div>
}
