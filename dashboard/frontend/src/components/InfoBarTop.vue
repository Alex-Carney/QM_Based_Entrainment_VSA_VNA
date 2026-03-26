<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  refLevel: number
  rbwHz: number
  vbwAverages: number
  markerFrequency: number | null
  markerPower: number | null
}>()

// Format RBW for display: use kHz if >= 1000, otherwise Hz
const rbwDisplay = computed(() => {
  if (props.rbwHz >= 1000) {
    return `${(props.rbwHz / 1000).toFixed(1)} kHz`
  }
  return `${props.rbwHz.toFixed(0)} Hz`
})

// Format marker frequency in GHz with 4 decimal places
const markerFrequencyDisplay = computed(() => {
  if (props.markerFrequency === null) return null
  return (props.markerFrequency / 1e9).toFixed(4)
})

const markerPowerDisplay = computed(() => {
  if (props.markerPower === null) return null
  return props.markerPower.toFixed(2)
})
</script>

<template>
  <div class="flex items-center justify-between px-4 py-1 bg-gray-850 text-xs text-gray-400 border-b border-gray-800 min-h-[28px]"
       style="background-color: #1a1f2e;">
    <!-- Left side: instrument settings -->
    <div class="flex items-center gap-4">
      <span>Ref <span class="text-gray-200">{{ refLevel.toFixed(1) }}</span> dBm</span>
      <span>RBW <span class="text-gray-200">{{ rbwDisplay }}</span></span>
      <span>VBW Avg <span class="text-gray-200">{{ vbwAverages }}</span></span>
    </div>

    <!-- Right side: marker readout -->
    <div v-if="markerFrequency !== null" class="flex items-center gap-1 text-yellow-400">
      <span>Mkr 1:</span>
      <span class="text-yellow-300">{{ markerFrequencyDisplay }} GHz</span>
      <span>,</span>
      <span class="text-yellow-300">{{ markerPowerDisplay }} dBm</span>
    </div>
  </div>
</template>
