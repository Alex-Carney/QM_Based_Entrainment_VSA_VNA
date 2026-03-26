<script setup lang="ts">
import { computed, watch } from 'vue'
import { useSweepStore } from './composables/useSweepStore'
import { useMarker } from './composables/useMarker'
import NavBar from './components/NavBar.vue'
import ControlPanel from './components/ControlPanel.vue'
import InfoBarTop from './components/InfoBarTop.vue'
import SpectrumPlot from './components/SpectrumPlot.vue'
import InfoBarBottom from './components/InfoBarBottom.vue'
import StatusBar from './components/StatusBar.vue'

const store = useSweepStore()
const marker = useMarker()

const hasData = computed(() => store.latestSweepData.value !== null)

const numPoints = computed(() => {
  const data = store.latestSweepData.value
  return data ? data.num_points : null
})

// Update marker power when new sweep data arrives (keeps marker at same frequency)
watch(
  () => store.latestSweepData.value,
  (data) => {
    if (data && data.frequency_hz.length > 0) {
      marker.updateMarkerOnSweep(data.frequency_hz, data.power_dbm)
    }
  },
)

// Handle click on plot: place marker at nearest data point
function onPlotClick(frequencyHz: number) {
  const data = store.latestSweepData.value
  if (!data) return
  marker.placeMarker(data.frequency_hz, data.power_dbm, frequencyHz)
}

// Handle peak search
function onPeakSearch() {
  const data = store.latestSweepData.value
  if (!data) return
  marker.peakSearch(data.frequency_hz, data.power_dbm)
}
</script>

<template>
  <div class="flex flex-col h-screen w-screen bg-gray-900 text-gray-200">
    <!-- Main content: NavBar + Controls + Plot area -->
    <div class="flex flex-1 min-h-0">
      <NavBar />

      <ControlPanel
        :spectrumParams="store.spectrumParams"
        :connectionConfig="store.connectionConfig"
        :serverState="store.serverState.value"
        :websocketStatus="store.websocketStatus.value"
        :hasData="hasData"
        :refLevel="store.refLevel.value"
        :divDb="store.divDb.value"
        :startFrequencyHz="store.startFrequencyHz.value"
        :stopFrequencyHz="store.stopFrequencyHz.value"
        @connectWebSocket="store.connectWebSocket"
        @disconnectWebSocket="store.disconnectWebSocket"
        @sendConnect="store.sendConnect"
        @sendDisconnect="store.sendDisconnect"
        @startSweep="store.startSweep"
        @startContinuous="store.startContinuous"
        @stop="store.stop"
        @peakSearch="onPeakSearch"
        @exportCsv="store.exportCsv"
        @updateParams="store.updateParams"
        @setCenter="store.setCenter"
        @setSpan="store.setSpan"
        @setStartStop="store.setStartStop"
        @fullSpan="store.fullSpan"
        @update:refLevel="(v) => store.refLevel.value = v"
        @update:divDb="(v) => store.divDb.value = v"
      />

      <!-- Main plot area with info bars -->
      <div class="flex flex-col flex-grow min-w-0 min-h-0">
        <InfoBarTop
          :refLevel="store.refLevel.value"
          :rbwHz="store.spectrumParams.rbw_hz"
          :vbwAverages="store.spectrumParams.vbw_averages"
          :markerFrequency="marker.markerFrequency.value"
          :markerPower="marker.markerPower.value"
        />

        <div class="flex-1 min-h-0">
          <SpectrumPlot
            :sweepData="store.latestSweepData.value"
            :refLevel="store.refLevel.value"
            :divDb="store.divDb.value"
            :markerFrequency="marker.markerFrequency.value"
            :markerPower="marker.markerPower.value"
            @plotClick="onPlotClick"
          />
        </div>

        <InfoBarBottom
          :startFrequencyHz="store.startFrequencyHz.value"
          :stopFrequencyHz="store.stopFrequencyHz.value"
          :centerFrequencyHz="store.spectrumParams.center_frequency_hz"
          :spanFrequencyHz="store.spectrumParams.span_frequency_hz"
          :elapsedSeconds="store.elapsedSeconds.value"
          :numPoints="numPoints"
        />
      </div>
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
