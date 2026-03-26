<script setup lang="ts">
import { computed } from 'vue'
import type { ServerState } from '../types/messages'

const props = defineProps<{
  serverState: ServerState
  hasData: boolean
}>()

const emit = defineEmits<{
  startSweep: []
  startContinuous: []
  stop: []
  peakSearch: []
  exportCsv: []
}>()

const canStartSweep = computed(() => props.serverState === 'idle')
const canStop = computed(() => ['sweeping', 'continuous'].includes(props.serverState))
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Actions</h3>

    <div class="grid grid-cols-2 gap-2">
      <!-- Single -->
      <button
        @click="emit('startSweep')"
        :disabled="!canStartSweep"
        class="bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Single
      </button>

      <!-- Auto (continuous) -->
      <button
        @click="emit('startContinuous')"
        :disabled="!canStartSweep"
        class="bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Auto
      </button>

      <!-- Stop -->
      <button
        @click="emit('stop')"
        :disabled="!canStop"
        class="bg-red-600 hover:bg-red-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Stop
      </button>

      <!-- Peak Search -->
      <button
        @click="emit('peakSearch')"
        :disabled="!hasData"
        class="bg-yellow-600 hover:bg-yellow-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Peak Search
      </button>
    </div>

    <!-- Export CSV (full width) -->
    <button
      @click="emit('exportCsv')"
      :disabled="!hasData"
      class="w-full bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 disabled:text-gray-600 text-gray-200 text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
    >
      Export CSV
    </button>
  </div>
</template>
