export interface CredentialIssuerInfo {
  id: string;
  institution_id: string;
  issuer_did: string;
  key_id: string;
  issuer_name: string;
  issuer_url: string | null;
  public_key_pem: string;
  public_key_multibase: string;
  algorithm: string;
  is_active: boolean;
  created_at: string | null;
}

export interface VerifiableCredentialItem {
  id: string;
  student_id: string;
  student_name: string | null;
  student_department: string | null;
  achievement_type: string;
  title: string;
  description: string;
  source_entity_type: string;
  source_entity_id: string;
  status: string;
  is_public_shareable: boolean;
  credential_hash: string;
  verification_url: string;
  issued_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  revocation_reason: string | null;
  credential_json: Record<string, unknown>;
}

export interface CredentialVerificationResult {
  credential_id: string | null;
  verification_status: 'VALID' | 'REVOKED' | 'EXPIRED' | 'TAMPERED' | 'NOT_FOUND';
  signature_valid: boolean;
  issuer_did: string | null;
  issuer_name: string | null;
  issued_at?: string | null;
  revoked_at?: string | null;
  revocation_reason?: string | null;
  student_name?: string | null;
  achievement_title?: string | null;
  details: string;
}

export interface EligibleCredentialSource {
  achievement_type: string;
  source_entity_id: string;
  label: string;
}

export interface ReportExportItem {
  id: string;
  report_category: string;
  title: string;
  student_id: string | null;
  filters: Record<string, unknown>;
  evidence_manifest: Array<{ section: string; count: number }>;
  checksum_sha256: string;
  status: string;
  payload: Record<string, unknown>;
  created_at: string | null;
}

export interface AccreditationCriterion {
  code: string;
  name: string;
  metrics: Record<string, unknown>;
  status: string;
}

export interface AccreditationPackItem {
  id: string;
  framework: 'NAAC' | 'NBA' | 'NIRF' | 'AICTE' | string;
  academic_year: string;
  title: string;
  include_synthetic_demo: boolean;
  criteria: AccreditationCriterion[];
  evidence_index: Array<{ category: string; description: string; count: number }>;
  data_gaps: string[];
  summary_metrics: Record<string, unknown>;
  checksum_sha256: string;
  status: 'DRAFT' | 'APPROVED_FOR_FILING' | 'ARCHIVED' | string;
  approval_note: string | null;
  created_at: string | null;
  approved_at: string | null;
}
