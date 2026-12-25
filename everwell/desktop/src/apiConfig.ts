const defaultRpcUrl = 'ws://127.0.0.1:8765/rpc'
export type Workspace = 'care' | 'general'

export type Channel = Workspace | 'auto'

// Older bookmarks still select the matching conversation mode.
export function initialChannel(search: string): Channel {
  const value = new URLSearchParams(search).get('workspace')
  return value === 'general' || value === 'care' ? value : 'auto'
}

export function endpointFor(base: string, target: Workspace): string {
  const url = new URL(base)
  const path = url.pathname.replace(/\/rpc\/care\/?$/, '/rpc')
  url.pathname = target === 'general' ? path : path.replace(/\/$/, '') + '/care'
  return url.href
}

export function rpcUrl(target: Workspace = 'general'): string {
  let base = import.meta.env.VITE_RPC_URL
  if (!base && import.meta.env.PROD && window.location.protocol.startsWith('http')) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    base = `${protocol}//${window.location.host}/rpc`
  }
  return endpointFor(base || defaultRpcUrl, target)
}

// 从 WebSocket RPC 地址推导文件与截图下载接口使用的 HTTP 地址。
export function httpBaseUrl(value = rpcUrl()): string {
  const url = new URL(value)
  url.protocol = url.protocol === 'wss:' ? 'https:' : 'http:'
  url.pathname = url.pathname.replace(/\/rpc(?:\/care)?\/?$/, '') || '/'
  url.search = ''
  url.hash = ''
  return url.toString().replace(/\/$/, '')
}

export function artifactContentUrl(id: string): string {
  return `${httpBaseUrl()}/artifacts/${encodeURIComponent(id)}/content`
}

export function computerScreenshotUrl(id: string): string {
  return `${httpBaseUrl()}/computer/screenshots/${encodeURIComponent(id)}.png`
}
