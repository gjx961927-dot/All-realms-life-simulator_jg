<script setup>
import { ref } from 'vue'
import { game } from '../store'

const emit = defineEmits(['choose', 'undo'])
const freeInput = ref('')

function onFreeSubmit() {
  const text = freeInput.value.trim()
  if (!text) return
  emit('choose', text)
  freeInput.value = ''
}
</script>

<template>
  <div class="border-t border-stone-800 bg-stone-950/90 px-4 py-4">
    <div class="max-w-3xl mx-auto space-y-3">
      <!-- 选项胶囊 -->
      <div v-if="game.options.length && game.turnDone" class="flex flex-wrap gap-2">
        <button v-for="opt in game.options" :key="opt.label"
          @click="emit('choose', opt.label)"
          class="px-4 py-2 rounded-full border text-sm text-amber-100 transition text-left"
          :class="opt.recommended
            ? 'border-amber-400/90 bg-amber-900/30 hover:bg-amber-900/50'
            : 'border-amber-700/70 hover:bg-amber-900/40 hover:border-amber-500'">
          <span class="font-bold text-amber-400 mr-1">[{{ opt.label }}]</span>{{ opt.text }}
          <span v-if="opt.recommended"
            class="ml-2 text-[10px] px-1.5 py-0.5 rounded-full bg-amber-500 text-stone-950 font-semibold align-middle">系统推荐</span>
        </button>
        <!-- 后悔：退回上一回合 -->
        <button v-if="game.canUndo" @click="emit('undo')"
          class="px-4 py-2 rounded-full border border-dashed border-stone-600 text-sm text-stone-400
                 hover:border-amber-600 hover:text-amber-200 transition text-left"
          title="撤销上一次选择，回到上一回合的选项">
          ↩ 后悔
        </button>
      </div>
      <!-- 自由输入 -->
      <form @submit.prevent="onFreeSubmit" class="flex gap-2">
        <input v-model="freeInput"
          :placeholder="game.turnDone ? '输入你的行动，或：存档 / 查看笔记 / 快进到X / 切换方向…' : '世界正在书写…'"
          :disabled="!game.turnDone"
          class="flex-1 bg-stone-900 border border-stone-700 rounded px-3 py-2 text-stone-200
                 disabled:opacity-40 placeholder-stone-600" />
        <button type="submit" :disabled="!game.turnDone || !freeInput.trim()"
          class="px-4 py-2 rounded bg-amber-600 text-stone-950 font-medium disabled:opacity-30">行动</button>
      </form>
    </div>
  </div>
</template>
