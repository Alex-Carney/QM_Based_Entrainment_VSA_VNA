<script setup lang="ts">
import type { SweepResultData } from '../types/messages'
import SpectrumPlot from './SpectrumPlot.vue'
import PhasePlot from './PhasePlot.vue'

defineProps<{
  sweepData: SweepResultData | null
}>()
</script>

<template>
  <div class="flex flex-col flex-grow min-w-0 min-h-0">
    <div class="flex-1 min-h-0">
      <SpectrumPlot :sweepData="sweepData" />
    </div>
    <div class="flex-1 min-h-0">
      <PhasePlot :sweepData="sweepData" />
    </div>
  </div>
</template>
