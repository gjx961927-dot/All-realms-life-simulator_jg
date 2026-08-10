<script setup>
import { ref, onMounted } from 'vue'
import { ui, game, draft, setGameState, clientId, refreshEntitlement, isGateError } from './store'
import { postSse, api } from './api'
import HomeView from './views/HomeView.vue'
import GameView from './views/GameView.vue'
import CreationWizard from './components/CreationWizard.vue'
import CharacterCard from './components/CharacterCard.vue'
import FreedomControl from './components/FreedomControl.vue'
import ActivationPanel from './components/ActivationPanel.vue'

const archive = ref(null)

function newGame() { ui.view = 'create' }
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
      archive: archive.value,
      api_key: draft.apiKey?.trim() || null,
      freedom: draft.freedom,
      client_id: clientId(),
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

function onContinue() {
  ui.view = 'game'
  ui.showSave = true
}

onMounted(async () => {
  // 健康检查
  try { await api.health() } catch { /* 后端未启动时提示 */ }
  refreshEntitlement() // 订阅/试玩状态
})
</script>

<template>
  <div class="h-full">
    <HomeView v-if="ui.view === 'home'" @new-game="newGame" @continue="onContinue" />
    <CreationWizard v-else-if="ui.view === 'create'" @complete="onWizardComplete" />
    <CharacterCard v-else-if="ui.view === 'review'" @confirm="onCardConfirm" @back="onCardBack" />
    <GameView v-else-if="ui.view === 'game'" />

    <!-- 右上角常驻自由度按钮：游玩全程可调，开场的字数也受它控制 -->
    <FreedomControl v-if="ui.view !== 'home'" />

    <!-- 订阅 / 激活弹窗（Home 与游戏内均可触发） -->
    <ActivationPanel />

    <!-- 加载遮罩 -->
    <div v-if="ui.busy" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center text-stone-200">
      正在开天辟地，进入斗罗大陆…
    </div>
  </div>
</template>
