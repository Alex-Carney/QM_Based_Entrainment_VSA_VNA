<script setup lang="ts">
import { computed } from 'vue'
import type { ConnectionConfig, ServerState, SpectrumParams } from '../types/messages'
import type { ConnectionStatus } from '../composables/useWebSocket'
import FrequencyControls from './FrequencyControls.vue'
import BandwidthControls from './BandwidthControls.vue'
import AmplitudeControls from './AmplitudeControls.vue'
import ActionButtons from './ActionButtons.vue'
import ConnectionConfigComponent from './ConnectionConfig.vue'

const props = defineProps<{
  spectrumParams: SpectrumParams
  connectionConfig: ConnectionConfig
  serverState: ServerState
  websocketStatus: ConnectionStatus
  hasData: boolean
  refLevel: number
  divDb: number
  startFrequencyHz: number
  stopFrequencyHz: number
}>()

const emit = defineEmits<{
  connectWebSocket: []
  disconnectWebSocket: []
  sendConnect: []
  sendDisconnect: []
  startSweep: []
  startContinuous: []
  stop: []
  peakSearch: []
  exportCsv: []
  updateParams: [params: Partial<SpectrumParams>]
  setCenter: [centerHz: number]
  setSpan: [spanHz: number]
  setStartStop: [startHz: number, stopHz: number]
  fullSpan: []
  'update:refLevel': [value: number]
  'update:divDb': [value: number]
}>()

const isContinuous = computed(() => props.serverState === 'continuous')
</script>

<template>
  <aside class="w-[250px] min-w-[250px] bg-gray-900 border-r border-gray-800 overflow-y-auto p-4 space-y-5">
    <FrequencyControls
      :spectrumParams="spectrumParams"
      :startFrequencyHz="startFrequencyHz"
      :stopFrequencyHz="stopFrequencyHz"
      :isContinuous="isContinuous"
      @setCenter="(v) => emit('setCenter', v)"
      @setSpan="(v) => emit('setSpan', v)"
      @setStartStop="(s, e) => emit('setStartStop', s, e)"
      @fullSpan="emit('fullSpan')"
      @updateParams="(p) => emit('updateParams', p)"
    />

    <hr class="border-gray-800" />

    <BandwidthControls
      :spectrumParams="spectrumParams"
      :isContinuous="isContinuous"
      @updateParams="(p) => emit('updateParams', p)"
    />

    <hr class="border-gray-800" />

    <AmplitudeControls
      :refLevel="refLevel"
      :divDb="divDb"
      @update:refLevel="(v) => emit('update:refLevel', v)"
      @update:divDb="(v) => emit('update:divDb', v)"
    />

    <hr class="border-gray-800" />

    <ActionButtons
      :serverState="serverState"
      :hasData="hasData"
      @startSweep="emit('startSweep')"
      @startContinuous="emit('startContinuous')"
      @stop="emit('stop')"
      @peakSearch="emit('peakSearch')"
      @exportCsv="emit('exportCsv')"
    />

    <hr class="border-gray-800" />

    <ConnectionConfigComponent
      :connectionConfig="connectionConfig"
      :serverState="serverState"
      :websocketStatus="websocketStatus"
      @connectWebSocket="emit('connectWebSocket')"
      @disconnectWebSocket="emit('disconnectWebSocket')"
      @sendConnect="emit('sendConnect')"
      @sendDisconnect="emit('sendDisconnect')"
    />
  </aside>
</template>
