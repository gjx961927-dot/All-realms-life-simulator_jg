<script setup>
import { computed } from 'vue'
import { draft } from '../store'

const emit = defineEmits(['confirm', 'back'])

const TALENT_NOTE = {
  '凡人档': '先天 1-3 · 前期吃瘪，逆袭感最强',
  '普通魂师档': '先天 4-6 · 蓝银草品质上下',
  '天才档': '先天 7-9 · 顶级武魂级别',
  '怪物档': '先天 9-10 · 慎选，开局不超原著顶级天才范围',
}

const card = computed(() => ({
  name: draft.name || '无名',
  gender: draft.gender,
  age: draft.age,
  identity: draft.identity + (draft.identityNote ? `（${draft.identityNote}）` : ''),
  wuhun: `${draft.wuhun || '蓝银草'}（${draft.wuhunType}）`,
  innate: draft.innateSoulPower ?? '—',
  talent: draft.talentTier ? `${draft.talentTier} · ${TALENT_NOTE[draft.talentTier]}` : '未选',
  direction: draft.developmentDirection,
  origin: `${draft.origin} · ${draft.background || '平民'}`,
  family: draft.family || '—',
  secret: draft.secret || '无',
  traits: draft.traits || '—',
  personality: draft.personality || '—',
  desire: draft.desire,
  playDirection: draft.direction,
  binding: draft.timelineBinding,
  gold: draft.gold ?? '按出身',
  items: draft.specialItems || '无',
}))
</script>

<template>
  <div class="max-w-xl mx-auto px-4 py-8">
    <div class="rounded-lg border border-amber-800/60 bg-stone-900/80 p-6 shadow-2xl">
      <h2 class="text-center text-2xl font-bold text-amber-200 mb-1">角色档案卡</h2>
      <p class="text-center text-sm text-stone-500 mb-6">确认后，你的斗罗大陆之行正式开始</p>
      <dl class="space-y-2 text-sm">
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">姓名</dt><dd class="text-stone-100">{{ card.name }}（{{ card.gender }}，{{ card.age }}岁）</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">身份</dt><dd class="text-stone-100 text-right">{{ card.identity }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">武魂</dt><dd class="text-stone-100">{{ card.wuhun }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">天赋</dt><dd class="text-stone-100 text-right">{{ card.talent }}，先天魂力 {{ card.innate }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">发展方向</dt><dd class="text-stone-100">{{ card.direction }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">出身</dt><dd class="text-stone-100 text-right">{{ card.origin }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">家庭</dt><dd class="text-stone-100 text-right">{{ card.family }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">执念/秘密</dt><dd class="text-stone-100 text-right">{{ card.secret }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">外貌</dt><dd class="text-stone-100 text-right">{{ card.traits }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">性格</dt><dd class="text-stone-100 text-right">{{ card.personality }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">变强渴望</dt><dd class="text-stone-100">{{ card.desire }}/10</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">游玩方向</dt><dd class="text-stone-100">{{ card.playDirection }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">时间线绑定</dt><dd class="text-stone-100">{{ card.binding }}</dd></div>
        <div class="flex justify-between border-b border-stone-800 pb-2"><dt class="text-stone-400">初始财富</dt><dd class="text-stone-100">{{ card.gold }} 金魂币</dd></div>
        <div class="flex justify-between pb-2"><dt class="text-stone-400">特殊物品</dt><dd class="text-stone-100 text-right">{{ card.items }}</dd></div>
      </dl>
      <div class="mt-8 flex gap-3">
        <button @click="emit('back')" class="flex-1 px-4 py-2 rounded bg-stone-800 text-stone-300">返回修改</button>
        <button @click="emit('confirm')" class="flex-1 px-4 py-2 rounded bg-amber-600 text-stone-950 font-medium">确认，开始游戏</button>
      </div>
    </div>
  </div>
</template>
