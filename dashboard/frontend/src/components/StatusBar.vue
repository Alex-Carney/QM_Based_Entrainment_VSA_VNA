<script setup lang="ts">
import { computed } from 'vue'
import type { ServerState } from '../types/messages'
import type { ConnectionStatus } from '../composables/useWebSocket'

const props = defineProps<{
  websocketStatus: ConnectionStatus
  serverState: ServerState
  sweepCount: number
  elapsedSeconds: number
  lastError: string | null
}>()

const isConnected = computed(() => props.websocketStatus === 'connected')

const statusColor = computed(() => {
  if (!isConnected.value) return 'bg-red-500'
  if (props.serverState === 'error') return 'bg-red-500'
  if (['sweeping', 'continuous'].includes(props.serverState)) return 'bg-green-400 animate-pulse'
  if (props.serverState === 'idle') return 'bg-green-500'
  return 'bg-yellow-500'
})

const stateLabel = computed(() => {
  if (!isConnected.value) return 'WS Disconnected'
  return props.serverState.charAt(0).toUpperCase() + props.serverState.slice(1)
})
</script>

<template>
  <footer class="flex items-center gap-4 h-8 min-h-8 bg-gray-950 border-t border-gray-800 px-4 text-xs text-gray-400">
    <!-- Connection indicator -->
    <div class="flex items-center gap-1.5">
      <span class="inline-block w-2 h-2 rounded-full" :class="statusColor"></span>
      <span>{{ stateLabel }}</span>
    </div>

    <!-- Sweep count -->
    <div v-if="sweepCount > 0" class="flex items-center gap-1">
      <span class="text-gray-500">Sweep:</span>
      <span class="text-gray-300">{{ sweepCount }}</span>
    </div>

    <!-- Elapsed time -->
    <div v-if="elapsedSeconds > 0" class="flex items-center gap-1">
      <span class="text-gray-500">Last sweep:</span>
      <span class="text-gray-300">{{ elapsedSeconds.toFixed(2) }}s</span>
    </div>

    <!-- Error (right-aligned) -->
    <div v-if="lastError" class="ml-auto text-red-400 truncate max-w-[50%]" :title="lastError">
      {{ lastError }}
    </div>
  </footer>
</template>
