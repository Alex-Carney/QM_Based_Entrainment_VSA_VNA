import { computed, reactive, ref } from 'vue'
import type {
  ConnectionConfig,
  IncomingMessage,
  ServerState,
  SpectrumParams,
  SweepResultData,
} from '../types/messages'
import { useWebSocket } from './useWebSocket'

export function useSweepStore() {
  const websocket = useWebSocket()

  const spectrumParams = reactive<SpectrumParams>({
    center_frequency_hz: 6.68e9,
    span_frequency_hz: 5e6,
    rbw_hz: 1000,
    vbw_averages: 1,
    rbw_shape: 'hann',
  })

  const connectionConfig = reactive<ConnectionConfig>({
    websocket_url: 'ws://100.85.7.68:8765',
    lo_serial: '10002F1B',
    qm_host: '192.168.88.10',
    lo_power_dbm: 21.0,
    burst_duration_ns: 10_000_000,
  })

  // Amplitude controls
  const refLevel = ref(-10)   // dBm (y-axis top)
  const divDb = ref(10)       // dB per division

  // Frequency linkage: derived start/stop from center/span
  const startFrequencyHz = computed(() =>
    spectrumParams.center_frequency_hz - spectrumParams.span_frequency_hz / 2
  )
  const stopFrequencyHz = computed(() =>
    spectrumParams.center_frequency_hz + spectrumParams.span_frequency_hz / 2
  )

  function setCenter(centerHz: number) {
    spectrumParams.center_frequency_hz = centerHz
  }

  function setSpan(spanHz: number) {
    spectrumParams.span_frequency_hz = spanHz
  }

  function setStartStop(startHz: number, stopHz: number) {
    // Derive center and span from start/stop
    spectrumParams.center_frequency_hz = (startHz + stopHz) / 2
    spectrumParams.span_frequency_hz = stopHz - startHz
  }

  function fullSpan() {
    // Full span = 80 MHz (usable IF bandwidth)
    spectrumParams.span_frequency_hz = 80e6
  }

  const latestSweepData = ref<SweepResultData | null>(null)
  const serverState = ref<ServerState>('disconnected')
  const lastError = ref<string | null>(null)
  const sweepCount = ref(0)
  const elapsedSeconds = ref(0)

  // Debounce timer for updateParams
  let updateParamsTimer: ReturnType<typeof setTimeout> | null = null

  // Handle incoming messages from backend
  websocket.onMessage((message: IncomingMessage) => {
    switch (message.type) {
      case 'sweep_result':
        latestSweepData.value = message.data
        sweepCount.value = message.data.sweep_number
        elapsedSeconds.value = message.data.elapsed_seconds
        lastError.value = null
        break

      case 'status':
        serverState.value = message.data.state
        break

      case 'error':
        lastError.value = message.data.message
        break
    }
  })

  function connectWebSocket() {
    sweepCount.value = 0
    elapsedSeconds.value = 0
    latestSweepData.value = null
    lastError.value = null
    websocket.connect(connectionConfig.websocket_url)
  }

  function disconnectWebSocket() {
    websocket.disconnect()
    serverState.value = 'disconnected'
    sweepCount.value = 0
    elapsedSeconds.value = 0
  }

  function sendConnect() {
    const config: Record<string, unknown> = {
      lo_serial: connectionConfig.lo_serial,
      lo_power_dbm: connectionConfig.lo_power_dbm,
      qm_host: connectionConfig.qm_host,
    }
    if (connectionConfig.burst_duration_ns) {
      config.burst_duration_ns = connectionConfig.burst_duration_ns
    }
    websocket.send({
      type: 'connect',
      config: config as ConnectCommandConfig,
    })
  }

  function sendDisconnect() {
    websocket.send({ type: 'disconnect' })
    sweepCount.value = 0
    elapsedSeconds.value = 0
  }

  function startSweep() {
    sweepCount.value = 0
    lastError.value = null
    websocket.send({
      type: 'start_sweep',
      params: { ...spectrumParams },
    })
  }

  function startContinuous() {
    sweepCount.value = 0
    lastError.value = null
    websocket.send({
      type: 'start_continuous',
      params: { ...spectrumParams },
    })
  }

  function stop() {
    websocket.send({ type: 'stop' })
  }

  function updateParams(params: Partial<SpectrumParams>) {
    // Debounce: wait 300ms after last call before sending
    if (updateParamsTimer !== null) {
      clearTimeout(updateParamsTimer)
    }
    updateParamsTimer = setTimeout(() => {
      updateParamsTimer = null
      websocket.send({
        type: 'update_params',
        params,
      })
    }, 300)
  }

  function exportCsv() {
    const data = latestSweepData.value
    if (!data) return

    const rows = ['frequency_hz,power_dbm']
    for (let i = 0; i < data.frequency_hz.length; i++) {
      rows.push(`${data.frequency_hz[i]},${data.power_dbm[i]}`)
    }

    const csvContent = rows.join('\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `spectrum_${new Date().toISOString().replace(/[:.]/g, '-')}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  return {
    // WebSocket
    websocketStatus: websocket.status,
    connectWebSocket,
    disconnectWebSocket,

    // State
    spectrumParams,
    connectionConfig,
    latestSweepData,
    serverState,
    lastError,
    sweepCount,
    elapsedSeconds,

    // Amplitude
    refLevel,
    divDb,

    // Frequency linkage
    startFrequencyHz,
    stopFrequencyHz,
    setCenter,
    setSpan,
    setStartStop,
    fullSpan,

    // Actions
    sendConnect,
    sendDisconnect,
    startSweep,
    startContinuous,
    stop,
    updateParams,
    exportCsv,
  }
}

// Internal helper type for connect command config
type ConnectCommandConfig = {
  lo_serial: string
  lo_power_dbm: number
  qm_host: string
  burst_duration_ns?: number
}
