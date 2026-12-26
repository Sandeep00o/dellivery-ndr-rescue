export interface OperatorCredentials {
  operatorId: string;
  token: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  environment: string;
  database: string;
  tms_configured: boolean;
}

export interface OpsMetrics {
  total_ndr_shipments: number;
  active_conversations: number;
  resolved_conversations: number;
  pending_conversations: number;
  escalated_conversations: number;
  opted_out_conversations: number;
  closed_conversations: number;
  human_controlled_conversations: number;
  reattempts_scheduled: number;
  address_corrections: number;
  prepaid_conversions: number;
  rto_confirmed: number;
  failed_or_uncertain_writes: number;
  attention_shipments_count?: number;
  rescue_rate: number | null;
  median_resolution_minutes: number | null;
  generated_at: string;
}

export interface QueueItem {
  awb: string;
  brand: string;
  customer_phone_masked: string | null;
  city: string | null;
  pincode: string | null;
  shipment_status: string;
  payment_mode: string;
  cod_amount: number | null;
  opted_out: boolean;
  reason_code: string | null;
  attempt_no: number | null;
  language: string;
  conversation_id: string | null;
  conversation_status: string | null;
  conversation_state: string | null;
  control_mode: 'ai' | 'human';
  assigned_operator: string | null;
  has_failed_write: boolean;
  last_activity_at: string;
}

export interface QueueFacets {
  reasons: string[];
  languages: string[];
  statuses: string[];
}

export interface QueueListResponse {
  items: QueueItem[];
  total: number;
  page: number;
  per_page: number;
  facets: QueueFacets;
}

export interface QueueQuery {
  search?: string;
  status?: string;
  reason?: string;
  language?: string;
  control_mode?: 'ai' | 'human' | '';
  attention_only?: boolean;
  sort_by?: 'last_activity' | 'awb' | 'attempt_no' | 'status';
  sort_dir?: 'asc' | 'desc';
  page?: number;
  per_page?: number;
}

export interface WorkspaceMessage {
  id: string;
  seq_no: number;
  role: 'customer' | 'agent' | 'human_agent' | 'system' | string;
  text: string;
  language: string | null;
  intent: string | null;
  operator_id: string | null;
  created_at: string;
}

export interface WorkspaceAction {
  id: string;
  action_type: string;
  status: string;
  idempotency_key: string | null;
  payload_sanitized: Record<string, unknown>;
  result_summary: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface WorkspaceTMSOperation {
  id: string;
  idempotency_key: string;
  operation_type: string;
  status: string;
  attempt_count: number;
  last_http_status: number | null;
  last_error_type: string | null;
  last_error_message: string | null;
  response_summary: Record<string, unknown> | null;
  verification_note: string | null;
  updated_at: string;
}

export interface WorkspaceTimelineEvent {
  id: string;
  event_type: string;
  source: string;
  actor: string;
  occurred_at: string | null;
  description: string | null;
  metadata_sanitized: Record<string, unknown> | null;
  conversation_id: string | null;
  action_id: string | null;
  operation_id: string | null;
  created_at: string;
}

export interface WorkspaceNDR {
  ndr_id: string;
  reason_code: string;
  courier_remark: string | null;
  attempt_no: number;
  attempted_at: string;
  status: string;
}

export interface WorkspaceConversation {
  id: string;
  reason_code: string;
  language: string;
  state: string;
  status: string;
  control_mode: 'ai' | 'human';
  assigned_operator: string | null;
  taken_over_at: string | null;
  handed_back_at: string | null;
  takeover_version: number;
  reminder_count: number;
  outcome: string | null;
  opted_out: boolean;
  pending_action: string | null;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
}

export interface ShipmentWorkspace {
  awb: string;
  brand: string;
  status: string;
  payment_mode: string;
  cod_amount: number | null;
  city: string | null;
  pincode: string | null;
  preferred_language: string | null;
  customer_phone_masked: string | null;
  opted_out: boolean;
  latest_attempt_no: number | null;
  items_summary: Array<Record<string, unknown>> | null;
  last_synced_at: string | null;
  ndr_records: WorkspaceNDR[];
  conversation: WorkspaceConversation | null;
  messages: WorkspaceMessage[];
  actions: WorkspaceAction[];
  tms_operations: WorkspaceTMSOperation[];
  timeline: WorkspaceTimelineEvent[];
}

export interface TakeoverResponse {
  conversation_id: string;
  control_mode: 'ai' | 'human';
  assigned_operator: string | null;
  takeover_version: number;
  status: string;
}
