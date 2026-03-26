// WebSocket message types matching the V2 backend protocol.

// -- Param types --

export interface SpectrumParams {
  center_frequency_hz: number
  span_frequency_hz: number
  rbw_hz: number
  vbw_averages: number
  rbw_shape?: string  // 'hann' | 'blackman' | 'flattop'
}

export interface ConnectionConfig {
  websocket_url: string
  lo_serial: string
  qm_host: string
  lo_power_dbm: number
  burst_duration_ns?: number
}

// -- Frontend -> Backend (commands) --

export interface ConnectCommand {
  type: 'connect'
  config: {
    lo_serial: string
    lo_power_dbm: number
    qm_host: string
    burst_duration_ns?: number
  }
}

export interface StartSweepCommand {
  type: 'start_sweep'
  params: SpectrumParams
}

export interface StartContinuousCommand {
  type: 'start_continuous'
  params: SpectrumParams
}

export interface StopCommand {
  type: 'stop'
}

export interface UpdateParamsCommand {
  type: 'update_params'
  params: Partial<SpectrumParams>
}

export interface DisconnectCommand {
  type: 'disconnect'
}

export type OutgoingMessage =
  | ConnectCommand
  | StartSweepCommand
  | StartContinuousCommand
  | StopCommand
  | UpdateParamsCommand
  | DisconnectCommand

// -- Backend -> Frontend (responses) --

export interface SweepResultData {
  frequency_hz: number[]
  power_dbm: number[]
  num_points: number
  sweep_number: number
  elapsed_seconds: number
}

export interface SweepResultMessage {
  type: 'sweep_result'
  data: SweepResultData
}

export type ServerState =
  | 'disconnected'
  | 'connecting'
  | 'idle'
  | 'sweeping'
  | 'continuous'
  | 'error'

export interface StatusData {
  state: ServerState
  hardware_connected?: boolean
}

export interface StatusMessage {
  type: 'status'
  data: StatusData
}

export interface ErrorData {
  message: string
}

export interface ErrorMessage {
  type: 'error'
  data: ErrorData
}

export type IncomingMessage =
  | SweepResultMessage
  | StatusMessage
  | ErrorMessage
