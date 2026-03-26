<script setup lang="ts">
import { computed } from 'vue'
import type { ConnectionConfig, ServerState } from '../types/messages'
import type { ConnectionStatus } from '../composables/useWebSocket'

const props = defineProps<{
  connectionConfig: ConnectionConfig
  serverState: ServerState
  websocketStatus: ConnectionStatus
}>()

const emit = defineEmits<{
  connectWebSocket: []
  disconnectWebSocket: []
  sendConnect: []
  sendDisconnect: []
}>()

// Disable config inputs when hardware is connected or sweeping
const isHardwareActive = computed(() =>
  ['idle', 'sweeping', 'continuous', 'connecting'].includes(props.serverState)
)

const isWebSocketConnected = computed(() =>
  props.websocketStatus === 'connected'
)
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Connection</h3>

    <!-- WebSocket URL -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">WebSocket URL</label>
      <input
        type="text"
        :value="connectionConfig.websocket_url"
        @input="connectionConfig.websocket_url = ($event.target as HTMLInputElement).value"
        :disabled="isWebSocketConnected"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- WebSocket Connect / Disconnect -->
    <div class="flex gap-2">
      <button
        v-if="!isWebSocketConnected"
        @click="emit('connectWebSocket')"
        class="flex-1 bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium py-1.5 px-3 rounded transition-colors"
      >
        WS Connect
      </button>
      <button
        v-else
        @click="emit('disconnectWebSocket')"
        class="flex-1 bg-red-600 hover:bg-red-500 text-white text-sm font-medium py-1.5 px-3 rounded transition-colors"
      >
        WS Disconnect
      </button>
    </div>

    <hr class="border-gray-800" />

    <!-- LO Serial -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">LO Serial</label>
      <input
        type="text"
        :value="connectionConfig.lo_serial"
        @input="connectionConfig.lo_serial = ($event.target as HTMLInputElement).value"
        :disabled="isHardwareActive"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- QM Host -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">QM Host</label>
      <input
        type="text"
        :value="connectionConfig.qm_host"
        @input="connectionConfig.qm_host = ($event.target as HTMLInputElement).value"
        :disabled="isHardwareActive"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- LO Power -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">LO Power (dBm)</label>
      <input
        type="number"
        :value="connectionConfig.lo_power_dbm"
        @input="connectionConfig.lo_power_dbm = parseFloat(($event.target as HTMLInputElement).value) || 0"
        :disabled="isHardwareActive"
        step="0.5"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Burst Duration (ns) — advanced -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Burst Duration (ns)</label>
      <input
        type="number"
        :value="connectionConfig.burst_duration_ns"
        @input="connectionConfig.burst_duration_ns = parseInt(($event.target as HTMLInputElement).value) || 10000000"
        :disabled="isHardwareActive"
        step="1000000"
        min="1000000"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Hardware Connect / Disconnect -->
    <div class="flex gap-2">
      <button
        v-if="serverState === 'disconnected' || serverState === 'error'"
        @click="emit('sendConnect')"
        :disabled="!isWebSocketConnected"
        class="flex-1 bg-green-600 hover:bg-green-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-1.5 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        HW Connect
      </button>
      <button
        v-else
        @click="emit('sendDisconnect')"
        :disabled="['sweeping', 'continuous'].includes(serverState)"
        class="flex-1 bg-orange-600 hover:bg-orange-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-1.5 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        HW Disconnect
      </button>
    </div>
  </div>
</template>
