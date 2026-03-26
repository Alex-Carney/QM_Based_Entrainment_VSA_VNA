import { reactive, ref } from 'vue'
import type {
  ConnectionConfig,
  IncomingMessage,
  ServerState,
  SweepParams,
  SweepResultData,
} from '../types/messages'
import { useWebSocket } from './useWebSocket'

export function useSweepStore() {
  const websocket = useWebSocket()

  const sweepParams = reactive<SweepParams>({
    center_frequency_hz: 6.68e9,
    span_frequency_hz: 5e6,
    frequency_step_hz: 10e3,
    number_of_averages: 50,
  })

  const connectionConfig = reactive<ConnectionConfig>({
    websocket_url: 'ws://localhost:8765',
    lo_serial: '10002F1B',
    qm_host: '192.168.88.10',
    lo_power_dbm: 21.0,
    readout_length_ns: 1000,
    window_type: 'HANN',
  })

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
    websocket.send({
      type: 'connect',
      config: {
        lo_serial: connectionConfig.lo_serial,
        lo_power_dbm: connectionConfig.lo_power_dbm,
        qm_host: connectionConfig.qm_host,
        readout_length_ns: connectionConfig.readout_length_ns,
        window_type: connectionConfig.window_type,
      },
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
      params: { ...sweepParams },
    })
  }

  function startContinuous() {
    sweepCount.value = 0
    lastError.value = null
    websocket.send({
      type: 'start_continuous',
      params: { ...sweepParams },
    })
  }

  function stop() {
    websocket.send({ type: 'stop' })
  }

  function updateParams(params: Partial<SweepParams>) {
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

    const rows = ['frequency_hz,power_dbm,phase_radians']
    for (let i = 0; i < data.frequency_hz.length; i++) {
      rows.push(`${data.frequency_hz[i]},${data.power_dbm[i]},${data.phase_radians[i]}`)
    }

    const csvContent = rows.join('\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `sweep_${new Date().toISOString().replace(/[:.]/g, '-')}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  return {
    // WebSocket
    websocketStatus: websocket.status,
    connectWebSocket,
    disconnectWebSocket,

    // State
    sweepParams,
    connectionConfig,
    latestSweepData,
    serverState,
    lastError,
    sweepCount,
    elapsedSeconds,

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
