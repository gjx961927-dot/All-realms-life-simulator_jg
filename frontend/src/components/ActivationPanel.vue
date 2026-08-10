<script setup>
import { ref } from 'vue'
import { api } from '../api'
import { ui, clientId, entitlement, fmtDate } from '../store'

const code = ref('')
const busy = ref(false)
const msg = ref('')      // 错误提示
const okMsg = ref('')    // 成功提示

function close() {
  if (busy.value) return
  ui.activationOpen = false
  ui.activationMsg = ''
}

async function submit() {
  const c = code.value.trim()
  if (!c || busy.value) return
  busy.value = true
  msg.value = ''
  okMsg.value = ''
  try {
    const d = await api.activate({ code: c, client_id: clientId() })
    entitlement.paid = true
    entitlement.paidUntil = d.paid_until
    entitlement.trialUsed = 0
    code.value = ''
    okMsg.value = `激活成功！订阅至 ${fmtDate(d.paid_until)}，可无限游玩。`
  } catch (e) {
    msg.value = e.message
  } finally {
    busy.value = false
  }
}

const trialLeft = () => Math.max(0, entitlement.trialLimit - entitlement.trialUsed)
</script>

<template>
  <div v-if="ui.activationOpen" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center px-4"
    @click.self="close">
    <div class="w-full max-w-sm rounded-xl border border-stone-700 bg-stone-900 p-5 shadow-2xl">
      <div class="flex items-center justify-between mb-4">
        <h2 class="font-medium text-amber-200">订阅 / 激活码</h2>
        <button @click="close" class="text-stone-500 hover:text-stone-300 text-lg leading-none">✕</button>
      </div>

      <!-- 当前状态 -->
      <div class="text-sm mb-4">
        <p v-if="entitlement.paid" class="text-emerald-400">
          ✓ 已订阅 · 无限游玩（至 {{ fmtDate(entitlement.paidUntil) }}）
        </p>
        <p v-else class="text-stone-300">
          免费试玩中 · 剩余 {{ trialLeft() }} / {{ entitlement.trialLimit }} 回合
        </p>
      </div>

      <!-- 触发原因 -->
      <p v-if="ui.activationMsg" class="text-xs text-amber-300/90 bg-amber-950/40 border border-amber-800/40 rounded p-2 mb-3">
        {{ ui.activationMsg }}
      </p>

      <p class="text-xs text-stone-400 leading-relaxed mb-4">
        本站 1 元/月无限游玩。在爱发电订阅后可领取<strong class="text-stone-300">激活码</strong>，
        一个激活码激活 30 天（可叠加）。支持作者，解锁全部剧情。
      </p>

      <input v-model="code" @keyup.enter="submit" :disabled="busy"
        placeholder="粘贴激活码，如 ABC4-DEF1-2345"
        class="w-full mb-3 px-3 py-2 rounded-md bg-stone-800 border border-stone-600 text-stone-100 placeholder-stone-500 focus:border-amber-500 outline-none" />

      <p v-if="okMsg" class="text-xs text-emerald-400 mb-3">{{ okMsg }}</p>
      <p v-if="msg" class="text-xs text-red-400 mb-3">{{ msg }}</p>

      <button @click="submit" :disabled="busy"
        class="w-full py-2.5 rounded-lg bg-amber-600 text-stone-950 font-medium hover:bg-amber-500 disabled:opacity-50 transition">
        {{ busy ? '激活中…' : '激活' }}
      </button>
      <p class="text-[11px] text-stone-600 mt-3 text-center">
        激活码不会泄露你的设备信息，仅用于标记本浏览器已订阅。
      </p>
    </div>
  </div>
</template>
