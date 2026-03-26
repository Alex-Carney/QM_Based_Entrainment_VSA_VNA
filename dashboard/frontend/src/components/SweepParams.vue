<script setup lang="ts">
import { computed } from 'vue'
import type { ConnectionConfig, ServerState, SweepParams } from '../types/messages'

const props = defineProps<{
  sweepParams: SweepParams
  connectionConfig: ConnectionConfig
  serverState: ServerState
}>()

const emit = defineEmits<{
  updateParams: [params: Partial<SweepParams>]
}>()

// Sweep params can change anytime (even during continuous — they get debounced)
const isSweeping = computed(() =>
  ['sweeping', 'continuous'].includes(props.serverState)
)

// Config-level params (readout_length_ns, window_type) need reconnect
const isHardwareActive = computed(() =>
  ['idle', 'sweeping', 'continuous', 'connecting'].includes(props.serverState)
)

// Display conversions: store holds Hz, display shows GHz/MHz/kHz
const centerFrequencyGhz = computed({
  get: () => props.sweepParams.center_frequency_hz / 1e9,
  set: (value: number) => {
    props.sweepParams.center_frequency_hz = value * 1e9
    if (isSweeping.value) {
      emit('updateParams', { center_frequency_hz: value * 1e9 })
    }
  },
})

const spanFrequencyMhz = computed({
  get: () => props.sweepParams.span_frequency_hz / 1e6,
  set: (value: number) => {
    props.sweepParams.span_frequency_hz = value * 1e6
    if (isSweeping.value) {
      emit('updateParams', { span_frequency_hz: value * 1e6 })
    }
  },
})

const frequencyStepKhz = computed({
  get: () => props.sweepParams.frequency_step_hz / 1e3,
  set: (value: number) => {
    props.sweepParams.frequency_step_hz = value * 1e3
    if (isSweeping.value) {
      emit('updateParams', { frequency_step_hz: value * 1e3 })
    }
  },
})

function onAveragesInput(event: Event) {
  const value = parseInt((event.target as HTMLInputElement).value) || 1
  props.sweepParams.number_of_averages = value
  if (isSweeping.value) {
    emit('updateParams', { number_of_averages: value })
  }
}

const windowTypes = ['RECTANGULAR', 'HANN', 'HAMMING', 'BLACKMAN', 'FLATTOP']
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Sweep Parameters</h3>

    <!-- Center Frequency (GHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Center Freq (GHz)</label>
      <input
        type="number"
        :value="centerFrequencyGhz"
        @input="centerFrequencyGhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.001"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Span (MHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Span (MHz)</label>
      <input
        type="number"
        :value="spanFrequencyMhz"
        @input="spanFrequencyMhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.1"
        min="0.01"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Frequency Step (kHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Freq Step (kHz)</label>
      <input
        type="number"
        :value="frequencyStepKhz"
        @input="frequencyStepKhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="1"
        min="0.1"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Number of Averages -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Averages</label>
      <input
        type="number"
        :value="sweepParams.number_of_averages"
        @input="onAveragesInput"
        step="1"
        min="1"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <hr class="border-gray-800" />

    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Config (reconnect required)</h3>

    <!-- Readout Length (ns) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Readout Length (ns)</label>
      <input
        type="number"
        :value="connectionConfig.readout_length_ns"
        @input="connectionConfig.readout_length_ns = parseInt(($event.target as HTMLInputElement).value) || 1000"
        :disabled="isHardwareActive"
        step="4"
        min="4"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Window Type -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Window Type</label>
      <select
        :value="connectionConfig.window_type"
        @change="connectionConfig.window_type = ($event.target as HTMLSelectElement).value"
        :disabled="isHardwareActive"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:border-blue-500"
      >
        <option v-for="wt in windowTypes" :key="wt" :value="wt">{{ wt }}</option>
      </select>
    </div>
  </div>
</template>
