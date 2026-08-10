<script setup>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { ui, game, setGameState, draft, setFreedom } from '../store'

const emit = defineEmits(['resume'])
const saves = ref([])
const msg = ref('')
const loading = ref(false)

// 输出字数档位 1-5：控制每次选择后生成的剧情文字多少
const TIERS = [
  { value: 1, label: '精炼', chars: 200, note: '短小精悍，快节奏推进' },
  { value: 2, label: '简洁', chars: 500, note: '适度展开，节奏较快' },
  { value: 3, label: '标准', chars: 1000, note: '剧情适中 · 默认' },
  { value: 4, label: '详尽', chars: 1500, note: '细节丰富，沉浸感强' },
  { value: 5, label: '极尽', chars: 2000, note: '事无巨细，最长生成' },
]
const current = computed(() => TIERS.find(t => t.value === draft.freedom) || TIERS[2])

async function refresh() {
  try {
    const d = await api.saves()
    saves.value = d.saves || []
  } catch (e) { msg.value = e.message }
}

async function doSave() {
  if (!game.sessionId) return
  loading.value = true
  try {
    const d = await api.save(game.sessionId)
    msg.value = `已存档（回合 ${d.savepoint.turn}）`
    await refresh()
  } catch (e) { msg.value = e.message } finally { loading.value = false }
}

async function doResume(sid) {
  loading.value = true
  try {
    const d = await api.resume(sid)
    setGameState(d.state)
    ui.showSave = false
    emit('resume', { state: d.state, narrative: d.last_narrative, options: d.last_options, turns: d.turns, canUndo: d.can_undo })
  } catch (e) { msg.value = e.message } finally { loading.value = false }
}

async function doDelete(sid) {
  try {
    await api.del(sid)
    if (game.sessionId === sid) game.sessionId = null
    msg.value = '已删除'
    await refresh()
  } catch (e) { msg.value = e.message }
}

onMounted(refresh)
</script>

<template>
  <transition name="slide">
    <div v-if="ui.showSave" class="fixed inset-0 z-40 bg-black/60 flex items-center justify-center p-4" @click.self="ui.showSave = false">
      <div class="w-full max-w-md rounded-lg border border-stone-700 bg-stone-900 p-5 shadow-2xl">
        <div class="flex justify-between items-center mb-4">
          <h3 class="text-amber-200 font-semibold">存档 / 读档</h3>
          <button @click="ui.showSave = false" class="text-stone-400 hover:text-stone-200">✕</button>
        </div>

        <!-- 输出字数 / 自由度：游玩全程可调，随每次生成请求下发 -->
        <div class="mb-4 border-b border-stone-800 pb-4">
          <div class="flex items-center justify-between mb-1">
            <h4 class="text-amber-200 text-sm font-medium">📜 输出字数</h4>
            <span class="text-xs text-stone-500">当前 · {{ current().chars }}字</span>
          </div>
          <p class="text-[11px] text-stone-500 mb-2">档位越高每次生成的剧情越长、细节越丰富（可在存档面板随时调）</p>
          <div class="flex gap-1.5">
            <button v-for="t in TIERS" :key="t.value" @click="setFreedom(t.value)"
              :title="t.note"
              class="flex-1 px-1 py-1.5 rounded-lg text-center transition"
              :class="draft.freedom === t.value
                ? 'bg-amber-600 text-stone-950 font-semibold'
                : 'bg-stone-800 text-stone-300 hover:bg-stone-700'">
              {{ t.label }}<span class="block opacity-70 text-[10px]">{{ t.chars }}字</span>
            </button>
          </div>
        </div>

        <div class="flex gap-2 mb-4">
          <button @click="doSave" :disabled="loading || !game.sessionId"
            class="flex-1 px-3 py-2 rounded bg-amber-600 text-stone-950 text-sm font-medium disabled:opacity-30">
            💾 存档当前进度
          </button>
        </div>
        <p v-if="msg" class="text-xs text-amber-300 mb-2">{{ msg }}</p>

        <div class="space-y-2 max-h-64 overflow-y-auto">
          <div v-for="s in saves" :key="s.session_id"
            class="rounded border border-stone-700 p-3 bg-stone-800/50">
            <div class="flex justify-between items-start">
              <div class="text-sm">
                <span class="text-stone-100 font-medium">{{ s.name }}</span>
                <span class="text-stone-500 text-xs ml-2">魂力 {{ s.soul_level }}</span>
                <div class="text-xs text-stone-400 mt-0.5">{{ s.place }} · {{ s.date }} · 回合{{ s.turn }}</div>
              </div>
              <div class="flex gap-1 shrink-0">
                <button @click="doResume(s.session_id)" class="text-xs px-2 py-1 rounded bg-stone-700 text-stone-200 hover:bg-stone-600">继续</button>
                <button @click="doDelete(s.session_id)" class="text-xs px-2 py-1 rounded bg-red-900/60 text-red-200 hover:bg-red-800">删</button>
              </div>
            </div>
          </div>
          <p v-if="!saves.length" class="text-sm text-stone-500 py-4 text-center">还没有存档</p>
        </div>
      </div>
    </div>
  </transition>
</template>

<style>
.slide-enter-active, .slide-leave-active { transition: opacity 0.2s ease; }
.slide-enter-from, .slide-leave-to { opacity: 0; }
</style>
