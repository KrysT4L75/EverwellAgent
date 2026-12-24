import { describe, expect, it } from 'vitest'
import { endpointFor, httpBaseUrl, workspaceFor, workspaceUrl } from './apiConfig'

describe('HTTP endpoint configuration', () => {
  it('derives HTTP and HTTPS origins from RPC URLs', () => {
    expect(httpBaseUrl('ws://127.0.0.1:8765/rpc')).toBe('http://127.0.0.1:8765')
    expect(httpBaseUrl('wss://agent.example.test/base/rpc')).toBe('https://agent.example.test/base')
    expect(httpBaseUrl('wss://agent.example.test/base/rpc/care')).toBe('https://agent.example.test/base')
  })
})

describe('isolated workspace startup', () => {
  it('defaults to care and keeps Electron desktop approvals in the general workspace', () => {
    expect(workspaceFor({ search: '', hash: '' })).toBe('care')
    expect(workspaceFor({ search: '?workspace=other', hash: '' })).toBe('care')
    expect(workspaceFor({ search: '?workspace=general', hash: '' })).toBe('general')
    expect(workspaceFor({ search: '?workspace=care', hash: '#approval' })).toBe('general')
  })

  it('routes each workspace to a stable socket path including on prefixed deployments', () => {
    expect(endpointFor('ws://127.0.0.1:8765/rpc', 'care')).toBe('ws://127.0.0.1:8765/rpc/care')
    expect(endpointFor('wss://agent.test/base/rpc/?v=1', 'care')).toBe('wss://agent.test/base/rpc/care?v=1')
    expect(endpointFor('wss://agent.test/base/rpc/care', 'care')).toBe('wss://agent.test/base/rpc/care')
    expect(endpointFor('wss://agent.test/base/rpc/care', 'general')).toBe('wss://agent.test/base/rpc')
  })

  it('reloads with only a workspace selector, including from a packaged file URL', () => {
    const general = workspaceUrl('file:///app/index.html?thread=private#test', 'general')
    expect(general).toBe('file:///app/index.html?workspace=general')
    expect(workspaceUrl(general, 'care')).toBe('file:///app/index.html')
  })
})
