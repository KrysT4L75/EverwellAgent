const defaultRpcUrl = 'ws://127.0.0.1:8765/rpc'
export type Workspace = 'care' | 'general'

// Bind a renderer to exactly one workspace for its entire lifetime, including reconnects.
// The independent Electron approval window belongs to the general assistant only.
export function workspaceFor({ search, hash }: Pick<Location, 'search' | 'hash'>): Workspace {
  return hash === '#approval' || new URLSearchParams(search).get('workspace') === 'general'
    ? 'general' : 'care'
}

export const workspace = typeof window === 'undefined' ? 'care' : workspaceFor(window.location)

export function workspaceUrl(href: string, target: Workspace): string {
  const url = new URL(href)
  url.search = target === 'general' ? '?workspace=general' : ''
  url.hash = ''
  return url.href
}

export function endpointFor(base: string, target: Workspace): string {
  const url = new URL(base)
  const path = url.pathname.replace(/\/rpc\/care\/?$/, '/rpc')
  url.pathname = target === 'general' ? path : path.replace(/\/$/, '') + '/care'
  return url.href
}

export function rpcUrl(): string {
  let base = import.meta.env.VITE_RPC_URL
  if (!base && import.meta.env.PROD && window.location.protocol.startsWith('http')) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    base = `${protocol}//${window.location.host}/rpc`
  }
  return endpointFor(base || defaultRpcUrl, workspace)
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
