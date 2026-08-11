<script setup>
import { ref, computed, onMounted } from 'vue'
import {
  ui, game, draft, setGameState, clientId, getSubscriptionCode,
  refreshEntitlement, isGateError, worlds, selectWorld, loadWorlds,
} from './store'
import { postSse, api } from './api'
import HomeView from './views/HomeView.vue'
import GameView from './views/GameView.vue'
import CreationWizard from './components/CreationWizard.vue'
import GenericWizard from './components/GenericWizard.vue'
import CharacterCard from './components/CharacterCard.vue'
import FreedomControl from './components/FreedomControl.vue'
import ActivationPanel from './components/ActivationPanel.vue'

const archive = ref(null)

// 开局时选中的世界决定向导与加载文案；读档/续玩时以会话自带世界为准
const loadingText = computed(() => {
  if (!ui.busy) return ''
  const name = game.state?.meta?.world_name || worlds.selected?.name
  return `正在进入${name || '世界'}…`
})

function newGame(w) { selectWorld(w); ui.view = 'create' }
function onWizardComplete(a) { archive.value = a; ui.view = 'review' }
function onCardBack() { ui.view = 'create' }

async function onCardConfirm() {
  ui.busy = true
  // 准备新回合（清空旧会话残留）。开场叙述留在 game.narrative 原位，不提前归档。
  game.streaming = true
  game.turnDone = false
  game.turnCommitted = false
  game.narrative = ''
  game.options = []
  game.notes = []
  game.event = ''
  game.lastChoice = null
  game.turns = []
  game.canUndo = false
  game.error = ''
  try {
    await postSse('/api/new-game', {
      world_id: worlds.selected?.id || 'douluo',
      archive: archive.value,
      api_key: draft.apiKey?.trim() || null,
      freedom: draft.freedom,
      client_id: clientId(),
      code: getSubscriptionCode() || null,
    }, {
      onText: (t) => { game.narrative += t },
      onDelta: (d) => {
        setGameState(d.state)
        game.options = d.options || []
        game.notes = d.notes || []
        game.event = d.event || ''
        game.canUndo = !!d.can_undo
        game.turnCommitted = true
      },
      onDone: () => { ui.view = 'game'; ui.busy = false; game.streaming = false; game.turnDone = true },
    })
  } catch (e) {
    ui.busy = false
    if (isGateError(e)) { ui.activationMsg = e.message; ui.activationOpen = true }
    else alert(e.message)
  }
}

function onContinue(save) {
  if (save) {
    // 直接恢复指定存档（从世界卡片「继续冒险」按钮触发）
    resumeGame(save.session_id)
    return
  }
  ui.view = 'game'
  ui.showSave = true
}

async function resumeGame(sessionId) {
  ui.busy = true
  game.streaming = true
  game.turnDone = false
  game.turnCommitted = false
  game.narrative = ''
  game.options = []
  game.notes = []
  game.event = ''
  game.lastChoice = null
  game.turns = []
  game.canUndo = false
  game.error = ''
  game.sessionId = sessionId
  try {
    const body = { client_id: clientId(), code: getSubscriptionCode() || null }
    const resp = await fetch('/api/resume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, session_id: sessionId }),
    })
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))
      throw new Error(err.detail || `请求失败 ${resp.status}`)
    }
    const d = await resp.json()
    setGameState(d.state)
    // 把历史回合压进 turns（GameView 展示用）
    game.turns = (d.turns || []).map(t => ({
      narrative: t.narrative || '',
      options: t.options || [],
      notes: t.notes || [],
      event: t.event || '',
      choice: t.choice || null,
      html: (t.narrative || '').replace(/<[^>]+>/g, ''),
    }))
    game.narrative = game.turns.length ? game.turns[game.turns.length - 1].narrative : ''
    game.turnDone = true
    game.turnCommitted = true
    game.streaming = false
    ui.view = 'game'
    ui.busy = false
  } catch (e) {
    ui.busy = false
    if (isGateError(e)) { ui.activationMsg = e.message; ui.activationOpen = true }
    else alert(e.message)
  }
}

onMounted(async () => {
  // 健康检查
  try { await api.health() } catch { /* 后端未启动时提示 */ }
  refreshEntitlement() // 订阅/试玩状态
  loadWorlds()         // 世界广场
})
</script>

<template>
  <div class="h-full">
    <HomeView v-if="ui.view === 'home'" @new-game="newGame" @continue="onContinue" />
    <GenericWizard v-else-if="ui.view === 'create' && worlds.selected && worlds.selected.id !== 'douluo'"
      :world="worlds.selected" @complete="onWizardComplete" />
    <CreationWizard v-else-if="ui.view === 'create'" @complete="onWizardComplete" />
    <CharacterCard v-else-if="ui.view === 'review'" :archive="archive" :world="worlds.selected"
      @confirm="onCardConfirm" @back="onCardBack" />
    <GameView v-else-if="ui.view === 'game'" />

    <!-- 右上角常驻自由度按钮：游玩全程可调，开场的字数也受它控制 -->
    <FreedomControl v-if="ui.view !== 'home'" />

    <!-- 订阅 / 激活弹窗（Home 与游戏内均可触发） -->
    <ActivationPanel />

    <!-- 加载遮罩 -->
    <div v-if="ui.busy" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center text-stone-200">
      {{ loadingText }}
    </div>
  </div>
</template>
