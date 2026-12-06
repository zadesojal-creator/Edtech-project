export interface LearningPreference {
  weekly_study_hours: number | null;
  preferred_format: string | null;
  preferred_languages: string[];
  target_completion_date: string | null;
  academic_workload_level: string | null;
  learning_goals: string | null;
  status: 'CONFIGURED' | 'UNAVAILABLE';
  updated_at?: string | null;
}

export interface LearningResourceItem {
  id: string;
  title: string;
  url: string;
  provider: string;
  resource_type: string;
  cost_status: 'FREE' | 'PAID' | 'UNKNOWN' | string;
  difficulty: string;
  is_verified_accessible: boolean;
  availability_status: 'VERIFIED_ACCESSIBLE' | 'UNAVAILABLE';
  verification_note: string | null;
  last_checked_at: string | null;
}

export interface LearningObjectiveProgress {
  status: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED';
  started_at: string | null;
  completed_at: string | null;
  actual_study_hours: number | null;
  completed_exercises: string[];
  evidence_of_improvement: string | null;
  student_confirmed: boolean;
}

export interface LearningActivityItem {
  id: string;
  activity_type: string;
  title: string;
  description: string | null;
  evidence_url: string | null;
  hours_spent: number | null;
  created_at: string | null;
}

export interface LearningAssessmentItem {
  id: string;
  title: string;
  score: number | null;
  max_score: number;
  passed: boolean | null;
  status: string;
  feedback: string | null;
  assessed_at: string | null;
}

export interface LearningObjectiveItem {
  id: string;
  skill_id: string;
  skill_name: string;
  current_proficiency: string;
  target_proficiency: string;
  priority_score: number;
  priority_label: 'HIGH' | 'MEDIUM' | 'LOW';
  priority_rationale: string;
  why_skill_matters: string;
  prerequisite_skills: string[];
  learning_outcomes: string[];
  practical_exercises: string[];
  assessment_criteria: string[];
  completion_conditions: string[];
  estimated_hours: number;
  status: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED';
  order_index: number;
  resources: LearningResourceItem[];
  progress: LearningObjectiveProgress;
  activities: LearningActivityItem[];
  assessments: LearningAssessmentItem[];
}

export interface LearningStageItem {
  id: string;
  stage_name: string;
  stage_order: number;
  title: string;
  estimated_hours: number;
  status: string;
  objectives: LearningObjectiveItem[];
}

export interface LearningProjectRec {
  id: string;
  objective_id: string | null;
  title: string;
  problem_statement: string;
  required_skills: string[];
  expected_deliverables: string[];
  milestones: string[];
  evaluation_criteria: string[];
  difficulty: string;
  estimated_hours: number;
  submitted_repo_url: string | null;
  submitted_project_id: string | null;
  status: 'RECOMMENDED' | 'SUBMITTED' | string;
}

export interface WeeklyScheduleBlock {
  week: number;
  allocated_hours: number;
  capacity_hours: number;
  pace_source: string;
  deadline_warning: string | null;
  items: Array<{
    skill_name: string;
    stage_name: string;
    hours: number;
    priority_label: string;
  }>;
}

export interface LearningPathData {
  id: string;
  plan_id: string;
  gap_analysis_id: string | null;
  target_role: string;
  current_version: number;
  overall_progress_pct: number;
  total_estimated_hours: number;
  total_actual_hours: number;
  weekly_schedule: WeeklyScheduleBlock[];
  status: string;
  created_at: string | null;
  updated_at: string | null;
  preferences: LearningPreference;
  stages: LearningStageItem[];
  project_recommendations: LearningProjectRec[];
  summary: {
    total_modules: number;
    total_stages: number;
    total_objectives: number;
    completed_objectives: number;
    in_progress_objectives: number;
    high_priority_count: number;
    missing_skills_addressed: number;
    improvement_skills_addressed: number;
    evidence_gaps_addressed: number;
    verified_resource_count: number;
    unavailable_resource_count: number;
  };
}

export interface LearningPathHistoryResponse {
  learning_path_id: string;
  target_role: string;
  current_version: number;
  versions: Array<{
    id: string;
    version_number: number;
    gap_analysis_id: string | null;
    change_reason: string;
    roadmap_snapshot: Record<string, unknown>;
    created_at: string | null;
  }>;
  history: Array<{
    id: string;
    version_number: number;
    trigger_event: string;
    change_summary: string;
    previous_progress_pct: number;
    new_progress_pct: number;
    snapshot: Record<string, unknown>;
    recorded_at: string | null;
  }>;
}

export interface CohortLearningAnalytics {
  active_learners_count: number;
  avg_progress_pct: number;
  total_estimated_hours: number;
  total_actual_hours: number;
  submitted_projects_count: number;
  assessment_pass_rate_pct: number | null;
  top_bottleneck_skills: Array<{
    skill_name: string;
    pending_students: number;
    high_priority_count: number;
  }>;
  stage_distribution: Array<{
    stage: string;
    total: number;
    completed: number;
    in_progress: number;
  }>;
  student_paths: Array<{
    learning_path_id: string;
    student_id: string;
    student_name: string;
    department: string | null;
    target_role: string;
    current_version: number;
    overall_progress_pct: number;
    total_estimated_hours: number;
    total_actual_hours: number;
    updated_at: string | null;
  }>;
}
