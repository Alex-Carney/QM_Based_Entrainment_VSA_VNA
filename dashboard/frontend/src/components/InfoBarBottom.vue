<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  startFrequencyHz: number
  stopFrequencyHz: number
  centerFrequencyHz: number
  spanFrequencyHz: number
  elapsedSeconds: number
  numPoints: number | null
}>()

// Format frequency in GHz with appropriate decimal places
function formatFreqGhz(hz: number): string {
  return (hz / 1e9).toFixed(4)
}

// Format span: use MHz if >= 1e6, kHz if >= 1e3, otherwise Hz
const spanDisplay = computed(() => {
  if (props.spanFrequencyHz >= 1e6) {
    return `${(props.spanFrequencyHz / 1e6).toFixed(2)} MHz`
  }
  if (props.spanFrequencyHz >= 1e3) {
    return `${(props.spanFrequencyHz / 1e3).toFixed(1)} kHz`
  }
  return `${props.spanFrequencyHz.toFixed(0)} Hz`
})

// Format sweep time
const sweepTimeDisplay = computed(() => {
  if (props.elapsedSeconds <= 0) return '--'
  if (props.elapsedSeconds < 1) {
    return `${(props.elapsedSeconds * 1000).toFixed(0)} ms`
  }
  return `${props.elapsedSeconds.toFixed(2)} s`
})

const pointsDisplay = computed(() => {
  if (props.numPoints === null) return '--'
  return `${props.numPoints} pts`
})
</script>

<template>
  <div class="flex items-center justify-between px-4 py-1 text-xs text-gray-400 border-t border-gray-800 min-h-[28px]"
       style="background-color: #1a1f2e;">
    <!-- Left: start, center, stop -->
    <div class="flex items-center gap-4">
      <span>Start <span class="text-gray-200">{{ formatFreqGhz(startFrequencyHz) }}</span> GHz</span>
      <span>Center <span class="text-gray-200">{{ formatFreqGhz(centerFrequencyHz) }}</span> GHz</span>
      <span>Stop <span class="text-gray-200">{{ formatFreqGhz(stopFrequencyHz) }}</span> GHz</span>
    </div>

    <!-- Right: span, sweep time, points -->
    <div class="flex items-center gap-4">
      <span>Span <span class="text-gray-200">{{ spanDisplay }}</span></span>
      <span>Swp <span class="text-gray-200">{{ sweepTimeDisplay }}</span></span>
      <span class="text-gray-200">{{ pointsDisplay }}</span>
    </div>
  </div>
</template>
