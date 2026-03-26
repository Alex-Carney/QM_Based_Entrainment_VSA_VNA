import { ref } from 'vue'

// useMarker — one marker, click to place, peak search.
// Marker persists across sweeps at the same frequency.
export function useMarker() {
  const markerFrequency = ref<number | null>(null)
  const markerPower = ref<number | null>(null)

  function placeMarker(frequencyHz: number[], powerDbm: number[], clickFreqHz: number) {
    if (frequencyHz.length === 0) return
    // Find nearest data point to click position
    let nearestIndex = 0
    let nearestDistance = Math.abs(frequencyHz[0] - clickFreqHz)
    for (let i = 1; i < frequencyHz.length; i++) {
      const distance = Math.abs(frequencyHz[i] - clickFreqHz)
      if (distance < nearestDistance) {
        nearestDistance = distance
        nearestIndex = i
      }
    }
    markerFrequency.value = frequencyHz[nearestIndex]
    markerPower.value = powerDbm[nearestIndex]
  }

  function peakSearch(frequencyHz: number[], powerDbm: number[]) {
    if (frequencyHz.length === 0) return
    let maxIndex = 0
    let maxPower = powerDbm[0]
    for (let i = 1; i < powerDbm.length; i++) {
      if (powerDbm[i] > maxPower) {
        maxPower = powerDbm[i]
        maxIndex = i
      }
    }
    markerFrequency.value = frequencyHz[maxIndex]
    markerPower.value = powerDbm[maxIndex]
  }

  // Update marker power when sweep data refreshes (keeps same frequency)
  function updateMarkerOnSweep(frequencyHz: number[], powerDbm: number[]) {
    if (markerFrequency.value === null || frequencyHz.length === 0) return
    // Snap to nearest frequency in new data
    let nearestIndex = 0
    let nearestDistance = Math.abs(frequencyHz[0] - markerFrequency.value)
    for (let i = 1; i < frequencyHz.length; i++) {
      const distance = Math.abs(frequencyHz[i] - markerFrequency.value)
      if (distance < nearestDistance) {
        nearestDistance = distance
        nearestIndex = i
      }
    }
    markerFrequency.value = frequencyHz[nearestIndex]
    markerPower.value = powerDbm[nearestIndex]
  }

  function clearMarker() {
    markerFrequency.value = null
    markerPower.value = null
  }

  return {
    markerFrequency,
    markerPower,
    placeMarker,
    peakSearch,
    updateMarkerOnSweep,
    clearMarker,
  }
}
