import { reactive } from 'vue'
import { renderMd, stripOptionsBlock } from './md'
import { api } from './api'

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
    html: renderMd(stripOptionsBlock(narrative)),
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
  showCharacter: false,  // 角色设定面板
  busy: false,
  activationOpen: false,   // 订阅/激活弹窗
  activationMsg: '',       // 触发弹窗的原因提示（门禁 403 时的说明）
})

// ── 世界系统（平台化）─────────────────────────────
export const SITE_NAME = '万界人生模拟器'

// 世界广场数据：创作者已开发的世界 + 我创建的世界（仅作者本人可见）。
// world_summary = {id, name, desc, kind, owner, created_at, creation_schema, summary}
export const worlds = reactive({
  builtin: [],
  mine: [],
  selected: null,    // 当前选中的世界（创建/开局用）
  loading: false,
})

export async function loadWorlds() {
  worlds.loading = true
  try {
    const d = await api.worlds(clientId())
    worlds.builtin = d.builtin || []
    worlds.mine = d.mine || []
  } catch { /* 后端未启动等场景静默 */ } finally { worlds.loading = false }
}

export function selectWorld(w) {
  worlds.selected = w
}

// 世界名优先取会话状态 meta.world_name（冷启动也可用），兜底显示平台名
export function worldName(state) {
  if (state?.meta?.world_name) return state.meta.world_name
  if (worlds.selected) return worlds.selected.name
  return SITE_NAME
}

export const DEFAULT_WUHUN = '白灵藤'

// ── 订阅 / 免费试玩 ─────────────────────────────
// 浏览器身份：localStorage 持久化，服务端按此判定订阅激活状态。
// 用 crypto.randomUUID 生成（高熵，降低被猜中顶号的风险）；非安全上下文回落 Math.random。
export function clientId() {
  let id = localStorage.getItem('douluo_client_id')
  if (!id) {
    id = 'c' + (crypto?.randomUUID
      ? crypto.randomUUID().replace(/-/g, '')
      : Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2))
    localStorage.setItem('douluo_client_id', id)
  }
  return id
}

export const entitlement = reactive({
  paid: false,            // 是否在激活期内
  paidUntil: '',          // 订阅到期日（iso）
  trialUsed: 0,           // 已消耗免费试玩回合
  trialLimit: 5,          // 免费试玩总回合（后端下发的实际值）
  subscriptionCode: '',   // 激活码（领到后在对应日起 30 天内激活即可）
  loading: false,
})

// 激活码存服务器码池：一个码对应一个日期，对应日起 30 天内可激活；到期日为对应日 + 30 天。
// 前端把它存到本机 localStorage，随核心请求一起发送；激活成功后后端登记到期日镜像。
// 同一天内换设备 / 清浏览器缓存 = 重新输入同一个码即可恢复订阅。
export function getSubscriptionCode() {
  return localStorage.getItem('douluo_sub_code') || ''
}

export function setSubscriptionCode(code) {
  const v = (code || '').trim()
  entitlement.subscriptionCode = v
  if (v) localStorage.setItem('douluo_sub_code', v)
  else localStorage.removeItem('douluo_sub_code')
}

export async function refreshEntitlement() {
  entitlement.loading = true
  try {
    const d = await api.entitlement({ client_id: clientId(), code: getSubscriptionCode() })
    entitlement.paid = !!d.paid
    entitlement.paidUntil = d.paid_until || ''
    entitlement.trialUsed = d.trial_used || 0
    entitlement.trialLimit = d.trial_limit
    entitlement.subscriptionCode = getSubscriptionCode()
  } catch { /* 后端未启动等场景静默 */ } finally { entitlement.loading = false }
}

export function fmtDate(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d)) return ''
  return d.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' })
}

// 门禁 403 的提示是否来自订阅/试玩（是则前端应弹出激活面板而非普通 alert）
export function isGateError(e) {
  return /(激活|订阅|试玩)/.test(String((e && e.message) || ''))
}

// 创建向导草稿
export const draft = reactive({
  identity: '',          // 穿越者/正典重生/原创/自定义
  identityNote: '',      // 具体身份细节（穿越成谁/重生谁/自定义描述）
  name: '', gender: '男', age: 12, origin: '云溪镇',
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
