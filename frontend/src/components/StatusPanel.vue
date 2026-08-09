<script setup>
import { computed } from 'vue'
import { game, ui } from '../store'

const st = computed(() => game.state)
const rings = computed(() => st.value?.soul_rings || [])
const affections = computed(() => {
  const a = st.value?.affection || {}
  return Object.entries(a).filter(([, v]) => v !== 0).sort((x, y) => y[1] - x[1])
})
</script>

<template>
  <!-- 折叠按钮 -->
  <button @click="ui.showStatus = !ui.showStatus"
    class="fixed top-4 right-4 z-30 px-3 py-1.5 rounded-full bg-stone-800/90 border border-stone-700 text-sm text-stone-300 hover:bg-stone-700">
    {{ ui.showStatus ? '收起 ✕' : '☰ 状态' }}
  </button>

  <!-- 状态栏抽屉 -->
  <transition name="slide">
    <aside v-if="ui.showStatus && st"
      class="fixed top-14 right-4 z-20 w-80 max-h-[80vh] overflow-y-auto rounded-lg border border-stone-700 bg-stone-900/95 p-4 shadow-2xl">
      <h3 class="text-amber-200 font-semibold mb-3">{{ st.character.name }} · {{ st.character.gender }} · {{ st.character.age }}岁</h3>
      <dl class="text-xs space-y-1.5">
        <div class="flex justify-between"><dt class="text-stone-400">魂力</dt><dd class="text-amber-300 font-medium">{{ st.character.soul_level }} 级</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">武魂</dt><dd class="text-stone-100">{{ st.character.wuhun }}（{{ st.character.wuhun_type }}）</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">先天魂力</dt><dd class="text-stone-100">{{ st.character.innate_soul_power }}</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">天赋档</dt><dd class="text-stone-100">{{ st.character.talent_tier }}</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">所在地</dt><dd class="text-stone-100 text-right">{{ st.location.place }}</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">时间</dt><dd class="text-stone-100">{{ st.location.date }}（{{ st.location.season }}）</dd></div>
      </dl>

      <h4 class="text-stone-300 text-xs font-semibold mt-4 mb-1">魂环配置</h4>
      <div v-if="rings.length" class="text-xs space-y-1">
        <div v-for="r in rings" :key="r.slot" class="text-stone-200">
          第{{ r.slot }}环 · {{ r.years }}年 · {{ r.beast }}
          <span class="text-stone-500">（{{ r.skill }}）</span>
        </div>
      </div>
      <p v-else class="text-xs text-stone-500">无魂环——突破大阶位后需猎杀魂兽获取</p>

      <h4 class="text-stone-300 text-xs font-semibold mt-4 mb-1">财富</h4>
      <p class="text-xs text-stone-200">{{ st.resources.gold }} 金 / {{ st.resources.silver }} 银 / {{ st.resources.copper }} 铜</p>

      <h4 class="text-stone-300 text-xs font-semibold mt-4 mb-1">好感度</h4>
      <div v-if="affections.length" class="text-xs space-y-0.5">
        <div v-for="[name, val] in affections" :key="name" class="flex justify-between">
          <span class="text-stone-300">{{ name }}</span>
          <span :class="val >= 0 ? 'text-emerald-400' : 'text-red-400'">{{ val > 0 ? '+' : '' }}{{ val }}</span>
        </div>
      </div>
      <p v-else class="text-xs text-stone-500">暂无变化的好感</p>

      <h4 class="text-stone-300 text-xs font-semibold mt-4 mb-1">道具</h4>
      <p class="text-xs text-stone-200">{{ st.inventory.length ? st.inventory.join('、') : '无' }}</p>

      <h4 class="text-stone-300 text-xs font-semibold mt-4 mb-1">笔记</h4>
      <div v-if="st.notes.length" class="text-xs space-y-0.5">
        <p v-for="(n, i) in st.notes" :key="i" class="text-stone-300">· {{ n }}</p>
      </div>
      <p v-else class="text-xs text-stone-500">暂无</p>

      <div class="mt-4 pt-3 border-t border-stone-700 text-[11px] text-stone-500 space-y-0.5">
        <p>游玩方向：{{ st.meta.direction }} · 时间线：{{ st.meta.timeline_binding }}</p>
        <p>回合 {{ st.meta.turn }} · 回溯剩余 {{ st.meta.rewind_left }} 次 · 成就 {{ st.meta.achievements.length }}</p>
      </div>
    </aside>
  </transition>
</template>

<style>
.slide-enter-active, .slide-leave-active { transition: all 0.2s ease; }
.slide-enter-from, .slide-leave-to { opacity: 0; transform: translateX(20px); }
</style>
