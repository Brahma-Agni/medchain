export type Role = 'patient' | 'doctor' | 'lab_technician' | 'hospital_admin' | 'auditor' | 'researcher';

export interface User {
  user_id: string;
  username: string;
  role: Role;
  patient_id?: string;
}

export interface Patient {
  patient_id: string;
  display_name: string;
  date_of_birth?: string;
  conditions?: string[];
  allergies?: string[];
  provider_id?: string;
  organization_id?: string;
  status?: string;
  synthetic?: boolean;
  profile_version?: number;
}

export interface PatientInput {
  patient_id?: string;
  display_name: string;
  date_of_birth?: string;
  sex?: string;
  allergies: string[];
  conditions: string[];
  provider_id?: string;
  organization_id?: string;
  status?: string;
  synthetic: true;
}

export interface PatientUpdateInput extends Partial<Omit<PatientInput, 'patient_id' | 'synthetic'>> {
  synthetic?: true;
}

export interface PatientImportInput {
  source_format: 'csv' | 'json';
  source_system: string;
  synthetic: true;
  content: string;
  idempotency_key?: string;
}

export interface PatientImportReport {
  job_id?: string;
  status?: string;
  received?: number;
  accepted?: number;
  imported?: number;
  duplicates?: number;
  rejected?: number;
  rows: { row: number; patient_id?: string; status: string; error?: string; patient?: Patient }[];
}

export interface MedicalRecord {
  record_id: string;
  patient_id: string;
  record_type: string;
  occurred_at: string;
  summary: string;
  payload?: Record<string, unknown>;
  provider_id?: string;
  organization_id?: string;
  synthetic?: boolean;
  version?: number;
  supersedes_record_id?: string | null;
  status?: string;
}

export interface SyntheticRecordInput {
  synthetic: true;
  record_type: 'consultation' | 'diagnosis' | 'lab_report' | 'prescription' | 'history';
  occurred_at: string;
  summary: string;
  notes: string;
}

export interface Verification {
  status: 'VALID' | 'INVALID' | 'INCOMPLETE' | 'NOT_CHECKED' | string;
  checked_blocks: number;
  checked_records?: number;
  issues?: { category: string; message: string; ledger_type?: string; index?: number }[];
}

export interface PatientBundle {
  patient: Patient;
  records: MedicalRecord[];
  timeline: MedicalRecord[];
  verification: Verification;
}

export interface Session {
  token: string;
  user: User;
}

export interface StoredQr {
  token_id: string;
  patient_id: string;
  scopes: string[];
  expires_at: string;
  revoked_at?: string | null;
  max_uses: number;
  uses: number;
}

export interface QrGrant {
  token_id: string;
  token: string;
  access_url: string;
  scopes: string[];
  expires_at: string;
  max_uses: number;
}

export interface QrResult {
  patient_id: string;
  patient?: Patient;
  records?: MedicalRecord[];
  medical_ledger?: Record<string, unknown>[];
  audit_ledger?: Record<string, unknown>[];
  verification?: Verification;
  scopes: string[];
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/+$/, '');

async function request<T>(path: string, options: { token?: string; method?: string; body?: unknown } = {}): Promise<T> {
  const response = await fetch(`${baseUrl}${path}`, {
    method: options.method || 'GET',
    headers: {
      ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}),
    },
    ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = await response.json() as { detail?: string };
      if (payload.detail) message = payload.detail;
    } catch { /* Keep the status-only message for non-JSON errors. */ }
    throw new ApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string }>('/health/ready'),
  login: (username: string, password: string) => request<Omit<Session, 'token'> & { access_token: string }>('/api/v1/auth/login', { method: 'POST', body: { username, password } }),
  seed: (token: string) => request<{ patients: number; records: number }>('/api/v1/demo/seed', { method: 'POST', token }),
  patients: (token: string) => request<{ items: Patient[] }>('/api/v1/patients?limit=100', { token }),
  createPatient: (token: string, body: PatientInput) => request<Patient>('/api/v1/patients', { method: 'POST', token, body }),
  updatePatient: (token: string, patientId: string, body: PatientUpdateInput) => request<Patient>(`/api/v1/patients/${encodeURIComponent(patientId)}`, { method: 'PUT', token, body }),
  patientVersions: (token: string, patientId: string) => request<{ items: { version: number; created_at: string; actor_id?: string; supersedes_version?: number; profile: Patient }[] }>(`/api/v1/patients/${encodeURIComponent(patientId)}/versions`, { token }),
  previewPatientImport: (token: string, body: PatientImportInput) => request<PatientImportReport>('/api/v1/patients/import/preview', { method: 'POST', token, body }),
  importPatients: (token: string, body: PatientImportInput) => request<PatientImportReport>('/api/v1/patients/import', { method: 'POST', token, body }),
  bundle: (token: string, patientId: string) => request<PatientBundle>(`/api/v1/patients/${encodeURIComponent(patientId)}/bundle`, { token }),
  createRecord: (token: string, patientId: string, body: SyntheticRecordInput) => request<MedicalRecord>(`/api/v1/patients/${encodeURIComponent(patientId)}/records`, { method: 'POST', token, body }),
  amendRecord: (token: string, patientId: string, recordId: string, body: SyntheticRecordInput) => request<MedicalRecord>(`/api/v1/patients/${encodeURIComponent(patientId)}/records/${encodeURIComponent(recordId)}/amend`, { method: 'POST', token, body }),
  verify: (token: string, patientId: string) => request<Verification>(`/api/v1/patients/${encodeURIComponent(patientId)}/verify`, { method: 'POST', token }),
  ledger: (token: string, patientId: string, kind: 'medical' | 'audit') => request<{ items: Record<string, unknown>[] }>(`/api/v1/patients/${encodeURIComponent(patientId)}/${kind}-ledger`, { token }),
  accessHistory: (token: string, patientId: string) => request<{ items: Record<string, unknown>[] }>(`/api/v1/patients/${encodeURIComponent(patientId)}/access-history`, { token }),
  checkpoints: (token: string, patientId: string) => request<{ items: Record<string, unknown>[] }>(`/api/v1/patients/${encodeURIComponent(patientId)}/checkpoints`, { token }),
  issueQr: (token: string, patientId: string, scopes: string[]) => request<QrGrant>(`/api/v1/patients/${encodeURIComponent(patientId)}/qr`, { method: 'POST', token, body: { scopes, expires_in_minutes: 15, max_uses: 1 } }),
  revokeQr: (token: string, patientId: string, tokenId: string) => request<{ revoked: boolean }>(`/api/v1/patients/${encodeURIComponent(patientId)}/qr/${encodeURIComponent(tokenId)}/revoke`, { method: 'POST', token }),
  qrCredentials: (token: string, patientId: string) => request<{ items: StoredQr[] }>(`/api/v1/patients/${encodeURIComponent(patientId)}/qr`, { token }),
  validateQr: (sessionToken: string | undefined, token: string) => request<QrResult>('/api/v1/access/validate', { method: 'POST', token: sessionToken, body: { token } }),
  import: (token: string, format: 'csv' | 'json' | 'fhir', source_system: string, content: string) => request<Record<string, unknown>>(`/api/v1/migration/${format}`, { method: 'POST', token, body: { source_system, content, synthetic: true } }),
  tamper: (token: string, patientId: string, recordId: string, reset = false) => request<{ tampered?: boolean; restored?: boolean; verification: Verification }>(`/api/v1/demo/patients/${encodeURIComponent(patientId)}/tamper${reset ? '/reset' : ''}`, { method: 'POST', token, body: { record_id: recordId } }),
};
