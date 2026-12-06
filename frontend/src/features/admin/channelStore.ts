import { useSyncExternalStore } from 'react'

export type AdminChannel = 'male' | 'female'
const storageKey = 'novelscope.admin.channel'
let channel: AdminChannel = typeof localStorage !== 'undefined' && localStorage.getItem(storageKey) === 'female' ? 'female' : 'male'
const listeners = new Set<() => void>()

export function getAdminChannel() { return channel }
export function setAdminChannel(next: AdminChannel) {
  if (channel === next) return
  channel = next
  if (typeof localStorage !== 'undefined') localStorage.setItem(storageKey, next)
  listeners.forEach(listener => listener())
}
export function useAdminChannel(): AdminChannel {
  return useSyncExternalStore(listener => { listeners.add(listener); return () => listeners.delete(listener) }, getAdminChannel, () => 'male')
}
