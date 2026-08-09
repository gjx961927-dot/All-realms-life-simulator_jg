import { reactive } from 'vue'
import { renderMd } from './md'

// 游戏会话状态（权威数据来自后端 delta 事件）
export const game = reactive({
  sessionId: null,
  state: null,        // 后端权威 state（character/rings/resources/affection...）
  narrative: '',      // 当前回合叙述（流式生长 → 完成后保留在原位）
  streaming: false,   // 是否正在流式输出
  options: [],        // 当前回合选项 [{label, text}]
  notes: [],          // 当前回合笔记（delta 设置，归档时随回合记录保存）
  event: '',          // 当前回合事件
  lastChoice: null,   // 当前回合由哪个选项发起
  turns: [],          // 已归档的过往回合 [{narrative, html, options, notes, event, choice}]
  canUndo: false,     // 是否可"后悔"（回到上一回合）
  error: '',          // 上次失败的提示（渲染在叙述流顶部）
  turnDone: false,    // 本轮是否可操作
  turnCommitted: false, // 后端已确认本回合落账（收到 delta/恢复时置 true，提交时置 false）
})

// 归档一个回合：把已完成回合压进 turns（文字不丢），并清空当前回合区。
// 在【新回合开始前】调用（submit），而不是 delta 时——这样当前回合的 DOM 全程
// 不重建，生成/完成切换不产生页面跳动。
export function commitTurn({ narrative, options, notes, event, choice }) {
  game.turns.push({
    narrative,
    options: options || [],
    notes: notes || [],
    event: event || '',
    choice: choice || null,
    html: renderMd(narrative),
  })
  game.narrative = ''
  game.notes = []
  game.event = ''
  game.lastChoice = null
  game.turnCommitted = false
}

export const ui = reactive({
  view: 'home',       // home | create | review | game
  showStatus: false,  // 状态栏展开
  showSave: false,    // 存档面板
  busy: false,
})

// 创建向导草稿
export const draft = reactive({
  identity: '',          // 穿越者/原著重生/原创/自定义
  identityNote: '',      // 具体身份细节（穿越成谁/重生谁/自定义描述）
  name: '', gender: '男', age: 12, origin: '诺丁城',
  background: '', family: '', secret: '',
  traits: '', personality: '', desire: 5,
  talentTier: '', innateSoulPower: null,
  wuhun: '', wuhunType: '器武魂', developmentDirection: '强攻系',
  specialItems: [],
  direction: '自由/综合向', timelineBinding: '半绑定',
  // BYOK：玩家自带 DeepSeek Key，仅存本浏览器，随请求单独发送（不进存档/提示词）
  apiKey: localStorage.getItem('douluo_api_key') || '',
  // 自由度档位 1-5：控制每回合叙述字数（200~2000），随每次生成请求下发
  freedom: Number(localStorage.getItem('douluo_freedom')) || 3,
})

export function saveApiKey(k) {
  draft.apiKey = k
  localStorage.setItem('douluo_api_key', k)
}

export function setFreedom(v) {
  draft.freedom = v
  localStorage.setItem('douluo_freedom', String(v))
}

export function setGameState(state) {
  game.state = state
  if (state?.meta?.session_id) game.sessionId = state.meta.session_id
}
