import { ref } from 'vue'
import type { IncomingMessage, OutgoingMessage } from '../types/messages'

export type ConnectionStatus = 'disconnected' | 'connecting' | 'connected'

export function useWebSocket() {
  const status = ref<ConnectionStatus>('disconnected')
  let socket: WebSocket | null = null
  let shouldReconnect = true
  let reconnectDelay = 1000
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null
  let currentUrl = ''
  let messageCallback: ((message: IncomingMessage) => void) | null = null

  function onMessage(callback: (message: IncomingMessage) => void) {
    messageCallback = callback
  }

  function connect(url: string) {
    // Clear any pending reconnect
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }

    // Close existing connection if any
    if (socket) {
      shouldReconnect = false
      socket.close()
      socket = null
    }

    currentUrl = url
    shouldReconnect = true
    reconnectDelay = 1000
    status.value = 'connecting'

    socket = new WebSocket(url)

    socket.onopen = () => {
      status.value = 'connected'
      reconnectDelay = 1000
    }

    socket.onmessage = (event: MessageEvent) => {
      if (messageCallback) {
        try {
          const parsed = JSON.parse(event.data) as IncomingMessage
          messageCallback(parsed)
        } catch {
          console.error('Failed to parse WebSocket message:', event.data)
        }
      }
    }

    socket.onclose = () => {
      status.value = 'disconnected'
      socket = null

      if (shouldReconnect && currentUrl) {
        scheduleReconnect()
      }
    }

    socket.onerror = () => {
      // onclose will fire after onerror — reconnect logic handled there
    }
  }

  function disconnect() {
    shouldReconnect = false
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (socket) {
      socket.close()
      socket = null
    }
    status.value = 'disconnected'
  }

  function send(message: OutgoingMessage) {
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(message))
    }
  }

  function scheduleReconnect() {
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null
      if (shouldReconnect && currentUrl) {
        connect(currentUrl)
      }
    }, reconnectDelay)

    // Exponential backoff: 1s, 2s, 4s, 8s, ... max 30s
    reconnectDelay = Math.min(reconnectDelay * 2, 30000)
  }

  return {
    status,
    connect,
    disconnect,
    send,
    onMessage,
  }
}
