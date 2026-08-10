<script setup>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { ui, entitlement, refreshEntitlement, fmtDate } from '../store'

const emit = defineEmits(['newGame', 'continue'])
const sessions = ref([])

const statusText = computed(() => {
  if (entitlement.loading) return '加载中…'
  if (entitlement.paid) return `已订阅 · 无限游玩（至 ${fmtDate(entitlement.paidUntil)}）`
  const left = Math.max(0, entitlement.trialLimit - entitlement.trialUsed)
  return `免费试玩中 · 剩余 ${left} 回合 · 1元/月无限玩`
})

onMounted(async () => {
  refreshEntitlement()
  try { const d = await api.saves(); sessions.value = d.saves || [] } catch {}
})
</script>

<template>
  <div class="h-full flex flex-col items-center justify-center px-6 text-center">
    <div class="max-w-lg">
      <h1 class="text-3xl md:text-4xl font-bold text-amber-200 mb-6 tracking-wide">斗罗大陆人生模拟器</h1>
      <p class="text-stone-400 leading-relaxed mb-10 text-sm md:text-base">
        斗罗大陆，实力为尊。但今天，我们不从六岁觉醒武魂开始——你此刻站在哪里，由你决定。<br/>
        你是误入此地的异乡人？是重活一次的旧日之魂？还是这片大陆上原本就有的、却从未被史书记载过的人？<br/>
        告诉我想成为谁，然后我们开始。
      </p>

      <div class="space-y-3">
        <button @click="emit('newGame')"
          class="w-full py-3 rounded-lg bg-amber-600 text-stone-950 font-medium hover:bg-amber-500 transition">
          开始新游戏
        </button>
        <button v-if="sessions.length" @click="emit('continue')"
          class="w-full py-3 rounded-lg border border-stone-600 text-stone-300 hover:bg-stone-800 transition">
          继续游戏 / 读档
        </button>
      </div>

      <p v-if="sessions.length" class="text-xs text-stone-500 mt-6">
        已有存档：{{ sessions.map(s => `${s.name}(魂力${s.soul_level})`).join('、') }}
      </p>

      <!-- 订阅 / 免费试玩状态 -->
      <button @click="ui.activationOpen = true"
        class="mt-6 text-xs text-stone-400 hover:text-amber-300 transition">
        💳 订阅 / 激活码
      </button>
      <p class="text-[11px] text-stone-600 mt-1">{{ statusText }}</p>
    </div>
  </div>
</template>
