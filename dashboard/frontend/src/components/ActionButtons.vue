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
  exportCsv: []
}>()

const canStartSweep = computed(() => props.serverState === 'idle')
const canStop = computed(() => ['sweeping', 'continuous'].includes(props.serverState))
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Actions</h3>

    <div class="grid grid-cols-2 gap-2">
      <!-- Run Single -->
      <button
        @click="emit('startSweep')"
        :disabled="!canStartSweep"
        class="bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Run Single
      </button>

      <!-- Continuous -->
      <button
        @click="emit('startContinuous')"
        :disabled="!canStartSweep"
        class="bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Continuous
      </button>

      <!-- Stop -->
      <button
        @click="emit('stop')"
        :disabled="!canStop"
        class="bg-red-600 hover:bg-red-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Stop
      </button>

      <!-- Export CSV -->
      <button
        @click="emit('exportCsv')"
        :disabled="!hasData"
        class="bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 disabled:text-gray-600 text-gray-200 text-sm font-medium py-2 px-3 rounded transition-colors disabled:cursor-not-allowed"
      >
        Export CSV
      </button>
    </div>
  </div>
</template>
