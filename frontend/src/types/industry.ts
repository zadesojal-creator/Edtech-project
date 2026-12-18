export interface IndustryDataSourceItem {
  id: string;
  name: string;
  adapter_type: string;
  endpoint_url: string | null;
  api_provider: string | null;
  credentials_env_prefix: string | null;
  terms_notes: string | null;
  rate_limit_rpm: number;
  source_reliability: string;
  is_enabled: boolean;
  health_status: string;
  last_error: string | null;
  last_collected_at: string | null;
  freshness: {
    last_collected_at: string | null;
    age_hours: number | null;
    is_stale: boolean;
  };
}

export interface IndustryCollectionJobItem {
  id: string;
  source_id: string | null;
  trigger_mode: string;
  status: string;
  fetched_count: number;
  new_postings_count: number;
  duplicate_skipped_count: number;
  error_count: number;
  source_progress: Record<string, Record<string, unknown>>;
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  logs: Array<{
    id: string;
    source_name: string;
    level: string;
    status: string;
    message: string;
    duration_ms: number | null;
    created_at: string | null;
  }>;
}

export interface IndustryJobPostingItem {
  id: string;
  title: string;
  company_id: string | null;
  company_name: string;
  role_name: string;
  industry: string | null;
  location: string | null;
  experience_level: string;
  experience_text: string | null;
  education_text: string | null;
  source_type: string;
  source_url: string | null;
  source_reliability: string;
  language: string;
  extraction_confidence: number;
  current_version: number;
  approval_status: string;
  posting_status: string;
  skills_count: number | null;
  posted_at: string | null;
  expires_at: string | null;
  collected_at: string | null;
}

export interface IndustryJobSkillItem {
  id: string;
  posting_id: string;
  skill_id: string | null;
  original_text: string;
  canonical_name: string;
  category_slug: string;
  is_soft_skill: boolean;
  requirement_type: string;
  explicit_proficiency: string | null;
  extraction_method: string;
  confidence: number;
  mapping_confidence: number;
  evidence_snippet: string;
  review_status: string;
}

export interface IndustryDemandResponse {
  data_layer: string;
  postings_analyzed: number;
  companies_represented: number;
  roles_represented: number;
  distinct_skills_count: number;
  source_composition: Record<string, number>;
  date_range: { start: string | null; end: string | null };
  last_updated_at: string | null;
  sample_status: string;
  disclosure_note: string;
  skills: Array<{
    skill_id: string | null;
    skill_name: string;
    category_slug: string;
    is_soft_skill: boolean;
    postings_count: number;
    demand_pct: number;
    companies_count: number;
    roles_count: number;
    mandatory_count: number;
    preferred_count: number;
    optional_count: number;
    inferred_count: number;
  }>;
  location_breakdown: Array<{ location: string; postings: number }>;
  experience_breakdown: Array<{ experience_level: string; postings: number }>;
  by_company: Record<string, Record<string, number>>;
  by_role: Record<string, Record<string, number>>;
  by_location: Record<string, Record<string, number>>;
}

export interface IndustryTrendsResponse {
  status: string;
  window_days: number;
  prior_postings_total: number;
  current_postings_total: number;
  message: string;
  trends: Array<{
    skill_id: string | null;
    skill_name: string;
    window_days: number;
    prior_skill_count: number;
    prior_postings_total: number;
    prior_demand_pct: number;
    current_skill_count: number;
    current_postings_total: number;
    current_demand_pct: number;
    pct_point_change: number;
    trend_status: string;
    rationale: string;
  }>;
}

export interface IndustryRoleProfileItem {
  id: string;
  job_role_id: string | null;
  synced_job_description_id: string | null;
  role_name: string;
  role_slug: string;
  description: string | null;
  sample_size: number;
  companies_count: number;
  current_version: number;
  is_approved_for_gap_agent: boolean;
  approved_at: string | null;
  limitations: string | null;
  updated_at: string | null;
  required_skills: Array<{
    skill_id: string;
    skill_name: string;
    postings_count: number;
    demand_pct: number;
    explicit_proficiency: string | null;
  }>;
  preferred_skills: Array<{
    skill_id: string;
    skill_name: string;
    postings_count: number;
    demand_pct: number;
    explicit_proficiency: string | null;
  }>;
}

export interface IndustryReviewItem {
  id: string;
  posting_id: string;
  posting_title: string;
  company_name: string;
  job_skill_id: string;
  reason: string;
  proposed_term: string;
  proposed_requirement_type: string;
  confidence: number;
  evidence_snippet: string;
  status: string;
  review_note: string | null;
}

export interface IndustryDataQuality {
  total_postings: number;
  active_valid_postings: number;
  expired_postings: number;
  duplicate_postings_prevented: number;
  low_confidence_postings: number;
  unmapped_skill_mentions: number;
  low_confidence_skill_extractions: number;
  pending_human_reviews: number;
  sources_count: number;
  degraded_or_blocked_sources: string[];
}

export interface IndustryLearningRecItem {
  id: string;
  role_name: string;
  skill_name: string;
  trend_status: string;
  affected_students_count: number;
  verified_resources: Array<{
    id: string;
    title: string;
    url: string;
    provider: string;
    cost_status: string;
    is_free: boolean;
  }>;
  rationale: string;
  status: string;
  review_note: string | null;
}

export interface IndustryDashboardResponse {
  overview: {
    total_postings: number;
    active_postings: number;
    companies_represented: number;
    roles_analyzed: number;
    distinct_normalized_skills: number;
    last_successful_collection: string | null;
    pending_reviews: number;
  };
  source_health: {
    total: number;
    healthy: number;
    blocked_or_degraded: number;
  };
  demand: IndustryDemandResponse;
  trends: IndustryTrendsResponse;
  data_quality: IndustryDataQuality;
}
