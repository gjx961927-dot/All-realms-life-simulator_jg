<script setup>
import { computed, ref, watch } from 'vue'
import { game, ui, clientId } from '../store'
import { api } from '../api'

const saving = ref(false)
const toast = ref('')

// 主角名（用于过滤）
const protagonistName = computed(() => game.state?.character?.name || '')

// 从 affection keys 和 npcs keys 合并所有 NPC 名，排除主角
const npcNames = computed(() => {
  const names = new Set()
  const aff = game.state?.affection || {}
  Object.keys(aff).forEach(n => names.add(n))
  const npcs = game.state?.npcs || {}
  Object.keys(npcs).forEach(n => names.add(n))
  return Array.from(names).filter(n => n !== protagonistName.value).sort()
})

// 每个 NPC 对应的 description（从 npcs 读取，没有则为空字符串）
const npcProfiles = computed(() => {
  const npcs = game.state?.npcs || {}
  const result = {}
  for (const name of npcNames.value) {
    result[name] = npcs[name]?.description || ''
  }
  return result
})

// 编辑中的副本（深拷贝，避免直接修改 reactive state）
const edits = ref({})
function initEdits() {
  edits.value = JSON.parse(JSON.stringify(npcProfiles.value))
}
function resetEdits() {
  edits.value = {}
}

async function save() {
  if (saving.value) return
  saving.value = true
  try {
    await api.updateNpcs({
      session_id: game.sessionId,
      client_id: clientId(),
      npcs: Object.fromEntries(
        Object.entries(edits.value).map(([name, desc]) => [name, { description: desc }])
      ),
    })
    // 直接更新本地状态（不等下次 delta）
    const npcs = game.state?.npcs || {}
    for (const [name, desc] of Object.entries(edits.value)) {
      if (desc) {
        npcs[name] = { ...npcs[name], description: desc }
      } else if (npcs[name]) {
        npcs[name].description = ''
      }
    }
    toast.value = '角色设定已更新'
    setTimeout(() => { toast.value = ''; ui.showCharacter = false }, 1500)
  } catch (e) {
    toast.value = '保存失败：' + e.message
    setTimeout(() => { toast.value = '' }, 2500)
  } finally {
    saving.value = false
  }
}

// 打开弹窗时初始化编辑副本
watch(() => ui.showCharacter, (open) => {
  if (open) initEdits()
})

// 关闭弹窗（放弃未保存的编辑）
function close() {
  ui.showCharacter = false
  resetEdits()
}
</script>

<template>
  <!-- 悬浮按钮：放在状态按钮正下方，避免重叠 -->
  <button @click="ui.showCharacter = !ui.showCharacter"
    class="fixed top-[6.5rem] right-4 z-30 px-3 py-1.5 rounded-full bg-stone-800/90 border border-stone-700 text-sm text-stone-300 hover:bg-stone-700">
    {{ ui.showCharacter ? '收起 ✕' : '👥 角色' }}
  </button>

  <!-- 角色设定抽屉 -->
  <transition name="slide">
    <aside v-if="ui.showCharacter"
      class="fixed top-[8.5rem] right-4 z-20 w-80 max-h-[70vh] overflow-y-auto rounded-lg border border-stone-700 bg-stone-900/95 p-4 shadow-2xl">

      <div class="flex justify-between items-center mb-3">
        <h3 class="text-amber-200 font-semibold">角色设定</h3>
        <button @click="close" class="text-stone-400 hover:text-stone-200 text-lg leading-none">✕</button>
      </div>

      <!-- 遮罩：移动端点击外部关闭 -->
      <div @click="close" class="fixed inset-0 -z-10" />

      <!-- NPC 列表 -->
      <div v-if="npcNames.length" class="space-y-3">
        <div v-for="name in npcNames" :key="name"
          class="rounded border border-stone-700 bg-stone-800/50 p-3">
          <div class="flex justify-between items-center mb-1.5">
            <span class="text-sm font-medium text-stone-100">{{ name }}</span>
            <span class="text-[11px] text-stone-500">NPC</span>
          </div>
          <textarea
            v-model="edits[name]"
            rows="3"
            class="w-full px-2 py-1.5 rounded bg-stone-700 border border-stone-600 text-stone-100 text-xs placeholder-stone-500 resize-y focus:border-amber-500 outline-none"
            placeholder="暂无设定，输入描述…"
          ></textarea>
        </div>
      </div>
      <p v-else class="text-sm text-stone-500 py-4 text-center">暂无已知 NPC</p>

      <!-- 保存按钮 -->
      <button v-if="npcNames.length" @click="save" :disabled="saving"
        class="w-full mt-3 py-2 rounded-lg bg-amber-600 text-stone-950 text-sm font-medium hover:bg-amber-500 disabled:opacity-50 transition">
        {{ saving ? '保存中…' : '保存更改' }}
      </button>
    </aside>
  </transition>

  <!-- Toast 轻提示 -->
  <transition name="fade">
    <div v-if="toast" class="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-lg bg-emerald-800/90 text-emerald-100 text-sm shadow-lg">
      {{ toast }}
    </div>
  </transition>
</template>

<style>
.slide-enter-active, .slide-leave-active { transition: all 0.2s ease; }
.slide-enter-from, .slide-leave-to { opacity: 0; transform: translateX(20px); }
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
