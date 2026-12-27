import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { careRpc as rpc } from '../rpc'
import type { Approval, Run } from '../types'
import type { HealthSummary, Metric, ModelConfig, Plan, Preferences, Profile, Review } from './data'
import { localStamp } from './data'

export function useCareData() {
  const query = useQueryClient()
  const [status, setStatus] = useState(rpc.status)
  const connected = status === 'connected'
  useEffect(() => {
    const invalidate = (...keys: string[]) => keys.forEach(key => {
      void query.invalidateQueries({ queryKey: ['care', key] })
    })
    rpc.onStatus = value => {
      setStatus(value)
      if (value === 'connected') void query.invalidateQueries({ queryKey: ['care'] })
    }
    rpc.connect()
    setStatus(rpc.status)
    const unsubscribe = [
      rpc.on('run.status', () => invalidate('runs')),
      rpc.on('approval.required', () => invalidate('approvals')),
      rpc.on('approval.resolved', () => invalidate('approvals')),
      rpc.on('conversation.updated', () => invalidate('conversations', 'thread')),
      rpc.on('agent.event', event => {
        if (event.type === 'agent_completed' || event.type === 'agent_failed')
          invalidate('runs', 'approvals', 'conversations', 'thread', 'plans', 'summary', 'preferences', 'reviews')
        else if (String(event.type).startsWith('post_run')) invalidate('preferences')
        else if (event.type === 'tool_result') {
          const tool = event.tool_result?.tool_name || ''
          if (tool === 'care_profile_update') invalidate('profile', 'summary', 'guides')
          if (tool.startsWith('health_')) invalidate('summary')
          if (tool.startsWith('task_')) invalidate('plans')
          if (tool.startsWith('automation_') || tool.includes('review')) invalidate('reviews')
        }
      }),
    ]
    return () => {
      rpc.onStatus = undefined
      unsubscribe.forEach(off => off())
    }
  }, [query])

  const profile = useQuery({
    queryKey: ['care', 'profile'], enabled: connected,
    queryFn: async () => (await rpc.call<{ profile: Profile }>('care.profile.get')).profile,
  })
  const model = useQuery({
    queryKey: ['care', 'model'], enabled: connected,
    queryFn: () => rpc.call<ModelConfig>('care.model.get'),
  })
  const localModel = useQuery({
    queryKey: ['care', 'qwen'], enabled: connected,
    queryFn: () => rpc.call<{ available: boolean, loaded: boolean, model: string, demo: boolean }>('care.qwen.status'),
  })
  const plans = useQuery({
    queryKey: ['care', 'plans'], enabled: connected,
    queryFn: async () => (await rpc.call<{ tasks: Plan[] }>('task.list', { limit: 500 })).tasks,
  })
  const preferences = useQuery({
    queryKey: ['care', 'preferences'], enabled: connected,
    queryFn: () => rpc.call<Preferences>('memory.list'),
  })
  const approvals = useQuery({
    queryKey: ['care', 'approvals'], enabled: connected, refetchInterval: 20_000,
    queryFn: async () => (await rpc.call<{ approvals: Approval[] }>('approval.list', { status: 'pending' })).approvals,
  })
  const runs = useQuery({
    queryKey: ['care', 'runs'], enabled: connected, refetchInterval: 20_000,
    queryFn: async () => (await rpc.call<{ runs: Run[] }>('run.list', { limit: 100 })).runs,
  })
  const reviews = useQuery({
    queryKey: ['care', 'reviews'], enabled: connected, refetchInterval: 60_000,
    queryFn: async () => (await rpc.call<{ automations: Review[] }>('automation.list')).automations,
  })
  const timezone = profile.data?.timezone || 'Asia/Shanghai'
  const [, setTick] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setTick(t => t + 1), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  const today = localStamp(timezone).slice(0, 10)
  useEffect(() => {
    if (connected) void query.invalidateQueries({ queryKey: ['care', 'preferences'] })
  }, [query, today, timezone, connected])
  return { status, connected, profile, model, localModel, plans, preferences, approvals, runs, reviews, timezone, today }
}

export type CareData = ReturnType<typeof useCareData>

export function useSummary({ connected, profile, timezone, today }: CareData, days: number, day?: string, metric?: Metric | '') {
  return useQuery({
    queryKey: ['care', 'summary', timezone, day || today, days, metric || 'all'],
    enabled: connected && !!profile.data,
    queryFn: () => rpc.call<HealthSummary>('health.summary',
      { timezone, limit: 500, ...(metric && { metric }), ...(day ? { start_date: day, end_date: day } : { days }) }),
  })
}

export function useInvalidate() {
  const query = useQueryClient()
  return (...keys: string[]) => Promise.all(keys.map(key => query.invalidateQueries({ queryKey: ['care', key] })))
}
