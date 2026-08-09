<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { game } from '../store'
import { stripArtifacts } from '../md'

const scroller = ref(null)
const display = ref('')      // 流式期间展示的临时文本

// 流式期间剥掉 markdown 残留符号
watch(() => game.narrative, async (v) => {
  display.value = stripArtifacts(v)
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
})

// 回合入档 / 结束 / 后悔回退后，滚动到底部
watch(() => [game.turnDone, game.turns.length, game.error], async () => {
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
})

const showStreaming = computed(() => game.streaming || !game.turnDone)
</script>

<template>
  <div ref="scroller" class="flex-1 overflow-y-auto px-6 py-8 md:px-16">
    <div class="max-w-3xl mx-auto">
      <!-- 失败提示 -->
      <div v-if="game.error" class="mb-4 text-sm text-red-300 border-l-2 border-red-700 pl-3">
        ⚠️ {{ game.error }}
      </div>

      <!-- 已完成的回合：完整回放，文字不丢 -->
      <template v-for="(t, i) in game.turns" :key="i">
        <div v-html="t.html" class="leading-relaxed text-stone-200 prose-narrative"></div>
        <div v-if="t.choice" class="mt-3 text-sm text-amber-200/70 border-l-2 border-amber-700/50 pl-3">
          ➤ {{ t.choice }}
        </div>
        <div v-if="t.event" class="mt-4 text-sm text-amber-300/80 border-l-2 border-amber-600 pl-3">
          ⚔️ 事件：{{ t.event }}
        </div>
        <div v-if="t.notes && t.notes.length" class="mt-3 text-sm text-stone-400 border-l-2 border-stone-600 pl-3">
          📖 笔记：{{ t.notes.join('；') }}
        </div>
      </template>

      <!-- 当前回合：流式 raw 文本 + 光标 -->
      <div v-if="showStreaming" class="whitespace-pre-wrap leading-relaxed text-stone-200">
        <span>{{ display }}</span><span class="caret"></span>
      </div>
    </div>
  </div>
</template>

<style>
.prose-narrative p { margin: 0.9em 0; }
.prose-narrative strong { color: #fcd34d; font-weight: 600; }
.prose-narrative em { color: #d6d3d1; }
</style>
