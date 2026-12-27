import { describe, expect, it } from 'vitest'
import { endpointFor, httpBaseUrl, initialChannel, rpcUrl } from './apiConfig'

describe('HTTP endpoint configuration', () => {
  it('derives HTTP and HTTPS origins from RPC URLs', () => {
    expect(httpBaseUrl('ws://127.0.0.1:8767/rpc')).toBe('http://127.0.0.1:8767')
    expect(httpBaseUrl('wss://agent.example.test/base/rpc')).toBe('https://agent.example.test/base')
    expect(httpBaseUrl('wss://agent.example.test/base/rpc/care')).toBe('https://agent.example.test/base')
  })
})

describe('independent chat channels', () => {
  it('connects both desktop workspaces to the isolated server', () => {
    expect(rpcUrl()).toBe('ws://127.0.0.1:8767/rpc')
    expect(rpcUrl('care')).toBe('ws://127.0.0.1:8767/rpc/care')
  })

  it('supports old bookmarks and automatic chat on the homepage', () => {
    expect(initialChannel('?workspace=general')).toBe('general')
    expect(initialChannel('?workspace=care')).toBe('care')
    expect(initialChannel('')).toBe('auto')
  })
  it('routes each workspace to a stable socket path including on prefixed deployments', () => {
    expect(endpointFor('ws://127.0.0.1:8767/rpc', 'care')).toBe('ws://127.0.0.1:8767/rpc/care')
    expect(endpointFor('wss://agent.test/base/rpc/?v=1', 'care')).toBe('wss://agent.test/base/rpc/care?v=1')
    expect(endpointFor('wss://agent.test/base/rpc/care', 'care')).toBe('wss://agent.test/base/rpc/care')
    expect(endpointFor('wss://agent.test/base/rpc/care', 'general')).toBe('wss://agent.test/base/rpc')
  })

})
