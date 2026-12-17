export interface CompanyItem {
  id: string;
  name: string;
  industry: string | null;
  website_url: string | null;
  careers_url: string | null;
  description: string | null;
  location: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  verification_status: string;
  is_active: boolean;
  verified_at: string | null;
  created_at: string | null;
  drives_count: number;
  contacts: Array<{
    id: string;
    name: string;
    designation: string | null;
    email: string | null;
    phone: string | null;
    is_primary: boolean;
  }>;
  recruiters: Array<{
    membership_id: string;
    user_id: string;
    full_name: string;
    email: string;
    role_in_company: string;
    is_active: boolean;
    can_manage_drives: boolean;
    can_shortlist: boolean;
    can_schedule_interviews: boolean;
    can_release_offers: boolean;
  }>;
}

export interface ManagedDriveItem {
  id: string;
  company_id: string | null;
  company_name: string;
  title: string;
  role_title: string;
  description: string | null;
  job_location: string | null;
  work_mode: string | null;
  employment_type: string | null;
  opportunity_type: string | null;
  eligible_batches: number[];
  eligible_branches: string[];
  required_skills: string[];
  compensation_range: string | null;
  openings_count: number | null;
  application_open_at: string | null;
  application_deadline: string | null;
  drive_schedule: string | null;
  drive_status: string;
  active_version: number;
  policy_allow_insufficient_data_apply: boolean;
  applications_count: number;
  stages: Array<{
    id: string;
    stage_order: number;
    stage_name: string;
    stage_type: string;
    description: string | null;
  }>;
  created_at: string | null;
  my_application?: {
    id: string;
    status: string;
    current_stage: string | null;
    applied_at: string | null;
    recruiter_feedback: string | null;
    rejection_reason: string | null;
  } | null;
  my_eligibility?: {
    effective_status: string;
    summary_explanation: string;
    failed_rules: Array<{ rule_code: string; criterion: string; explanation: string }>;
  } | null;
}

export interface StudentApplicationRecord {
  id: string;
  drive_id: string;
  drive_title: string;
  company_name: string;
  role_title: string;
  status: string;
  current_stage: string | null;
  applied_at: string | null;
  recruiter_feedback: string | null;
  rejection_reason: string | null;
  history: Array<{
    previous_status: string | null;
    new_status: string;
    reason: string | null;
    created_at: string | null;
  }>;
}

export interface DriveApplicantRecord {
  id: string;
  drive_id: string;
  student_id: string;
  student_name: string;
  student_email: string | null;
  department: string | null;
  graduation_year: number | null;
  cgpa: number | null;
  status: string;
  current_stage: string | null;
  eligibility_status: string;
  recruiter_feedback: string | null;
  rejection_reason: string | null;
  cover_note: string | null;
  applied_at: string | null;
  showcased_profiles: Array<{
    platform: string;
    url: string;
    verification_status: string;
    verification_score: number | null;
  }>;
  verified_skills: Array<{
    skill: string;
    proficiency: string;
    evidence_status: string;
  }>;
  recent_assessments: Array<{
    type: string;
    score: number | null;
    max_score: number | null;
    percentage: number | null;
  }>;
}

export interface InterviewScheduleItem {
  id: string;
  drive_id: string;
  company_name: string;
  role_title: string;
  application_id: string;
  student_id: string;
  student_name: string;
  round_name: string;
  interview_type: string;
  start_datetime: string | null;
  end_datetime: string | null;
  timezone_name: string;
  interviewer_name: string | null;
  interviewer_email: string | null;
  location_or_link: string | null;
  instructions: string | null;
  schedule_status: string;
  assessment_attempt_id: string | null;
}

export interface PlacementOfferItem {
  id: string;
  application_id: string;
  drive_id: string;
  student_id: string;
  student_name: string;
  company_name: string;
  role_title: string;
  compensation_details: string | null;
  offer_status: string;
  offer_date: string | null;
  expiration_date: string | null;
  decision_at: string | null;
  decision_note: string | null;
  supporting_document_url: string | null;
}

export interface PlacementNotificationItem {
  id: string;
  event_type: string;
  title: string;
  message: string;
  entity_type: string | null;
  entity_id: string | null;
  is_read: boolean;
  created_at: string | null;
  delivery_logs: Array<{
    channel: string;
    status: string;
    detail: string | null;
  }>;
}

export interface PlacementStatisticsData {
  drives_count: number;
  total_applications: number;
  shortlisted_count: number;
  scheduled_interviews_count: number;
  offers_released_count: number;
  offers_accepted_count: number;
  unique_placed_students: number;
  application_status_breakdown: Record<string, number>;
  offer_status_breakdown: Record<string, number>;
  recent_audit_logs: Array<{
    id: string;
    entity_type: string;
    entity_id: string;
    actor_role: string;
    action: string;
    details: Record<string, unknown> | null;
    created_at: string | null;
  }>;
}
