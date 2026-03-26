<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted, computed } from 'vue'
import Plotly from 'plotly.js-dist-min'
import type { SweepResultData } from '../types/messages'

const props = defineProps<{
  sweepData: SweepResultData | null
  refLevel: number
  divDb: number
  markerFrequency: number | null
  markerPower: number | null
}>()

const emit = defineEmits<{
  plotClick: [frequencyHz: number]
}>()

const plotDivRef = ref<HTMLDivElement | null>(null)
let resizeObserver: ResizeObserver | null = null

// Y-axis range: [refLevel - 10*div, refLevel]
const yMin = computed(() => props.refLevel - 10 * props.divDb)

// Build marker annotation if marker is active
function buildMarkerAnnotations(): Partial<Plotly.Annotations>[] {
  if (props.markerFrequency === null || props.markerPower === null) return []
  return [{
    x: props.markerFrequency / 1e9,
    y: props.markerPower,
    xref: 'x',
    yref: 'y',
    text: '',
    showarrow: false,
    font: { color: '#facc15', size: 12 },
  }]
}

// Build marker trace (diamond symbol)
function buildMarkerTrace(): Partial<Plotly.PlotData> | null {
  if (props.markerFrequency === null || props.markerPower === null) return null
  return {
    x: [props.markerFrequency / 1e9],
    y: [props.markerPower],
    type: 'scattergl' as Plotly.PlotType,
    mode: 'markers',
    marker: {
      symbol: 'diamond',
      size: 10,
      color: '#facc15',
      line: { color: '#fef08a', width: 1 },
    },
    hoverinfo: 'skip',
    showlegend: false,
  }
}

function buildLayout(): Partial<Plotly.Layout> {
  return {
    xaxis: {
      title: { text: 'Frequency (GHz)', font: { color: '#9ca3af', size: 11 } },
      color: '#9ca3af',
      gridcolor: '#374151',
      zerolinecolor: '#4b5563',
      tickfont: { size: 10 },
    },
    yaxis: {
      title: { text: 'Power (dBm)', font: { color: '#9ca3af', size: 11 } },
      color: '#9ca3af',
      gridcolor: '#374151',
      zerolinecolor: '#4b5563',
      range: [yMin.value, props.refLevel],
      dtick: props.divDb,
      tickfont: { size: 10 },
    },
    paper_bgcolor: '#111827',
    plot_bgcolor: '#1f2937',
    margin: { t: 10, r: 20, b: 45, l: 55 },
    font: { color: '#d1d5db' },
    annotations: buildMarkerAnnotations(),
  }
}

const plotlyConfig: Partial<Plotly.Config> = {
  responsive: false,
  displayModeBar: true,
  modeBarButtonsToRemove: ['lasso2d', 'select2d'],
}

onMounted(() => {
  if (!plotDivRef.value) return

  const emptyTrace: Partial<Plotly.PlotData> = {
    x: [],
    y: [],
    type: 'scattergl' as Plotly.PlotType,
    mode: 'lines',
    line: { color: '#3b82f6', width: 1.5 },
    showlegend: false,
  }

  Plotly.newPlot(plotDivRef.value, [emptyTrace], buildLayout(), plotlyConfig)

  // Handle click events to place marker
  plotDivRef.value.on('plotly_click', (eventData: { points: Array<{ x: number }> }) => {
    if (eventData.points && eventData.points.length > 0) {
      // x is in GHz (display units), convert back to Hz
      const clickFreqGhz = eventData.points[0].x
      emit('plotClick', clickFreqGhz * 1e9)
    }
  })

  resizeObserver = new ResizeObserver(() => {
    if (plotDivRef.value) {
      Plotly.Plots.resize(plotDivRef.value)
    }
  })
  resizeObserver.observe(plotDivRef.value)
})

// React to data changes
watch(
  [() => props.sweepData, () => props.refLevel, () => props.divDb, () => props.markerFrequency, () => props.markerPower],
  () => {
    if (!plotDivRef.value) return

    const data = props.sweepData
    const traces: Partial<Plotly.PlotData>[] = []

    // Main spectrum trace
    if (data && data.frequency_hz.length > 0) {
      traces.push({
        x: data.frequency_hz.map((f: number) => f / 1e9),
        y: data.power_dbm,
        type: 'scattergl' as Plotly.PlotType,
        mode: 'lines',
        line: { color: '#3b82f6', width: 1.5 },
        showlegend: false,
      })
    } else {
      traces.push({
        x: [],
        y: [],
        type: 'scattergl' as Plotly.PlotType,
        mode: 'lines',
        line: { color: '#3b82f6', width: 1.5 },
        showlegend: false,
      })
    }

    // Marker trace (diamond)
    const markerTrace = buildMarkerTrace()
    if (markerTrace) {
      traces.push(markerTrace)
    }

    Plotly.react(plotDivRef.value, traces, buildLayout(), plotlyConfig)
  },
)

onUnmounted(() => {
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  if (plotDivRef.value) {
    Plotly.purge(plotDivRef.value)
  }
})
</script>

<template>
  <div ref="plotDivRef" class="w-full h-full min-h-0"></div>
</template>
