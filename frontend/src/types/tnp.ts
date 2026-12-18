export interface TnpDashboardData {
  placement_overview: {
    total_students: number;
    completed_profiles: number;
    incomplete_profiles: number;
    verified_evidence_students: number;
    eligible_any_active_drive: number;
    pending_eligibility_reviews: number;
    applied_unique_students: number;
    shortlisted_unique_students: number;
    selected_unique_students: number;
    offers_released_unique_students: number;
    placed_accepted_unique_students: number;
  };
  recruitment_overview: {
    active_companies: number;
    total_companies: number;
    registered_recruiters: number;
    active_drives: number;
    upcoming_drives: number;
    completed_drives: number;
    open_applications: number;
    applications_awaiting_review: number;
    scheduled_interviews: number;
    pending_offers: number;
  };
  student_readiness_overview: {
    completeness_distribution: Record<string, number>;
    skill_verification_distribution: Record<string, number>;
    assessments_completed_count: number;
    students_with_completed_assessment: number;
    avg_coding_percentage: number | null;
    avg_interview_score_out_of_10: number | null;
    active_learning_paths: number;
    avg_learning_progress_pct: number | null;
  };
  pipeline_breakdown: Record<string, number>;
  upcoming_events: Array<{ type: string; title: string; timestamp: string }>;
  recent_activity: Array<{
    id: string;
    action: string;
    entity_type: string;
    entity_id: string;
    actor_role: string;
    reason: string | null;
    created_at: string | null;
  }>;
  metric_definitions: Record<string, string>;
}

export interface TnpOutcomesData {
  summary: {
    total_eligible_cohort_students: number;
    selected_unique_students: number;
    offers_released_total: number;
    offers_accepted_total: number;
    offers_rejected_total: number;
    offers_expired_total: number;
    officially_placed_unique_students: number;
    multiple_offer_students: number;
    placement_rate_pct: number | null;
  };
  salary_statistics: {
    sample_size: number;
    min_compensation: number | null;
    max_compensation: number | null;
    median_compensation: number | null;
    note: string;
  };
  company_wise_outcomes: Array<{
    company_name: string;
    offers_released: number;
    offers_accepted: number;
    offers_rejected: number;
    offers_expired: number;
  }>;
  branch_wise_outcomes: Array<{ branch: string; placed_students: number }>;
  batch_wise_outcomes: Array<{ batch: string; placed_students: number }>;
  mock_drives_excluded: boolean;
}

export interface TnpStudentRow {
  student_id: string;
  full_name: string;
  email: string;
  student_roll_no: string | null;
  department: string | null;
  graduation_year: number | null;
  cgpa: number | null;
  is_synthetic_demo: boolean;
  readiness: {
    profile_completeness_pct: number | null;
    verified_profiles_count: number;
    total_profiles_count: number;
    skills_identified_count: number;
    verified_or_supported_skills: number;
    assessments_completed: number;
    avg_assessment_pct: number | null;
    learning_progress_pct: number | null;
    eligible_drives_count: number;
  };
  applications_count: number;
  is_placed: boolean;
}

export interface TnpStudentDossier {
  basic: {
    student_id: string;
    full_name: string;
    email: string;
    student_roll_no: string | null;
    institution_name: string | null;
    department: string | null;
    graduation_year: number | null;
    completeness_percentage: number | null;
    target_roles: string[];
  };
  academics: {
    cgpa: number | null;
    cgpa_scale: number;
    degree: string | null;
    percentage: number | null;
    active_backlogs: number | null;
    historical_backlogs: number | null;
    academic_verified: boolean;
  } | null;
  skills: Array<{ skill: string; proficiency: string; evidence_status: string; evidence_count: number }>;
  projects: Array<{ id: string; title: string; category: string | null }>;
  external_profiles: Array<{ profile_id: string; platform: string; url: string; verification_status: string; verification_score: number | null }>;
  assessments: Array<{ id: string; type: string; status: string; score: number | null; max_score: number | null; percentage: number | null }>;
  learning_paths: Array<{ id: string; target_role: string; progress_pct: number; status: string }>;
  applications: Array<{ id: string; drive_id: string; company_name: string; role_title: string; status: string; current_stage: string | null }>;
  offers: Array<{ id: string; company_name: string; role_title: string; status: string; compensation: string | null }>;
  admin_remarks: Array<{ id: string; remark_type: string; visibility: string; content: string; status: string; created_at: string | null }>;
}

export interface MockDriveItem {
  id: string;
  title: string;
  target_role: string;
  company_simulation_label: string;
  required_skills: string[];
  include_aptitude: boolean;
  include_coding: boolean;
  include_interview: boolean;
  scheduled_at: string | null;
  status: string;
  is_mock: boolean;
  participants_count: number;
  completed_count: number;
}

export interface TnpCalendarEvent {
  id: string;
  event_type: string;
  title: string;
  start_datetime: string | null;
  end_datetime: string | null;
  timezone: string;
  company_name: string | null;
  drive_id: string | null;
  is_mock: boolean;
  conflict_warning: string | null;
}

export interface TnpAnnouncementItem {
  id: string;
  title: string;
  message: string;
  target_type: string;
  recipient_count: number;
  delivered_in_app_count: number;
  email_status_summary: string;
  created_at: string | null;
}

export interface TnpReportItem {
  id: string;
  report_type: string;
  title: string;
  filters_json: Record<string, unknown>;
  status: string;
  created_at: string | null;
}
