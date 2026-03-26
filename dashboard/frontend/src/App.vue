<script setup lang="ts">
import { computed } from 'vue'
import { useSweepStore } from './composables/useSweepStore'
import NavBar from './components/NavBar.vue'
import ControlPanel from './components/ControlPanel.vue'
import PlotArea from './components/PlotArea.vue'
import StatusBar from './components/StatusBar.vue'

const store = useSweepStore()

const hasData = computed(() => store.latestSweepData.value !== null)
</script>

<template>
  <div class="flex flex-col h-screen w-screen bg-gray-900 text-gray-200">
    <!-- Main content: NavBar + Controls + Plots -->
    <div class="flex flex-1 min-h-0">
      <NavBar />

      <ControlPanel
        :sweepParams="store.sweepParams"
        :connectionConfig="store.connectionConfig"
        :serverState="store.serverState.value"
        :websocketStatus="store.websocketStatus.value"
        :hasData="hasData"
        @connectWebSocket="store.connectWebSocket"
        @disconnectWebSocket="store.disconnectWebSocket"
        @sendConnect="store.sendConnect"
        @sendDisconnect="store.sendDisconnect"
        @startSweep="store.startSweep"
        @startContinuous="store.startContinuous"
        @stop="store.stop"
        @exportCsv="store.exportCsv"
        @updateParams="store.updateParams"
      />

      <PlotArea :sweepData="store.latestSweepData.value" />
    </div>

    <!-- Status bar at bottom -->
    <StatusBar
      :websocketStatus="store.websocketStatus.value"
      :serverState="store.serverState.value"
      :sweepCount="store.sweepCount.value"
      :elapsedSeconds="store.elapsedSeconds.value"
      :lastError="store.lastError.value"
    />
  </div>
</template>
