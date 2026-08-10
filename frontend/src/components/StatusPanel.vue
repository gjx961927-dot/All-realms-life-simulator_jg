<script setup>
import { computed } from 'vue'
import { game, ui, worldName } from '../store'

const st = computed(() => game.state)
// 旧存档无 world_id → 视为魂兽大陆（内部 id 仍为 douluo，向后兼容）
const isDouluo = computed(() => !st.value?.meta?.world_id || st.value.meta.world_id === 'douluo')

const rings = computed(() => st.value?.soul_rings || [])
const affections = computed(() => {
  const a = st.value?.affection || {}
  return Object.entries(a).filter(([, v]) => v !== 0).sort((x, y) => y[1] - x[1])
})
const resources = computed(() => {
  const r = st.value?.resources || {}
  return Object.entries(r).filter(([, v]) => v !== 0)
})
const stats = computed(() => {
  const s = st.value?.stats || {}
  return Object.entries(s).filter(([, v]) => v !== 0)
})
const factions = computed(() => {
  const f = st.value?.faction || {}
  return Object.entries(f).filter(([, v]) => v !== 0)
})
const genericCharacter = computed(() => {
  const c = st.value?.character || {}
  return Object.entries(c)
    .filter(([, v]) => v !== '' && v !== null && v !== undefined)
    .map(([k, v]) => ({ label: k, value: Array.isArray(v) ? v.join('、') : String(v) }))
})
</script>

<template>
  <!-- 折叠按钮 -->
  <button @click="ui.showStatus = !ui.showStatus"
    class="fixed top-14 right-4 z-30 px-3 py-1.5 rounded-full bg-stone-800/90 border border-stone-700 text-sm text-stone-300 hover:bg-stone-700">
    {{ ui.showStatus ? '收起 ✕' : '☰ 状态' }}
  </button>

  <!-- 状态栏抽屉 -->
  <transition name="slide">
    <aside v-if="ui.showStatus && st"
      class="fixed top-24 right-4 z-20 w-80 max-h-[80vh] overflow-y-auto rounded-lg border border-stone-700 bg-stone-900/95 p-4 shadow-2xl">
      <h3 class="text-amber-200 font-semibold mb-3">
        <template v-if="isDouluo">{{ st.character.name }} · {{ st.character.gender }} · {{ st.character.age }}岁</template>
        <template v-else>{{ worldName(st) }}</template>
      </h3>

      <!-- 魂兽大陆专属角色字段 -->
      <dl v-if="isDouluo" class="text-xs space-y-1.5">
        <div class="flex justify-between"><dt class="text-stone-400">魂力</dt><dd class="text-amber-300 font-medium">{{ st.character.soul_level }} 级</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">武魂</dt><dd class="text-stone-100">{{ st.character.wuhun }}（{{ st.character.wuhun_type }}）</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">先天魂力</dt><dd class="text-stone-100">{{ st.character.innate_soul_power }}</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">天赋档</dt><dd class="text-stone-100">{{ st.character.talent_tier }}</dd></div>
      </dl>

      <!-- 通用世界角色字段 -->
      <dl v-else class="text-xs space-y-1.5">
        <div v-for="row in genericCharacter" :key="row.label" class="flex justify-between">
          <dt class="text-stone-400">{{ row.label }}</dt>
          <dd class="text-stone-100 text-right">{{ row.value }}</dd>
        </div>
      </dl>

      <dl class="text-xs space-y-1.5 mt-2">
        <div class="flex justify-between"><dt class="text-stone-400">所在地</dt><dd class="text-stone-100 text-right">{{ st.location.place }}</dd></div>
        <div class="flex justify-between"><dt class="text-stone-400">时间</dt><dd class="text-stone-100">{{ st.location.date }}（{{ st.location.season }}）</dd></div>
      </dl>

      <!-- 魂环（仅魂兽大陆） -->
      <template v-if="isDouluo">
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
      </template>

      <!-- 通用世界资源 / 属性 -->
      <template v-else>
        <h4 v-if="resources.length" class="text-stone-300 text-xs font-semibold mt-4 mb-1">资源</h4>
        <p v-if="resources.length" class="text-xs text-stone-200">{{ resources.map(([k, v]) => `${k}${v}`).join('、') }}</p>
        <h4 v-if="stats.length" class="text-stone-300 text-xs font-semibold mt-4 mb-1">属性</h4>
        <p v-if="stats.length" class="text-xs text-stone-200">{{ stats.map(([k, v]) => `${k}${v}`).join('、') }}</p>
        <h4 v-if="factions.length" class="text-stone-300 text-xs font-semibold mt-4 mb-1">势力声望</h4>
        <p v-if="factions.length" class="text-xs text-stone-200">{{ factions.map(([k, v]) => `${k}${v}`).join('、') }}</p>
      </template>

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
        <p v-if="isDouluo">游玩方向：{{ st.meta.direction }} · 时间线：{{ st.meta.timeline_binding }}</p>
        <p>回合 {{ st.meta.turn }} · 回溯剩余 {{ st.meta.rewind_left }} 次 · 成就 {{ st.meta.achievements.length }}</p>
      </div>
    </aside>
  </transition>
</template>

<style>
.slide-enter-active, .slide-leave-active { transition: all 0.2s ease; }
.slide-enter-from, .slide-leave-to { opacity: 0; transform: translateX(20px); }
</style>
