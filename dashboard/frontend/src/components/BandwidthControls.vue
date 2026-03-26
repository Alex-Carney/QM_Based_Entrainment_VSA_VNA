<script setup lang="ts">
import { computed } from 'vue'
import type { SpectrumParams } from '../types/messages'

const props = defineProps<{
  spectrumParams: SpectrumParams
  isContinuous: boolean
}>()

const emit = defineEmits<{
  updateParams: [params: Partial<SpectrumParams>]
}>()

const rbwShapeOptions = [
  { value: 'hann', label: 'Hann' },
  { value: 'blackman', label: 'Blackman' },
  { value: 'flattop', label: 'Flat Top' },
]

// Display RBW in kHz
const rbwKhz = computed({
  get: () => props.spectrumParams.rbw_hz / 1e3,
  set: (value: number) => {
    props.spectrumParams.rbw_hz = value * 1e3
    // Note: rbw_hz changes require config rebuild, so we do NOT send
    // updateParams for rbw_hz during continuous mode. The user must
    // stop and restart. We still update the local state.
  },
})

function onRbwShapeChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  props.spectrumParams.rbw_shape = value
  // rbw_shape CAN be updated live (no config rebuild needed)
  if (props.isContinuous) {
    emit('updateParams', { rbw_shape: value })
  }
}

function onVbwAveragesInput(event: Event) {
  const value = parseInt((event.target as HTMLInputElement).value) || 1
  props.spectrumParams.vbw_averages = value
  if (props.isContinuous) {
    emit('updateParams', { vbw_averages: value })
  }
}
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Bandwidth</h3>

    <!-- RBW Shape -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">RBW Shape</label>
      <select
        :value="spectrumParams.rbw_shape"
        @change="onRbwShapeChange"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      >
        <option v-for="opt in rbwShapeOptions" :key="opt.value" :value="opt.value">
          {{ opt.label }}
        </option>
      </select>
    </div>

    <!-- RBW (kHz) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">RBW (kHz)</label>
      <input
        type="number"
        :value="rbwKhz"
        @input="rbwKhz = parseFloat(($event.target as HTMLInputElement).value) || 1"
        step="0.1"
        min="0.1"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- VBW Averages -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">VBW Averages</label>
      <input
        type="number"
        :value="spectrumParams.vbw_averages"
        @input="onVbwAveragesInput"
        step="1"
        min="1"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>
  </div>
</template>
