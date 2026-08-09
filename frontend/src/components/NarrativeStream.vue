<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import MarkdownIt from 'markdown-it'
import { game } from '../store'

const md = new MarkdownIt({ breaks: true, linkify: false })

const scroller = ref(null)
const display = ref('')      // 流式期间展示的临时文本
const finalRendered = ref('') // 回合结束后的 markdown 渲染结果

// 流式期间剥掉 markdown 残留符号，避免露出 ** 等
function stripArtifacts(text) {
  return text
    .replace(/\*\*/g, '')
    .replace(/^#{1,6}\s*/gm, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
}

watch(() => game.narrative, async (v) => {
  display.value = stripArtifacts(v)
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
})

watch(() => game.turnDone, async (v) => {
  if (v) {
    finalRendered.value = md.render(game.narrative)
    await nextTick()
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  }
})

const showStreaming = computed(() => game.streaming || !game.turnDone)
</script>

<template>
  <div ref="scroller" class="flex-1 overflow-y-auto px-6 py-8 md:px-16">
    <div class="max-w-3xl mx-auto">
      <!-- 流式：raw 文本 + 光标 -->
      <div v-if="showStreaming" class="whitespace-pre-wrap leading-relaxed text-stone-200">
        <span>{{ display }}</span><span class="caret"></span>
      </div>
      <!-- 完成后：markdown 渲染 -->
      <div v-else v-html="finalRendered" class="leading-relaxed text-stone-200 prose-narrative"></div>

      <!-- 本轮事件/笔记 -->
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
