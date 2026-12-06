export type ProficiencyLevel =
  | 'BEGINNER'
  | 'INTERMEDIATE'
  | 'ADVANCED'
  | 'EXPERT'
  | 'INSUFFICIENT_EVIDENCE';

export type SkillEvidenceStatus =
  | 'VERIFIED'
  | 'STUDENT_PROVIDED'
  | 'SYSTEM_DETECTED'
  | 'PARTIALLY_SUPPORTED'
  | 'NEEDS_REVIEW'
  | 'UNVERIFIED';

export interface SkillEvidenceItem {
  id: string;
  evidence_source: string;
  evidence_reference: string | null;
  evidence_description: string;
  source_reliability: string;
  extraction_confidence: number;
  verification_status: SkillEvidenceStatus | string;
  student_confirmation_status: string;
  is_system_original: boolean;
  collected_at: string | null;
}

export interface StudentSkillItem {
  id: string;
  skill_id: string;
  name: string;
  category: string;
  category_slug: string;
  proficiency_level: ProficiencyLevel;
  evidence_confidence: number;
  evidence_status: SkillEvidenceStatus | string;
  confirmation_status: string;
  evidence_count: number;
  sources: string[];
  proficiency_explanation: string | null;
  student_proficiency_override: string | null;
  is_active: boolean;
  last_extracted_at: string | null;
  evidence: SkillEvidenceItem[];
  proficiency_history?: Array<{
    previous_proficiency: string | null;
    new_proficiency: string;
    evidence_confidence: number;
    evidence_status: string;
    explanation: string;
    trigger: string;
    recorded_at: string | null;
  }>;
  confirmation_history?: Array<{
    action: string;
    student_note: string | null;
    created_at: string | null;
  }>;
}

export interface StudentProjectItem {
  id: string;
  title: string;
  description: string | null;
  repository_url: string | null;
  live_deployment_url: string | null;
  student_contribution: string | null;
  project_category: string | null;
  project_status: string;
  source: string;
  has_documentation: boolean;
  has_tests: boolean;
  has_live_deployment: boolean;
  technologies: Array<{
    name: string;
    category_slug: string;
    source: string;
    confidence: number;
  }>;
  created_at: string | null;
}

export interface GitHubRepoAnalysisItem {
  id: string;
  github_username: string;
  repo_name: string;
  repo_url: string;
  description: string | null;
  primary_language: string | null;
  languages_bytes: Record<string, number>;
  topics: string[];
  is_fork: boolean;
  has_readme: boolean;
  has_tests: boolean;
  project_category: string;
  classification_evidence: string[];
  detected_technologies: string[];
}

export interface ParsedResumeItem {
  id: string;
  original_filename: string;
  file_extension: string;
  file_size_bytes: number;
  parsing_status: string;
  parsed_payload: {
    education?: string[];
    skills?: Array<{ skill: string; category_slug: string; confidence: number; evidence_status: string }>;
    projects?: Array<{ title: string; description: string; technologies: string[] }>;
    experience?: string[];
    certifications?: string[];
    achievements?: string[];
    student_info?: { cgpa?: number | null; graduation_year?: number | null; links?: string[] };
  };
  confirmed_payload: Record<string, unknown> | null;
  uploaded_at: string | null;
}

export interface ProfileCompleteness {
  completeness_percentage: number;
  completed_sections: Array<{ key: string; label: string; weight: number }>;
  missing_sections: Array<{ key: string; label: string; weight: number }>;
  recommendations: string[];
  note: string;
}

export interface StudentSkillProfileData {
  student: {
    id: string;
    full_name: string;
    email: string;
    department: string | null;
    graduation_year: number | null;
    is_synthetic_demo: boolean;
  };
  profile: {
    id: string;
    professional_summary: string | null;
    target_roles: string[];
    areas_of_specialization: string[];
    manual_skills: {
      programming_languages: string[];
      frameworks: string[];
      databases: string[];
      development_tools: string[];
      core_cs_subjects: string[];
    };
    internships: Array<Record<string, unknown> | string>;
    certifications: Array<Record<string, unknown> | string>;
    achievements: string[];
    competitions: string[];
    portfolio_links: string[];
    consent_external_analysis: boolean;
  };
  academic_details: {
    college_name: string | null;
    department: string | null;
    current_academic_year: number | null;
    graduation_year: number | null;
    cgpa: number | null;
    cgpa_scale: number;
  };
  resumes: ParsedResumeItem[];
  projects: StudentProjectItem[];
  github_repositories: GitHubRepoAnalysisItem[];
  skills: StudentSkillItem[];
  categories: Array<{ slug: string; name: string; description: string | null }>;
  completeness: ProfileCompleteness;
}

export interface SkillReportData {
  report_type: 'STUDENT_SKILL_PROFILE';
  student: {
    id: string;
    full_name: string;
    email: string;
    department: string | null;
    college: string | null;
    graduation_year: number | null;
    cgpa: number | null;
    is_synthetic_demo: boolean;
  };
  summary: {
    total_skills: number;
    verified_evidence_skills: number;
    student_confirmed_skills: number;
    insufficient_evidence_skills: number;
    projects_analyzed: number;
    resumes_parsed: number;
    completeness_percentage: number;
  };
  target_roles: string[];
  skills_by_category: Record<
    string,
    Array<{
      student_skill_id: string;
      name: string;
      category: string;
      proficiency: ProficiencyLevel;
      evidence_confidence: number;
      evidence_status: string;
      confirmation_status: string;
      evidence_count: number;
      sources: string[];
      explanation: string | null;
      evidence: Array<{
        source: string;
        reference: string | null;
        description: string;
        reliability: string;
        verification_status: string;
      }>;
    }>
  >;
  projects: Array<{
    id: string;
    title: string;
    category: string | null;
    contribution: string | null;
    repository_url: string | null;
    live_deployment_url: string | null;
    technologies: string[];
  }>;
  github_repositories: Array<{
    repo_name: string;
    repo_url: string;
    category: string | null;
    technologies: string[];
    has_readme: boolean;
    has_tests: boolean;
  }>;
  completeness: ProfileCompleteness;
  generated_at: string;
}
