export interface RecruiterDashboardData {
  authorized_companies_count: number;
  metrics: {
    active_drives: number;
    total_applications: number;
    eligible_applicants: number;
    awaiting_review: number;
    shortlisted_candidates: number;
    interviews_scheduled: number;
    offers_released: number;
    offers_accepted: number;
    completed_drives: number;
  };
  stage_breakdown: Record<string, number>;
  recent_applications: Array<{
    application_id: string;
    student_id: string;
    student_name: string;
    drive_id: string;
    company_name: string;
    role_title: string;
    status: string;
    eligibility_status: string;
    applied_at: string | null;
  }>;
  upcoming_interviews: Array<{
    schedule_id: string;
    drive_id: string;
    company_name: string;
    role_title: string;
    student_id: string;
    student_name: string;
    round_name: string;
    interview_type: string;
    start_datetime: string | null;
    schedule_status: string;
  }>;
  drive_progress: Array<{
    drive_id: string;
    company_name: string;
    role_title: string;
    drive_status: string;
    applications_count: number;
    shortlisted_count: number;
    offers_released: number;
    offers_accepted: number;
  }>;
  recent_activity: Array<{
    id: string;
    action: string;
    entity_type: string;
    entity_id: string;
    actor_role: string;
    created_at: string | null;
  }>;
}

export interface RecruiterAnalyticsData {
  sample_size: {
    drives: number;
    applications: number;
    unique_applicants: number;
    completed_assessments: number;
  };
  small_dataset_notice: string | null;
  conversions: {
    shortlist_rate_pct: number | null;
    interview_rate_pct: number | null;
    offer_rate_pct: number | null;
    offer_acceptance_rate_pct: number | null;
  };
  applications_by_drive: RecruiterDashboardData['drive_progress'];
  eligibility_distribution: Record<string, number>;
  skill_coverage: Array<{
    skill: string;
    applicants_with_skill: number;
    applicants_missing_skill: number;
    coverage_pct: number | null;
  }>;
  assessment_distribution: Array<{ bucket: string; count: number }>;
  metric_definitions: Record<string, string>;
}

export interface DiscoveredCandidate {
  student_id: string;
  full_name: string;
  institution_name: string | null;
  department: string | null;
  graduation_year: number | null;
  cgpa: number | null;
  target_roles: string[];
  verified_platforms: string[];
  top_skills: Array<{ skill_id: string; skill: string; proficiency: string }>;
  projects_count: number;
  completed_assessments_count: number;
  drive_eligibility_status: string | null;
  drive_application_status: string | null;
  drive_application_id: string | null;
  is_synthetic_demo: boolean;
}

export interface RecruiterCandidateDetail {
  basic: {
    student_id: string;
    full_name: string;
    institution: string | null;
    department: string | null;
    graduation_year: number | null;
    authorized_email: string | null;
    professional_summary: string | null;
    target_roles: string[];
    certifications: Array<Record<string, unknown> | string>;
    internships: Array<Record<string, unknown> | string>;
    resume: { id: string; filename: string; uploaded_at: string | null } | null;
    application: { id: string; drive_id: string; status: string; current_stage: string | null } | null;
  };
  academics: {
    cgpa: number | null;
    cgpa_scale: number;
    degree: string | null;
    percentage: number | null;
    active_backlogs: number | null;
    academic_verified: boolean;
  } | null;
  skills: Array<{
    skill_id: string;
    skill_name: string;
    proficiency_level: string;
    evidence_status: string;
    confidence: number;
    evidence_count: number;
    sources: string[];
  }>;
  projects: Array<{
    id: string;
    title: string;
    description: string | null;
    repository_url: string | null;
    live_deployment_url: string | null;
    student_contribution: string | null;
    project_category: string | null;
    has_documentation: boolean;
    has_tests: boolean;
    technologies: string[];
  }>;
  external_profiles: Array<{
    profile_id: string;
    platform: string;
    username: string | null;
    url: string;
    verification_status: string;
    verification_score: number | null;
    evidence_coverage: number;
    ownership_verified: boolean;
    showcase_as_verified: boolean;
  }>;
  assessments: Array<{
    attempt_id: string;
    assessment_type: string;
    score: number | null;
    max_score: number | null;
    percentage: number | null;
    submitted_at: string | null;
  }>;
  eligibility: {
    effective_status: string;
    rule_set_version: number;
    summary_explanation: string;
    checklist: Array<{
      criterion: string;
      student_value: string;
      requirement: string;
      result: string;
      explanation: string;
    }>;
  } | null;
  learning_progress: {
    authorized_by_student: boolean;
    message?: string;
    paths?: Array<{ id: string; target_role: string; overall_progress_pct: number; status: string }>;
    completed_objectives?: Array<{ skill_name: string; target_proficiency: string }>;
  };
}

export interface CandidateComparisonResult {
  session_id: string;
  drive_id: string;
  company_name: string;
  role_title: string;
  formula: string;
  weights_used: Record<string, number>;
  candidates: Array<{
    student_id: string;
    full_name: string;
    department: string | null;
    graduation_year: number | null;
    cgpa: number | null;
    projects_count: number;
    experience_count: number;
    application_status: string;
    eligibility_status: string;
    dimensions: Record<
      string,
      { value: number | null; source: string; missing: boolean; explanation: string }
    >;
    evidence_coverage_pct: number;
    weighted_comparison_index: number | null;
  }>;
}

export interface RecruiterFeedbackRecord {
  id: string;
  application_id: string;
  drive_id: string;
  company_name: string;
  role_title: string;
  student_id: string;
  student_name: string;
  interview_stage: string;
  scores: Record<string, number>;
  overall_recommendation: string;
  strengths: string | null;
  improvement_areas: string | null;
  interview_notes: string | null;
  visible_to_student: boolean;
  version: number;
  updated_at: string | null;
}
