<script setup lang="ts">
import { computed } from 'vue'
import type { SpectrumParams } from '../types/messages'

const props = defineProps<{
  spectrumParams: SpectrumParams
  startFrequencyHz: number
  stopFrequencyHz: number
  isContinuous: boolean
}>()

const emit = defineEmits<{
  setCenter: [centerHz: number]
  setSpan: [spanHz: number]
  setStartStop: [startHz: number, stopHz: number]
  fullSpan: []
  updateParams: [params: Partial<SpectrumParams>]
}>()

// Display in GHz for center/start/stop, MHz for span
const centerGhz = computed({
  get: () => props.spectrumParams.center_frequency_hz / 1e9,
  set: (value: number) => {
    emit('setCenter', value * 1e9)
    if (props.isContinuous) {
      emit('updateParams', { center_frequency_hz: value * 1e9 })
    }
  },
})

const spanMhz = computed({
  get: () => props.spectrumParams.span_frequency_hz / 1e6,
  set: (value: number) => {
    emit('setSpan', value * 1e6)
    if (props.isContinuous) {
      emit('updateParams', { span_frequency_hz: value * 1e6 })
    }
  },
})

const startGhz = computed({
  get: () => props.startFrequencyHz / 1e9,
  set: (value: number) => {
    const stopHz = props.stopFrequencyHz
    emit('setStartStop', value * 1e9, stopHz)
    if (props.isContinuous) {
      const newCenter = (value * 1e9 + stopHz) / 2
      const newSpan = stopHz - value * 1e9
      emit('updateParams', { center_frequency_hz: newCenter, span_frequency_hz: newSpan })
    }
  },
})

const stopGhz = computed({
  get: () => props.stopFrequencyHz / 1e9,
  set: (value: number) => {
    const startHz = props.startFrequencyHz
    emit('setStartStop', startHz, value * 1e9)
    if (props.isContinuous) {
      const newCenter = (startHz + value * 1e9) / 2
      const newSpan = value * 1e9 - startHz
      emit('updateParams', { center_frequency_hz: newCenter, span_frequency_hz: newSpan })
    }
  },
})
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Frequency</h3>

    <!-- Center Frequency (GHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Center (GHz)</label>
      <input
        type="number"
        :value="centerGhz"
        @input="centerGhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.001"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Span (MHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Span (MHz)</label>
      <input
        type="number"
        :value="spanMhz"
        @input="spanMhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.1"
        min="0.001"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Start Frequency (GHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Start (GHz)</label>
      <input
        type="number"
        :value="startGhz"
        @input="startGhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.001"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Stop Frequency (GHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Stop (GHz)</label>
      <input
        type="number"
        :value="stopGhz"
        @input="stopGhz = parseFloat(($event.target as HTMLInputElement).value) || 0"
        step="0.001"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Full Span button -->
    <button
      @click="emit('fullSpan')"
      class="w-full bg-gray-700 hover:bg-gray-600 text-gray-200 text-sm font-medium py-1.5 px-3 rounded transition-colors"
    >
      Full Span (80 MHz)
    </button>
  </div>
</template>
