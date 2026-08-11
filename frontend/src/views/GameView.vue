<script setup>
import { game, ui, draft, commitTurn, clientId, getSubscriptionCode, isGateError, worldName } from '../store'
import { postSse, api } from '../api'
import { renderMd, stripOptionsBlock } from '../md'
import NarrativeStream from '../components/NarrativeStream.vue'
import OptionsBar from '../components/OptionsBar.vue'
import StatusPanel from '../components/StatusPanel.vue'
import SavePanel from '../components/SavePanel.vue'
import CharacterPanel from '../components/CharacterPanel.vue'

function setState(state) {
  game.state = state
  if (state?.meta?.session_id) game.sessionId = state.meta.session_id
}

// 后端返回的 turns 不含渲染后的 html，此处补齐（剥掉 AI 自带的选项块，与当前回合显示一致）
function hydrateTurns(turns) {
  return (turns || []).map(t => ({ ...t, html: renderMd(stripOptionsBlock(t.narrative)) }))
}

// 后端 turns 末尾是"当前回合"，前段才是已归档的过往回合（resume/undo 恢复显示用）
function splitTurns(bt) {
  const archived = hydrateTurns(bt.slice(0, -1))
  const cur = bt[bt.length - 1] || null
  return { archived, cur }
}

function submit(action) {
  if (game.streaming || !game.sessionId) return
  // 在【新回合开始前】归档上一回合：叙述不丢，且当前回合 DOM 全程不重建（防页面跳动）。
  // 只有后端确认过落账（turnCommitted）的回合才归档——失败/中断的残篇不归档，避免前后端回合列表分叉。
  if (game.turnCommitted && game.narrative.trim()) {
    commitTurn({ narrative: game.narrative, options: game.options, notes: game.notes, event: game.event, choice: game.lastChoice })
  }
  game.lastChoice = action
  game.streaming = true
  game.turnDone = false
  game.turnCommitted = false // 等后端 delta 确认后才可归档
  game.narrative = ''
  game.options = []
  game.notes = []   // 清除上一回合残留，防止失败后带着旧 event/notes 归档
  game.event = ''
  game.error = ''

  postSse('/api/act', {
    session_id: game.sessionId, action,
    api_key: draft.apiKey?.trim() || null,
    freedom: draft.freedom,
    client_id: clientId(),
    code: getSubscriptionCode() || null,
  }, {
    onText: (t) => { game.narrative += t },
    onDelta: (d) => {
      setState(d.state)
      game.options = d.options || []
      game.notes = d.notes || []
      game.event = d.event || ''
      game.canUndo = !!d.can_undo
      game.turnCommitted = true // 后端已把本回合写入 turns/历史
    },
    onDone: () => { game.streaming = false; game.turnDone = true },
  }).catch((e) => {
    game.streaming = false
    game.turnDone = true
    game.error = e.message
    if (isGateError(e)) { ui.activationMsg = e.message; ui.activationOpen = true }
    else alert(e.message)
  })
}

// "后悔"：退回上一回合，状态/选项/叙述全部还原（后端不调 AI，即时返回）。
// 复用 streaming 锁防止双击并发（否则两个在途 undo 各弹一层，一次点击退回两回合）。
async function undo() {
  if (game.streaming || !game.sessionId || !game.canUndo) return
  game.streaming = true
  game.turnDone = false
  try {
    const d = await api.undo(game.sessionId)
    const { archived, cur } = splitTurns(d.turns)
    setState(d.state)
    game.turns = archived
    game.narrative = cur ? cur.narrative : ''
    game.lastChoice = cur ? (cur.choice || null) : null
    game.options = d.options || []
    game.notes = cur ? (cur.notes || []) : []
    game.event = cur ? (cur.event || '') : ''
    game.canUndo = !!d.can_undo
    game.error = ''
    game.turnCommitted = true // 恢复出的当前回合是完整已落账回合，可再次提交
  } catch (e) {
    game.error = e.message
    alert(e.message)
  } finally {
    game.streaming = false
    game.turnDone = true
  }
}

function onResume(payload) {
  const { archived, cur } = splitTurns(payload.turns)
  setState(payload.state)
  game.turns = archived
  game.narrative = cur ? cur.narrative : ''
  game.lastChoice = cur ? (cur.choice || null) : null
  game.options = payload.options || []
  game.notes = cur ? (cur.notes || []) : []
  game.event = cur ? (cur.event || '') : ''
  game.canUndo = !!payload.canUndo
  game.error = ''
  game.turnCommitted = true // 恢复出的当前回合是完整回合
  game.turnDone = true
  game.streaming = false
}
</script>

<template>
  <div class="h-full flex flex-col">
    <!-- 顶栏（右侧留出右上角常驻的自由度按钮位置） -->
    <!-- pr-40：为右上角常驻的自由度按钮（约130px）预留空间，避免遮挡魂力等级读数 -->
    <header class="flex items-center justify-between px-4 py-2 border-b border-stone-800 bg-stone-950/80 pr-40">
      <button @click="ui.showSave = true" class="text-sm text-stone-400 hover:text-amber-300">💾 存档/读档</button>
      <h1 class="text-sm text-stone-300 tracking-widest">{{ worldName(game.state) }}</h1>
      <span class="text-sm text-stone-500 w-20 text-right">
        <template v-if="!game.state?.meta?.world_id || game.state.meta.world_id === 'douluo'">
          {{ game.state?.character?.soul_level ?? '—' }}级
        </template>
        <template v-else>第{{ game.state?.meta?.turn ?? '—' }}回合</template>
      </span>
    </header>

    <!-- 叙事流 -->
    <NarrativeStream />

    <!-- 选项与输入 -->
    <OptionsBar @choose="submit" @undo="undo" />

    <!-- 折叠状态栏 + 角色设定 + 存档面板 -->
    <StatusPanel />
    <CharacterPanel />
    <SavePanel @resume="onResume" />
  </div>
</template>
