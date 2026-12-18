export interface GovernanceOverviewResponse {
  total_audited_events: number;
  decision_explanations_count: number;
  open_review_cases: number;
  fairness_analyses_completed: number;
  open_fairness_alerts: number;
  audit_integrity_status: string;
  latest_integrity_check: GovernanceIntegrityCheck | null;
  model_monitoring_alerts: number;
  recent_events: GovernanceAuditEventItem[];
}

export interface GovernanceDecisionItem {
  id: string;
  decision_type: string;
  source_module: string;
  student_id: string | null;
  entity_type: string;
  entity_id: string;
  company_id: string | null;
  decision_status: string;
  applied_version: string;
  input_data_references: Array<Record<string, unknown>>;
  evidence_references: Array<Record<string, unknown>>;
  positive_factors: Array<Record<string, unknown>>;
  negative_factors: Array<Record<string, unknown>>;
  missing_information: string[];
  confidence_or_uncertainty: string | null;
  limitations: string;
  human_review_status: string;
  decision_timestamp: string | null;
}

export interface FairnessGroupMetric {
  group: string;
  numerator: number;
  denominator: number;
  selection_rate: number;
  selection_rate_pct: number;
  ci_95: [number, number] | null;
  meets_min_sample: boolean;
  selection_rate_ratio: number | null;
  flagged: boolean;
}

export interface GovernanceFairnessRunItem {
  id: string;
  outcome_metric: string;
  grouping_attribute: string;
  reference_group: string | null;
  status: string;
  overall_sample_size: number;
  missing_group_count: number;
  min_sample_size: number;
  disparity_threshold: number;
  config_version: number;
  include_synthetic_demo: boolean;
  group_metrics: FairnessGroupMetric[];
  limitations: string;
  created_at: string | null;
}

export interface GovernanceFairnessAlertItem {
  id: string;
  run_id: string;
  outcome_metric: string;
  flagged_group: string;
  reference_group: string;
  selection_rate_ratio: number | null;
  status: string;
  review_note: string | null;
  created_at: string | null;
}

export interface GovernanceAuditEventItem {
  id: string;
  sequence_num: number;
  actor_user_id: string | null;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  source_module: string;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  reason: string | null;
  related_decision_id: string | null;
  policy_or_model_version: string | null;
  previous_event_hash: string;
  integrity_hash: string;
  created_at: string | null;
}

export interface GovernanceIntegrityCheck {
  id: string;
  status: string;
  events_checked: number;
  broken_sequences: Array<{ event_id: string; sequence_num: number; action: string; reasons: string[] }>;
  summary: string;
  checked_at: string | null;
  limitation_note: string;
}

export interface GovernanceReviewCaseItem {
  id: string;
  trigger_type: string;
  priority: string;
  status: string;
  related_decision_id: string | null;
  entity_type: string;
  entity_id: string;
  student_id: string | null;
  assigned_reviewer_id: string | null;
  title: string;
  description: string;
  resolution: string | null;
  resolution_reason: string | null;
  previous_decision_ref: string | null;
  new_decision_ref: string | null;
  created_at: string | null;
  comments: Array<{
    id: string;
    author_user_id: string;
    author_role: string;
    comment: string;
    created_at: string | null;
  }>;
}

export interface GovernancePolicyItem {
  id: string;
  version_number: number;
  fairness_min_sample_size: number;
  four_fifths_threshold: number;
  audit_retention_days: number;
  recruiter_explanation_redaction: boolean;
  sensitive_demographic_collection_enabled: boolean;
  notes: string | null;
  is_active: boolean;
  created_at: string | null;
}

export interface GovernanceModelMonitoringResponse {
  status: string;
  message: string;
  model_versions: Array<{
    id: string;
    version_number: number;
    algorithm: string;
    approval_status: string;
    metrics: Record<string, unknown>;
    limitations: string | null;
  }>;
  monitoring_runs: Array<{
    id: string;
    model_version_id: string;
    evaluated_predictions_count: number;
    realized_outcomes_count: number;
    live_accuracy: number | null;
    live_brier_score: number | null;
    drift_flags: string[];
    checked_at: string | null;
  }>;
}
