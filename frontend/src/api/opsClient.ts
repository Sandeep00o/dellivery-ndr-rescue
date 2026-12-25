import type {
  HealthResponse,
  OperatorCredentials,
  OpsMetrics,
  QueueListResponse,
  QueueQuery,
  ShipmentWorkspace,
  TakeoverResponse,
  WorkspaceMessage,
} from '../types/ops';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  creds: OperatorCredentials | null,
  options: RequestInit = {}
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    ...(options.headers as Record<string, string> | undefined),
  };

  if (creds) {
    headers['X-Operator-Token'] = creds.token;
    headers['X-Operator-Id'] = creds.operatorId;
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const body = await resp.json();
      if (body?.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // Keep default HTTP status message
    }
    throw new ApiError(resp.status, detail);
  }

  return (await resp.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health', null);
}

export function verifyOperator(
  creds: OperatorCredentials
): Promise<{ operator_id: string; authenticated: boolean }> {
  return request('/api/ops/auth/me', creds);
}

export function fetchMetrics(creds: OperatorCredentials): Promise<OpsMetrics> {
  return request<OpsMetrics>('/api/ops/metrics', creds);
}

export function fetchQueue(
  creds: OperatorCredentials,
  query: QueueQuery
): Promise<QueueListResponse> {
  const params = new URLSearchParams();
  if (query.search) params.set('search', query.search);
  if (query.status) params.set('status', query.status);
  if (query.reason) params.set('reason', query.reason);
  if (query.language) params.set('language', query.language);
  if (query.control_mode) params.set('control_mode', query.control_mode);
  if (query.attention_only) params.set('attention_only', 'true');
  if (query.sort_by) params.set('sort_by', query.sort_by);
  if (query.sort_dir) params.set('sort_dir', query.sort_dir);
  if (query.page) params.set('page', String(query.page));
  if (query.per_page) params.set('per_page', String(query.per_page));
  const qs = params.toString();
  return request<QueueListResponse>(`/api/ops/shipments${qs ? `?${qs}` : ''}`, creds);
}

export function fetchWorkspace(
  creds: OperatorCredentials,
  awb: string
): Promise<ShipmentWorkspace> {
  return request<ShipmentWorkspace>(`/api/ops/shipments/${encodeURIComponent(awb)}`, creds);
}

export function takeoverConversation(
  creds: OperatorCredentials,
  conversationId: string
): Promise<TakeoverResponse> {
  return request<TakeoverResponse>(
    `/api/ops/conversations/${encodeURIComponent(conversationId)}/takeover`,
    creds,
    { method: 'POST' }
  );
}

export function sendHumanMessage(
  creds: OperatorCredentials,
  conversationId: string,
  text: string
): Promise<{ message: WorkspaceMessage }> {
  return request<{ message: WorkspaceMessage }>(
    `/api/ops/conversations/${encodeURIComponent(conversationId)}/messages`,
    creds,
    { method: 'POST', body: JSON.stringify({ text }) }
  );
}

export function handbackConversation(
  creds: OperatorCredentials,
  conversationId: string
): Promise<TakeoverResponse> {
  return request<TakeoverResponse>(
    `/api/ops/conversations/${encodeURIComponent(conversationId)}/handback`,
    creds,
    { method: 'POST' }
  );
}

/** Deduplicate messages strictly by `id` and order chronologically by `seq_no`. */
export function mergeMessages(
  existing: WorkspaceMessage[],
  incoming: WorkspaceMessage[]
): WorkspaceMessage[] {
  const byId = new Map<string, WorkspaceMessage>();
  for (const m of existing) byId.set(m.id, m);
  for (const m of incoming) byId.set(m.id, m);
  return Array.from(byId.values()).sort((a, b) => a.seq_no - b.seq_no);
}
