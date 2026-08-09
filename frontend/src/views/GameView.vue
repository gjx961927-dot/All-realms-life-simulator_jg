<script setup>
import { game, ui, draft, commitTurn } from '../store'
import { postSse, api } from '../api'
import { renderMd } from '../md'
import NarrativeStream from '../components/NarrativeStream.vue'
import OptionsBar from '../components/OptionsBar.vue'
import StatusPanel from '../components/StatusPanel.vue'
import SavePanel from '../components/SavePanel.vue'

function setState(state) {
  game.state = state
  if (state?.meta?.session_id) game.sessionId = state.meta.session_id
}

// 后端返回的 turns 不含渲染后的 html，此处补齐
function hydrateTurns(turns) {
  return (turns || []).map(t => ({ ...t, html: renderMd(t.narrative) }))
}

function submit(action) {
  if (game.streaming || !game.sessionId) return
  game.streaming = true
  game.turnDone = false
  game.narrative = ''
  game.options = []
  game.error = ''

  postSse('/api/act', { session_id: game.sessionId, action, api_key: draft.apiKey?.trim() || null }, {
    onText: (t) => { game.narrative += t },
    onDelta: (d) => {
      setState(d.state)
      // 文字不丢：叙述生成完立刻压进回合记录，下一回合不再覆盖
      commitTurn({ narrative: game.narrative, options: d.options, notes: d.notes, event: d.event, choice: action })
      game.options = d.options || []
      game.canUndo = !!d.can_undo
    },
    onDone: () => { game.streaming = false; game.turnDone = true },
  }).catch((e) => {
    game.streaming = false
    game.turnDone = true
    game.error = e.message
    alert(e.message)
  })
}

// "后悔"：退回上一回合，状态/选项/叙述全部还原（后端不调 AI，即时返回）
async function undo() {
  if (game.streaming || !game.sessionId || !game.canUndo) return
  try {
    const d = await api.undo(game.sessionId)
    setState(d.state)
    game.turns = hydrateTurns(d.turns)
    game.options = d.options || []
    game.narrative = ''
    game.canUndo = !!d.can_undo
    game.error = ''
    game.turnDone = true
    game.streaming = false
  } catch (e) { alert(e.message) }
}

function onResume(payload) {
  setState(payload.state)
  game.turns = hydrateTurns(payload.turns)
  game.narrative = ''
  game.options = payload.options || []
  game.canUndo = !!payload.canUndo
  game.error = ''
  game.turnDone = true
  game.streaming = false
}
</script>

<template>
  <div class="h-full flex flex-col">
    <!-- 顶栏 -->
    <header class="flex items-center justify-between px-4 py-2 border-b border-stone-800 bg-stone-950/80">
      <button @click="ui.showSave = true" class="text-sm text-stone-400 hover:text-amber-300">💾 存档/读档</button>
      <h1 class="text-sm text-stone-300 tracking-widest">斗罗大陆人生模拟器</h1>
      <span class="text-sm text-stone-500 w-20 text-right">
        {{ game.state?.character?.soul_level ?? '—' }}级
      </span>
    </header>

    <!-- 叙事流 -->
    <NarrativeStream />

    <!-- 选项与输入 -->
    <OptionsBar @choose="submit" @undo="undo" />

    <!-- 折叠状态栏 + 存档面板 -->
    <StatusPanel />
    <SavePanel @resume="onResume" />
  </div>
</template>
