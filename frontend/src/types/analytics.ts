export interface AnalyticsOverviewResponse {
  historical_actuals: {
    sample_size_students: number;
    excluded_synthetic_demo_students: number;
    date_range: string;
    funnel: {
      total_non_mock_drives: number;
      completed_drives: number;
      active_drives: number;
      total_non_withdrawn_applications: number;
      withdrawn_applications_excluded: number;
      unique_applicant_students: number;
      shortlisted_applications: number;
      interview_stage_applications: number;
      offers_released: number;
      offers_accepted: number;
      unique_students_with_offers: number;
      unique_students_accepted_offers: number;
      application_to_shortlist_pct: number | null;
      shortlist_to_offer_pct: number | null;
      offer_acceptance_pct: number | null;
    };
    cohorts: CohortEdaRow[];
  };
  data_readiness: {
    settled_labeled_students: number;
    positive_offer_students: number;
    negative_settled_students: number;
    censored_active_students: number;
    minimum_required_samples: number;
    minimum_per_class: number;
    ready_for_modeling: boolean;
    status: string;
    reason: string;
  };
  predictive_status: {
    has_approved_model: boolean;
    approved_model: PredictiveModelVersionItem | null;
    latest_predictions_count: number;
    latest_training_run: {
      id: string;
      status: string;
      message: string;
      created_at: string | null;
    } | null;
    status: string;
    advisory_notice: string;
  };
  support_interventions: {
    total_recommendations: number;
    pending_review: number;
  };
}

export interface CohortEdaRow {
  cohort_label: string;
  graduation_year: number | null;
  department: string;
  total_students: number;
  participating_students: number;
  unique_placed_students: number;
  placement_rate_of_total_pct: number | null;
  placement_rate_of_participating_pct: number | null;
  denominator_note: string;
}

export interface HistoricalPlacementEda {
  data_layer: string;
  include_synthetic_demo: boolean;
  excluded_synthetic_demo_students: number;
  sample_size_students: number;
  date_range: string;
  funnel: AnalyticsOverviewResponse['historical_actuals']['funnel'];
  cohorts: CohortEdaRow[];
  monthly_trend: Array<{ month: string; drives: number; applications: number; offers: number }>;
  company_role_demand: Array<{
    company_name: string;
    role_title: string;
    drives_count: number;
    openings_total: number;
    applications_count: number;
    offers_count: number;
  }>;
  interpretation_note: string;
}

export interface SkillRelationshipResponse {
  status: string;
  sample_size: number;
  relationships: Array<{
    skill_name: string;
    sample_size: number;
    students_with_skill: number;
    placed_with_skill: number;
    placement_rate_with_skill_pct: number;
    placement_rate_without_skill_pct: number | null;
    correlation: number;
  }>;
  message: string;
  statistical_caveat: string;
}

export interface DataQualityReport {
  evaluated_at: string;
  include_synthetic_demo: boolean;
  total_students_in_tenant: number;
  excluded_synthetic_demo_students: number;
  eligible_student_records: number;
  drives_summary: {
    total_drives: number;
    settled_completed_drives: number;
    active_open_drives_censored: number;
    cancelled_or_archived_drives: number;
    mock_drive_campaigns_excluded: number;
  };
  data_hygiene: {
    duplicate_roll_numbers: string[];
    duplicate_application_pairs: number;
    withdrawn_applications_excluded: number;
    multi_offer_students_deduplicated: number;
    future_or_invalid_timestamps: number;
  };
  missingness_summary: {
    students_missing_cgpa: number;
    students_without_submitted_assessments: number;
    students_without_active_skills: number;
    missing_value_policy: string;
  };
  modeling_population: AnalyticsOverviewResponse['data_readiness'];
  excluded_sensitive_attributes: string[];
}

export interface DatasetSnapshotSummary {
  id: string;
  version_number: number;
  transformation_version: string;
  observation_cutoff: string | null;
  outcome_window_days: number;
  include_synthetic_demo: boolean;
  record_count: number;
  positive_count: number;
  negative_count: number;
  censored_count: number;
  excluded_records_summary: Record<string, number>;
  created_at: string | null;
}

export interface PredictiveModelVersionItem {
  id: string;
  registry_id: string;
  dataset_snapshot_id: string;
  version_number: number;
  algorithm: string;
  feature_list: string[];
  metrics: Record<string, number | boolean | null>;
  validation_method: string;
  fairness_report: {
    department_groups: Array<{
      group: string;
      sample_size: number;
      predicted_positive_rate: number | null;
      false_negative_rate: number | null;
      false_positive_rate: number | null;
    }>;
    four_fifths_impact_ratio: number | null;
    disparate_impact_warning: boolean;
    note: string;
  };
  feature_importances: Array<{
    feature: string;
    description: string;
    relative_importance: number;
    direction: string;
  }>;
  limitations: string | null;
  approval_status: string;
  approved_by_user_id: string | null;
  approved_at: string | null;
  created_at: string | null;
}

export interface ModelsRegistryResponse {
  models: PredictiveModelVersionItem[];
  training_runs: Array<{
    id: string;
    dataset_snapshot_id: string;
    status: string;
    candidate_results: Array<{
      algorithm: string;
      description: string;
      metrics: Record<string, number | null>;
      composite_score: number;
      disparate_impact_warning: boolean;
      four_fifths_impact_ratio: number | null;
    }>;
    selected_model_version_id: string | null;
    message: string | null;
    created_at: string | null;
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

export interface StudentPredictionItem {
  id: string;
  model_version_id: string;
  student_id: string;
  student_name: string | null;
  student_roll_no: string | null;
  department: string | null;
  graduation_year: number | null;
  prediction_target: string;
  predicted_probability: number | null;
  readiness_label: string;
  confidence_note: string | null;
  data_completeness_pct: number;
  contributing_features: {
    top_factors: Array<{
      feature: string;
      value: number | null;
      status: string;
      relative_importance: number;
      direction: string;
    }>;
    missing_features: string[];
    anomalies: string[];
  };
  limitations: string | null;
  predicted_at: string | null;
}

export interface CohortForecastItem {
  id: string;
  model_version_id: string;
  cohort_label: string;
  denominator_type: string;
  cohort_size: number;
  historical_rate_pct: number | null;
  predicted_rate_pct: number | null;
  uncertainty_interval: { ci_95_pct: [number, number] | null; evaluated_students: number } | null;
  status: string;
  created_at: string | null;
}

export interface DemandForecastItem {
  id: string;
  target_metric: string;
  horizon_months: number;
  historical_series: Array<{ month: string; value: number }>;
  forecast_series: Array<{
    month: string;
    predicted_value: number;
    lower_bound: number;
    upper_bound: number;
  }>;
  baseline_mae: number | null;
  model_mae: number | null;
  status: string;
  assumptions: string | null;
  created_at: string | null;
}

export interface InterventionItem {
  id: string;
  student_id: string;
  student_name: string | null;
  student_roll_no: string | null;
  department: string | null;
  graduation_year: number | null;
  trigger_code: string;
  affected_skill_or_requirement: string;
  evidence_summary: string;
  recommended_action: string;
  supporting_module: string;
  is_already_completed: boolean;
  review_status: string;
  reviewed_by_user_id: string | null;
  review_note: string | null;
  created_at: string | null;
}
