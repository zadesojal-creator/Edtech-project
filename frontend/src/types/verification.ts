export type UserRole = 'student' | 'tnp_admin' | 'recruiter';

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  institution_id: string;
  institution_name?: string | null;
  institution_code?: string | null;
  student_roll_no?: string | null;
  department?: string | null;
  graduation_year?: number | null;
  is_synthetic_demo: boolean;
}

export type VerificationStatus =
  | 'PENDING'
  | 'PROCESSING'
  | 'VERIFIED'
  | 'PARTIALLY_VERIFIED'
  | 'NEEDS_REVIEW'
  | 'INSUFFICIENT_EVIDENCE'
  | 'UNSUPPORTED'
  | 'UNVERIFIED'
  | 'VERIFICATION_FAILED';

export interface ShowcaseInfo {
  can_showcase_to_recruiter?: boolean;
  can_showcase?: boolean;
  showcase_as_verified?: boolean;
  visibility_label: 'ALLOWED' | 'PARTIAL_LABELED' | 'PENDING_REVIEW' | 'RESTRICTED' | string;
  policy_reason?: string;
  is_admin_override?: boolean;
}

export interface StudentPlatformProfile {
  id: string;
  student_id: string;
  institution_id: string;
  submitted_url: string;
  normalized_url: string;
  platform: string;
  username: string | null;
  is_supported: boolean;
  verification_status: VerificationStatus;
  processing_stage: string;
  verification_level: number;
  verification_score: number | null;
  evidence_coverage: number;
  rule_version: number;
  status_explanation: string | null;
  ownership_status: string;
  ownership_method: string | null;
  ownership_challenge_token: string | null;
  ownership_evidence_ref: string | null;
  ownership_verified_at: string | null;
  has_authorized_evidence: boolean;
  last_verified_at: string | null;
  is_synthetic_demo: boolean;
  created_at: string | null;
  showcase: ShowcaseInfo;
}

export interface DetectedUrlResult {
  submitted_url: string;
  normalized_url: string | null;
  domain: string | null;
  platform: string | null;
  username: string | null;
  supported: boolean;
  valid: boolean;
  duplicate_in_batch: boolean;
  reason: string | null;
}

export interface VerificationRunStatus {
  run_id: string;
  status: string;
  total_profiles: number;
  completed_profiles: number;
  failed_profiles: number;
  profile_progress: Record<
    string,
    {
      stage: string;
      status: string;
      error?: string | null;
      updated_at?: string;
    }
  >;
  started_at?: string;
  finished_at?: string | null;
}

export interface CollectedMetricItem {
  metric_name: string;
  metric_value: number | null;
  metric_unit: string | null;
  normalized_score: number | null;
  source_platform: string;
  evidence_source: string;
  evidence_url: string | null;
  confidence: number;
  collected_successfully: boolean;
  collected_at: string | null;
}

export interface IndividualProfileReport {
  report_type: 'INDIVIDUAL';
  profile_id: string;
  student_id: string;
  platform: string;
  submitted_url: string;
  normalized_url: string;
  username: string | null;
  is_supported: boolean;
  account_existence: boolean;
  ownership: {
    status: string;
    method: string | null;
    evidence_ref: string | null;
    verified_at: string | null;
  };
  verification_score: number | null;
  evidence_coverage: number;
  verification_level: number;
  rule_version: number;
  final_status: VerificationStatus;
  verification_explanation: string | null;
  collected_metrics: CollectedMetricItem[];
  missing_metrics: CollectedMetricItem[];
  suspicious_indicators: Array<{
    id: string;
    anomaly_code: string;
    severity: string;
    description: string;
    evidence_detail?: Record<string, unknown>;
  }>;
  scoring_breakdown: Array<{
    metric_name: string;
    weight: number;
    raw_value: number | null;
    unit: string | null;
    normalized_score: number | null;
    weighted_contribution_of_100: number | null;
    collected: boolean;
    evidence_source: string;
  }>;
  mandatory_checks: Record<string, boolean>;
  activity_summary: Record<string, unknown>;
  recommendations: string[];
  evidence_items?: Array<{
    id: string;
    evidence_type: string;
    source_url: string | null;
    reliability: string;
    collected_successfully: boolean;
    raw_payload: Record<string, unknown> | null;
    error_detail: string | null;
    collected_at: string | null;
  }>;
  recruiter_showcase: {
    can_showcase: boolean;
    showcase_as_verified: boolean;
    visibility_label: string;
    policy_reason: string;
    is_admin_override: boolean;
  };
  last_verified_at: string | null;
  is_synthetic_demo: boolean;
}

export interface ConsolidatedReport {
  report_type: 'CONSOLIDATED';
  student: UserProfile;
  summary: {
    total_profiles_submitted: number;
    supported_platforms_count: number;
    verified_profiles: number;
    partially_verified_profiles: number;
    unverified_profiles: number;
    requiring_review: number;
    insufficient_evidence_profiles: number;
    unsupported_profiles: number;
    failed_profiles: number;
    average_evidence_coverage: number;
    note: string;
  };
  profiles: Array<{
    profile_id: string;
    platform: string;
    username: string | null;
    url: string;
    is_supported: boolean;
    score: number | null;
    evidence_coverage: number;
    verification_level: number;
    status: VerificationStatus;
    ownership_status: string;
    explanation: string | null;
    visibility: ShowcaseInfo;
    last_verified_at: string | null;
  }>;
  recommendations: string[];
  generated_at: string;
}

export interface ThresholdConfig {
  platform: string;
  version: number;
  verified_min_score: number;
  partially_verified_min_score: number;
  min_evidence_coverage: number;
  require_ownership_for_verified: boolean;
  allow_partial_showcase: boolean;
  weights: Record<string, number>;
  rule_version: number;
}
