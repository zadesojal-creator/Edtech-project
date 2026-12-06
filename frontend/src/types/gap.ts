export interface JobRequiredSkillItem {
  id: string;
  skill_id: string;
  skill_name: string;
  original_term: string;
  requirement_type: 'MANDATORY' | 'PREFERRED' | string;
  minimum_proficiency_level: number;
  minimum_proficiency_label: string;
  extraction_rationale: string;
}

export interface JobDescriptionItem {
  id: string;
  title: string;
  company_name: string | null;
  job_role_id: string;
  role_category: string | null;
  esco_code: string | null;
  onet_soc_code: string | null;
  nsqf_level: string | null;
  source_type: string;
  source_url: string | null;
  source_reliability: string;
  experience_requirements: string | null;
  education_requirements: string | null;
  mandatory_weight: number;
  preferred_weight: number;
  confidence_factor_enabled: boolean;
  current_version: number;
  retrieved_at: string | null;
  updated_at: string | null;
  required_skills_count: number;
  required_skills: JobRequiredSkillItem[];
}

export interface OccupationalStandardItem {
  standard_id: string;
  title: string;
  role_category: string;
  esco_code: string;
  onet_soc_code: string;
  nsqf_level: string;
  source_url: string;
}

export interface SkillGapItem {
  gap_result_id: string;
  skill_id: string;
  skill_name: string;
  original_required_term: string;
  category: string | null;
  requirement_type: string;
  gap_category: 'MEETING_REQUIREMENT' | 'MISSING' | 'REQUIRES_IMPROVEMENT' | 'INSUFFICIENT_EVIDENCE';
  required_level: number;
  required_label: string;
  actual_level: number | null;
  actual_label: string;
  proficiency_gap: number | null;
  evidence_status: string;
  evidence_confidence: number;
  requirement_rationale: string;
  recommendation_trace: string;
  priority: string;
  taxonomy: {
    esco_uri: string | null;
    esco_label: string | null;
    onet_element_id: string | null;
    nsqf_reference: string | null;
    mapped: boolean;
  };
  supporting_evidence: Array<{
    source: string;
    reference: string | null;
    description: string;
    verification_status: string;
    reliability: string;
  }>;
}

export interface SkillGapAnalysisReport {
  analysis_id: string;
  student_id: string;
  job_description_id: string;
  target_role_title: string;
  company_name: string | null;
  role_category: string | null;
  source_type: string | null;
  source_url: string | null;
  source_reliability: string | null;
  requirement_version: number | null;
  retrieved_at: string | null;
  role_match_score: number;
  mandatory_coverage_pct: number;
  preferred_coverage_pct: number;
  evidence_coverage_pct: number;
  scoring_formula_version: string;
  scoring_breakdown: {
    formula: string;
    mandatory_weight: number;
    preferred_weight: number;
    confidence_factor_enabled: boolean;
    items: Array<{
      skill: string;
      requirement_type: string;
      weight_share: number;
      required_level: number;
      actual_level: number | null;
      actual_label: string;
      evidence_confidence: number;
      effective_credit: number;
      gap_category: string;
    }>;
  };
  summary_counts: {
    meeting_requirement: number;
    missing: number;
    requires_improvement: number;
    insufficient_evidence: number;
  };
  readiness_notes: string[];
  sections: {
    meeting_requirements: SkillGapItem[];
    missing_skills: SkillGapItem[];
    requires_improvement: SkillGapItem[];
    insufficient_evidence: SkillGapItem[];
  };
  analyzed_at: string | null;
}

export interface LearningPathPlanResponse {
  plan_id: string;
  gap_analysis_id: string;
  target_role: string;
  summary: {
    total_modules: number;
    high_priority_count: number;
    missing_skills_addressed: number;
    improvement_skills_addressed: number;
    evidence_gaps_addressed: number;
  };
  modules: Array<{
    order: number;
    skill_name: string;
    category: string | null;
    priority: string;
    requirement_type: string;
    action_type: string;
    current_proficiency: string;
    target_proficiency: string;
    learning_objective: string;
    activities: string[];
  }>;
  created_at: string | null;
}

export interface IndustryDemandAnalytics {
  snapshot_id: string;
  sample_size: number;
  cohort_size: number;
  sources_included: string[];
  collection_period: { start: string | null; end: string | null };
  caveat_notice: string;
  top_skills: Array<{
    skill_name: string;
    jd_count: number;
    demand_pct: number;
    mandatory_count: number;
  }>;
  cohort_vs_industry: Array<{
    skill_name: string;
    industry_demand_pct: number;
    cohort_declared_or_detected_pct: number;
    cohort_evidenced_pct: number;
    cohort_gap_pct: number;
    students_missing_count: number;
  }>;
  frequently_missing_in_cohort: Array<{
    skill_name: string;
    industry_demand_pct: number;
    cohort_evidenced_pct: number;
    cohort_gap_pct: number;
    students_missing_count: number;
  }>;
}
