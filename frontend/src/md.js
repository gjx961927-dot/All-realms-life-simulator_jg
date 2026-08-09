import MarkdownIt from 'markdown-it'

const md = new MarkdownIt({ breaks: true, linkify: false })

// 完整叙述 → markdown HTML（回合完成后渲染，供回合记录回放）
export function renderMd(text) {
  return md.render(text)
}

// 流式期间剥掉 markdown 残留符号，避免露出 ** 等未闭合标记
export function stripArtifacts(text) {
  return text
    .replace(/\*\*/g, '')
    .replace(/^#{1,6}\s*/gm, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
}
