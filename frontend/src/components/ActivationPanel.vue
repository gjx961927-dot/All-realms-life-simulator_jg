<script setup>
import { ref, watch } from 'vue'
import { api } from '../api'
import { ui, clientId, entitlement, refreshEntitlement, setSubscriptionToken, fmtDate, fmtToken } from '../store'

const mode = ref('code')      // code=输激活码 ｜ restore=输订阅凭证(换设备恢复)
const code = ref('')
const token = ref('')
const busy = ref(false)
const msg = ref('')            // 错误提示
const okMsg = ref('')          // 成功提示
const copied = ref(false)

function close() {
  if (busy.value) return
  ui.activationOpen = false
  ui.activationMsg = ''
  msg.value = ''
  okMsg.value = ''
  copied.value = false
}

// 打开弹窗时重新拉取订阅/试玩状态：门禁 403 后试玩次数已变化，避免展示过期数字
watch(() => ui.activationOpen, (open) => {
  if (open) {
    msg.value = ''
    okMsg.value = ''
    refreshEntitlement()
  }
})

function switchMode(m) {
  if (busy.value) return
  mode.value = m
  msg.value = ''
  okMsg.value = ''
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
    setSubscriptionToken(d.subscription_token || '')
    ui.activationMsg = ''
    code.value = ''
    okMsg.value = `激活成功！订阅至 ${fmtDate(d.paid_until)}。请复制下方订阅凭证，换设备时用它恢复。`
  } catch (e) {
    msg.value = e.message
  } finally {
    busy.value = false
  }
}

async function restore() {
  const t = token.value.trim()
  if (!t || busy.value) return
  busy.value = true
  msg.value = ''
  okMsg.value = ''
  try {
    const d = await api.restore({ token: t, client_id: clientId() })
    entitlement.paid = true
    entitlement.paidUntil = d.paid_until
    entitlement.trialUsed = 0
    setSubscriptionToken(d.subscription_token || '')
    ui.activationMsg = ''
    token.value = ''
    okMsg.value = `订阅已恢复到本设备！订阅至 ${fmtDate(d.paid_until)}。`
  } catch (e) {
    msg.value = e.message
  } finally {
    busy.value = false
  }
}

async function copyToken() {
  const t = entitlement.subscriptionToken
  if (!t) return
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(t)
      copied.value = true
      setTimeout(() => (copied.value = false), 1500)
      return
    }
    throw new Error('no-clipboard-api')
  } catch {
    // 降级：选中文本 + execCommand 复制（非 https / 权限受限等旧环境）
    try {
      const ta = document.createElement('textarea')
      ta.value = t
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(ta)
      if (ok) {
        copied.value = true
        setTimeout(() => (copied.value = false), 1500)
        return
      }
    } catch { /* 两种方式都失败则走下方明确提示 */ }
    msg.value = '自动复制失败，请长按凭证文字手动复制后保存'
  }
}

const trialLeft = () => Math.max(0, entitlement.trialLimit - entitlement.trialUsed)
</script>

<template>
  <div v-if="ui.activationOpen" class="fixed inset-0 z-50 bg-black/70 flex items-center justify-center px-4"
    @click.self="close">
    <div class="w-full max-w-sm rounded-xl border border-stone-700 bg-stone-900 p-5 shadow-2xl max-h-[90vh] overflow-y-auto">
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

      <!-- 订阅凭证（换设备用）：已订阅即展示，可随时复制 -->
      <div v-if="entitlement.paid && entitlement.subscriptionToken"
        class="mb-4 rounded-md border border-amber-800/50 bg-amber-950/30 p-3">
        <p class="text-[11px] text-amber-300/90 mb-1">你的订阅凭证（换设备 / 换浏览器时用它恢复，请保存）</p>
        <div class="flex items-center gap-2">
          <code class="flex-1 break-all font-mono text-xs text-amber-100 leading-relaxed select-all">
            {{ fmtToken(entitlement.subscriptionToken) }}
          </code>
          <button @click="copyToken"
            class="shrink-0 text-xs px-2 py-1 rounded border border-amber-700 text-amber-300 hover:bg-amber-800/40 transition">
            {{ copied ? '已复制 ✓' : '复制' }}
          </button>
        </div>
        <p class="text-[11px] text-stone-500 mt-1">凭证绑订阅不绑设备：新设备输入这串凭证即可恢复，任一设备续费各设备同步。</p>
      </div>

      <!-- 触发原因 -->
      <p v-if="ui.activationMsg" class="text-xs text-amber-300/90 bg-amber-950/40 border border-amber-800/40 rounded p-2 mb-3">
        {{ ui.activationMsg }}
      </p>

      <!-- 模式切换 -->
      <div class="flex text-sm mb-3 rounded-lg bg-stone-800 overflow-hidden">
        <button @click="switchMode('code')" :class="mode === 'code'
            ? 'bg-amber-600 text-stone-950'
            : 'text-stone-400 hover:text-stone-200'" class="flex-1 py-1.5 transition">
          新订阅（激活码）
        </button>
        <button @click="switchMode('restore')" :class="mode === 'restore'
            ? 'bg-amber-600 text-stone-950'
            : 'text-stone-400 hover:text-stone-200'" class="flex-1 py-1.5 transition">
          换设备（订阅凭证）
        </button>
      </div>

      <p class="text-xs text-stone-400 leading-relaxed mb-3">
        {{ mode === 'code'
          ? '本站 1 元/月无限游玩。在爱发电订阅后可领取激活码，一个码激活 30 天（可叠加）。'
          : '把旧设备"订阅凭证"栏里的凭证粘贴到这里，即可在新设备恢复订阅（原设备不受影响）。' }}
      </p>

      <!-- 激活码 -->
      <template v-if="mode === 'code'">
        <input v-model="code" @keyup.enter="submit" :disabled="busy" placeholder="粘贴激活码，如 6F3A-4D8B-2C1E-9A0B-8F4E6D5C7B1A"
          class="w-full mb-3 px-3 py-2 rounded-md bg-stone-800 border border-stone-600 text-stone-100 placeholder-stone-500 focus:border-amber-500 outline-none" />
        <button @click="submit" :disabled="busy"
          class="w-full py-2.5 rounded-lg bg-amber-600 text-stone-950 font-medium hover:bg-amber-500 disabled:opacity-50 transition">
          {{ busy ? '激活中…' : '激活' }}
        </button>
      </template>

      <!-- 订阅凭证（恢复） -->
      <template v-else>
        <input v-model="token" @keyup.enter="restore" :disabled="busy"
          placeholder="粘贴订阅凭证（32 位，如 7F3A-9B2C-1D4E-5F6A-7B8C-9D0E-F1A2-B3C4）"
          class="w-full mb-3 px-3 py-2 rounded-md bg-stone-800 border border-stone-600 text-stone-100 placeholder-stone-500 focus:border-amber-500 outline-none" />
        <button @click="restore" :disabled="busy"
          class="w-full py-2.5 rounded-lg bg-amber-600 text-stone-950 font-medium hover:bg-amber-500 disabled:opacity-50 transition">
          {{ busy ? '恢复中…' : '恢复订阅' }}
        </button>
      </template>

      <p v-if="okMsg" class="text-xs text-emerald-400 mt-3">{{ okMsg }}</p>
      <p v-if="msg" class="text-xs text-red-400 mt-3">{{ msg }}</p>
      <p class="text-[11px] text-stone-600 mt-3 text-center">
        凭证与激活码不会泄露设备信息；请勿把凭证随意转发给别人。
      </p>
    </div>
  </div>
</template>
