<script setup>
import { ref, onMounted } from 'vue'
import { ui, game, draft, setGameState, commitTurn } from './store'
import { postSse, api } from './api'
import HomeView from './views/HomeView.vue'
import GameView from './views/GameView.vue'
import CreationWizard from './components/CreationWizard.vue'
import CharacterCard from './components/CharacterCard.vue'

const archive = ref(null)

function newGame() { ui.view = 'create' }
function onWizardComplete(a) { archive.value = a; ui.view = 'review' }
function onCardBack() { ui.view = 'create' }

async function onCardConfirm() {
  ui.busy = true
  // 准备新回合（清空旧会话残留）
  game.streaming = true
  game.turnDone = false
  game.narrative = ''
  game.options = []
  game.turns = []
  game.canUndo = false
  game.error = ''
  try {
    await postSse('/api/new-game', { archive: archive.value, api_key: draft.apiKey?.trim() || null }, {
      onText: (t) => { game.narrative += t },
      onDelta: (d) => {
        setGameState(d.state)
        commitTurn({ narrative: game.narrative, options: d.options, notes: d.notes, event: d.event, choice: null })
        game.options = d.options || []
        game.canUndo = !!d.can_undo
      },
      onDone: () => { ui.view = 'game'; ui.busy = false; game.streaming = false; game.turnDone = true },
    })
  } catch (e) {
    ui.busy = false
    alert(e.message)
  }
}

function onContinue() {
  ui.view = 'game'
  ui.showSave = true
}

onMounted(async () => {
  // 健康检查
  try { await api.health() } catch { /* 后端未启动时提示 */ }
})
</script>

<template>
  <div class="h-full">
    <HomeView v-if="ui.view === 'home'" @new-game="newGame" @continue="onContinue" />
    <CreationWizard v-else-if="ui.view === 'create'" @complete="onWizardComplete" />
    <CharacterCard v-else-if="ui.view === 'review'" @confirm="onCardConfirm" @back="onCardBack" />
    <GameView v-else-if="ui.view === 'game'" />

    <!-- 加载遮罩 -->
    <div v-if="ui.busy" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center text-stone-200">
      正在开天辟地，进入斗罗大陆…
    </div>
  </div>
</template>
