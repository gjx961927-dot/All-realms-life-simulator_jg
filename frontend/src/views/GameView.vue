<script setup>
import { game, ui, draft } from '../store'
import { postSse } from '../api'
import NarrativeStream from '../components/NarrativeStream.vue'
import OptionsBar from '../components/OptionsBar.vue'
import StatusPanel from '../components/StatusPanel.vue'
import SavePanel from '../components/SavePanel.vue'

function submit(action) {
  if (game.streaming || !game.sessionId) return
  game.streaming = true
  game.turnDone = false
  game.narrative = ''
  game.options = []
  game.notes = []
  game.event = ''

  postSse('/api/act', { session_id: game.sessionId, action, api_key: draft.apiKey?.trim() || null }, {
    onText: (t) => { game.narrative += t },
    onDelta: (d) => {
      setState(d.state)
      game.options = d.options || []
      game.notes = d.notes || []
      game.event = d.event || ''
    },
    onDone: () => { game.streaming = false; game.turnDone = true },
  }).catch((e) => {
    game.streaming = false
    game.turnDone = true
    game.narrative = `⚠️ ${e.message}`
    alert(e.message)
  })
}

function setState(state) {
  game.state = state
  if (state?.meta?.session_id) game.sessionId = state.meta.session_id
}

function onResume(payload) {
  setState(payload.state)
  game.narrative = payload.narrative || ''
  game.options = payload.options || []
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
    <OptionsBar @choose="submit" />

    <!-- 折叠状态栏 + 存档面板 -->
    <StatusPanel />
    <SavePanel @resume="onResume" />
  </div>
</template>
