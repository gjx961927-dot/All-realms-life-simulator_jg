<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import MarkdownIt from 'markdown-it'
import { game } from '../store'
import { stripArtifacts } from '../md'

const md = new MarkdownIt({ breaks: true, linkify: false })

const scroller = ref(null)
const display = ref('')        // 流式期间的临时 raw 文本
const finalRendered = ref('')  // 当前回合完成后的 markdown 渲染
const showStreaming = computed(() => game.streaming || !game.turnDone)

// 距底部多少像素内视为"正在看底部"——只有在此范围内才跟随滚动。
// 玩家上翻阅读历史时绝不强制拉动，从根上消除"页面跳动"。
const PIN_THRESHOLD = 120
function pin() {
  const el = scroller.value
  if (!el) return
  if (el.scrollTop + el.clientHeight >= el.scrollHeight - PIN_THRESHOLD) {
    el.scrollTop = el.scrollHeight
  }
}

watch(() => game.narrative, async (v) => {
  display.value = stripArtifacts(v)
  // 不在流式时（undo/resume 恢复当前回合），顺手刷新 markdown 渲染
  if (!showStreaming.value) finalRendered.value = md.render(v)
  await nextTick()
  pin()
})

watch(() => game.turnDone, async (v) => {
  if (v) finalRendered.value = md.render(game.narrative)
  await nextTick()
  pin()
})

// 归档/后悔/出错后滚动位置可能变化，同样按需跟随
watch(() => [game.turns.length, game.error], async () => {
  await nextTick()
  pin()
})
</script>

<template>
  <div ref="scroller" class="flex-1 overflow-y-auto px-6 py-8 md:px-16">
    <div class="max-w-3xl mx-auto">
      <!-- 失败提示 -->
      <div v-if="game.error" class="mb-4 text-sm text-red-300 border-l-2 border-red-700 pl-3">
        ⚠️ {{ game.error }}
      </div>

      <!-- 过往回合：完整回放，文字不丢 -->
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

      <!-- 当前回合：同一位置持续渲染，生成 → 完成不重建 DOM -->
      <div v-if="game.lastChoice" class="mt-3 text-sm text-amber-200/70 border-l-2 border-amber-700/50 pl-3">
        ➤ {{ game.lastChoice }}
      </div>
      <div v-if="showStreaming" class="whitespace-pre-wrap leading-relaxed text-stone-200">
        <span>{{ display }}</span><span class="caret"></span>
      </div>
      <div v-else v-html="finalRendered" class="leading-relaxed text-stone-200 prose-narrative"></div>
      <div v-if="!showStreaming && game.event" class="mt-4 text-sm text-amber-300/80 border-l-2 border-amber-600 pl-3">
        ⚔️ 事件：{{ game.event }}
      </div>
      <div v-if="!showStreaming && game.notes.length" class="mt-3 text-sm text-stone-400 border-l-2 border-stone-600 pl-3">
        📖 笔记：{{ game.notes.join('；') }}
      </div>
    </div>
  </div>
</template>

<style>
.prose-narrative p { margin: 0.9em 0; }
.prose-narrative strong { color: #fcd34d; font-weight: 600; }
.prose-narrative em { color: #d6d3d1; }
</style>
