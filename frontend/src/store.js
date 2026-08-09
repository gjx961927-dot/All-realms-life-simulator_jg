import { reactive } from 'vue'

// 游戏会话状态（权威数据来自后端 delta 事件）
export const game = reactive({
  sessionId: null,
  state: null,        // 后端权威 state（character/rings/resources/affection...）
  narrative: '',      // 当前回合完整叙述
  streaming: false,   // 是否正在流式输出
  options: [],        // 当前可用选项 [{label, text}]
  notes: [],          // 本轮新笔记
  event: '',          // 本轮随机事件
  turnDone: false,    // 本轮是否可操作
})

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
})

export function saveApiKey(k) {
  draft.apiKey = k
  localStorage.setItem('douluo_api_key', k)
}

export function setGameState(state) {
  game.state = state
  if (state?.meta?.session_id) game.sessionId = state.meta.session_id
}
