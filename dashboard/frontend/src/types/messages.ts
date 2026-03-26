// WebSocket message types matching the backend protocol.

// -- Param types --

export interface SweepParams {
  center_frequency_hz: number
  span_frequency_hz: number
  frequency_step_hz: number
  number_of_averages: number
}

export interface ConnectionConfig {
  websocket_url: string
  lo_serial: string
  qm_host: string
  lo_power_dbm: number
  readout_length_ns: number
  window_type: string
}

// -- Frontend → Backend (commands) --

export interface ConnectCommand {
  type: 'connect'
  config: {
    lo_serial: string
    lo_power_dbm: number
    qm_host: string
    readout_length_ns: number
    window_type: string
  }
}

export interface StartSweepCommand {
  type: 'start_sweep'
  params: SweepParams
}

export interface StartContinuousCommand {
  type: 'start_continuous'
  params: SweepParams
}

export interface StopCommand {
  type: 'stop'
}

export interface UpdateParamsCommand {
  type: 'update_params'
  params: Partial<SweepParams>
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

// -- Backend → Frontend (responses) --

export interface SweepResultData {
  frequency_hz: number[]
  power_dbm: number[]
  phase_radians: number[]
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
