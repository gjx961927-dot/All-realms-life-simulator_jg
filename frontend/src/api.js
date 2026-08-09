// API 客户端 + SSE 流式消费
// postSse 用 fetch 读取 POST 响应的 SSE 流，回调 onText/onDelta/onDone。

export async function postSse(url, body, handlers, timeoutMs = 90000) {
  let timer
  let cancelled = false
  const timeout = new Promise((_, rej) => {
    timer = setTimeout(() => {
      cancelled = true
      rej(new Error('请求超时，请刷新后重试'))
    }, timeoutMs)
  })
  const stream = (async () => {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))
      throw new Error(err.detail || `请求失败 ${resp.status}`)
    }
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const raw = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const lines = raw.split('\n')
        const evt = (lines.find(l => l.startsWith('event:')) || 'event: message').slice(7).trim()
        const dataLine = lines.find(l => l.startsWith('data:'))
        if (!dataLine) continue
        const data = JSON.parse(dataLine.slice(5).trim())
        if (cancelled) return
        if (evt === 'text' && handlers.onText) handlers.onText(data.content)
        else if (evt === 'delta' && handlers.onDelta) handlers.onDelta(data)
        else if (evt === 'done' && handlers.onDone) handlers.onDone()
      }
    }
    if (!cancelled && handlers.onDone) handlers.onDone()
  })()
  try {
    return await Promise.race([stream, timeout])
  } finally {
    clearTimeout(timer)
  }
}

export const api = {
  health: () => fetch('/api/health').then(r => r.json()),
  saves: () => fetch('/api/saves').then(r => r.json()),
  save: (session_id) =>
    fetch('/api/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id }) }).then(r => r.json()),
  resume: (session_id) =>
    fetch('/api/resume', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id }) }).then(r => r.json()),
  load: (savepoint_id) =>
    fetch('/api/load', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ savepoint_id }) }).then(r => r.json()),
  del: (session_id) =>
    fetch('/api/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id }) }).then(r => r.json()),
}
