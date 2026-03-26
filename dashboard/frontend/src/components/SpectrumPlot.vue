<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import Plotly from 'plotly.js-dist-min'
import type { SweepResultData } from '../types/messages'

const props = defineProps<{
  sweepData: SweepResultData | null
}>()

const plotDivRef = ref<HTMLDivElement | null>(null)
let resizeObserver: ResizeObserver | null = null

const layout: Partial<Plotly.Layout> = {
  title: { text: 'Power Spectrum', font: { color: '#d1d5db', size: 14 } },
  xaxis: {
    title: { text: 'Frequency (MHz)', font: { color: '#9ca3af' } },
    color: '#9ca3af',
    gridcolor: '#374151',
    zerolinecolor: '#4b5563',
  },
  yaxis: {
    title: { text: 'Power (dBm)', font: { color: '#9ca3af' } },
    color: '#9ca3af',
    gridcolor: '#374151',
    zerolinecolor: '#4b5563',
  },
  paper_bgcolor: '#111827',
  plot_bgcolor: '#1f2937',
  margin: { t: 40, r: 20, b: 50, l: 60 },
  font: { color: '#d1d5db' },
}

const config: Partial<Plotly.Config> = {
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
  }

  Plotly.newPlot(plotDivRef.value, [emptyTrace], layout, config)

  resizeObserver = new ResizeObserver(() => {
    if (plotDivRef.value) {
      Plotly.Plots.resize(plotDivRef.value)
    }
  })
  resizeObserver.observe(plotDivRef.value)
})

watch(
  () => props.sweepData,
  (data) => {
    if (!plotDivRef.value || !data) return

    const trace: Partial<Plotly.PlotData> = {
      x: data.frequency_hz.map((f: number) => f / 1e6),
      y: data.power_dbm,
      type: 'scattergl' as Plotly.PlotType,
      mode: 'lines',
      line: { color: '#3b82f6', width: 1.5 },
    }

    Plotly.react(plotDivRef.value, [trace], layout, config)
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
