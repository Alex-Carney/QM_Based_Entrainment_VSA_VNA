<script setup lang="ts">
import type { ConnectionConfig, ServerState, SweepParams } from '../types/messages'
import type { ConnectionStatus } from '../composables/useWebSocket'
import ConnectionConfigComponent from './ConnectionConfig.vue'
import SweepParamsComponent from './SweepParams.vue'
import ActionButtons from './ActionButtons.vue'

defineProps<{
  sweepParams: SweepParams
  connectionConfig: ConnectionConfig
  serverState: ServerState
  websocketStatus: ConnectionStatus
  hasData: boolean
}>()

const emit = defineEmits<{
  connectWebSocket: []
  disconnectWebSocket: []
  sendConnect: []
  sendDisconnect: []
  startSweep: []
  startContinuous: []
  stop: []
  exportCsv: []
  updateParams: [params: Partial<SweepParams>]
}>()
</script>

<template>
  <aside class="w-[250px] min-w-[250px] bg-gray-900 border-r border-gray-800 overflow-y-auto p-4 space-y-5">
    <ConnectionConfigComponent
      :connectionConfig="connectionConfig"
      :serverState="serverState"
      :websocketStatus="websocketStatus"
      @connectWebSocket="emit('connectWebSocket')"
      @disconnectWebSocket="emit('disconnectWebSocket')"
      @sendConnect="emit('sendConnect')"
      @sendDisconnect="emit('sendDisconnect')"
    />

    <hr class="border-gray-800" />

    <SweepParamsComponent
      :sweepParams="sweepParams"
      :connectionConfig="connectionConfig"
      :serverState="serverState"
      @updateParams="(params) => emit('updateParams', params)"
    />

    <hr class="border-gray-800" />

    <ActionButtons
      :serverState="serverState"
      :hasData="hasData"
      @startSweep="emit('startSweep')"
      @startContinuous="emit('startContinuous')"
      @stop="emit('stop')"
      @exportCsv="emit('exportCsv')"
    />
  </aside>
</template>
