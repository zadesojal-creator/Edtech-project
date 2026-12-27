export interface AssessmentCatalogItem {
  assessment_type: 'APTITUDE' | 'CODING' | 'TECHNICAL_INTERVIEW' | 'SKILL_SPECIFIC' | 'LEARNING_PROGRESS';
  title: string;
  description: string;
  default_time_limit_minutes: number;
  scoring_scale: string;
  recommended_difficulty: 'EASY' | 'MEDIUM' | 'HARD';
  difficulty_rationale: string;
}

export interface ExecutionCapability {
  operational: boolean;
  mode: string;
  languages?: string[];
  detail: string;
}

export interface McqOption {
  index: number;
  text: string;
}

export interface McqQuestionItem {
  question_id: string;
  order: number;
  section_name: string;
  topic: string;
  difficulty: string;
  question_text: string;
  options: McqOption[];
  selected_option_index: number | null;
  is_marked_for_review: boolean;
  correct_option_index?: number;
  is_correct?: boolean;
  explanation?: string;
}

export interface CodingCaseResult {
  id: string;
  is_sample: boolean;
  verdict: string;
  runtime_ms: number | null;
  actual_output_excerpt: string | null;
  error_excerpt: string | null;
}

export interface CodingSubmissionItem {
  id: string;
  attempt_id: string;
  problem_id: string;
  language: string;
  status: string;
  passed_count: number;
  total_count: number;
  score: number;
  max_score: number;
  compile_output: string | null;
  execution_environment: string;
  is_sample_run: boolean;
  submitted_at: string | null;
  case_results: CodingCaseResult[];
}

export interface CodingProblemItem {
  problem_id: string;
  title: string;
  difficulty: string;
  problem_statement: string;
  input_format: string;
  output_format: string;
  constraints: string;
  supported_languages: string[];
  starter_code: Record<string, string>;
  required_skills: string[];
  time_limit_ms: number;
  memory_limit_mb: number;
  sample_test_cases: Array<{
    id: string;
    order_index: number;
    input_data: string;
    expected_output: string;
  }>;
  hidden_test_cases_count: number;
  submissions: CodingSubmissionItem[];
}

export interface InterviewEvaluationItem {
  score_out_of_10: number;
  rubric_scores: Record<string, number>;
  explanation: string;
  improvement_suggestions: string[];
  evidence_quotes: string[];
  evaluation_confidence: number;
  evaluator_mode: string;
}

export interface InterviewQuestionItem {
  question_id: string;
  order: number;
  skill_name: string;
  difficulty: string;
  question_text: string;
  rationale: string;
  rubric_weights: Record<string, number>;
  student_response: string | null;
  evaluation: InterviewEvaluationItem | null;
}

export interface AssessmentAttemptDetail {
  id: string;
  assessment_type: string;
  title: string;
  target_role: string | null;
  difficulty_selected: string;
  difficulty_rationale: string;
  time_limit_minutes: number;
  seconds_remaining: number;
  status: string;
  started_at: string | null;
  expires_at: string | null;
  submitted_at: string | null;
  target_skills: string[];
  adaptive_context: Record<string, unknown>;
  total_score: number | null;
  max_score: number;
  percentage: number | null;
  scoring_formula: string;
  integrity_controls: Record<string, unknown>;
  questions?: McqQuestionItem[];
  coding_problems?: CodingProblemItem[];
  execution_capability?: ExecutionCapability;
  interview_session?: {
    session_id: string;
    target_role: string;
    status: string;
    overall_score_out_of_10: number | null;
    rubric_breakdown: Record<string, number>;
    strengths: string[];
    improvement_areas: string[];
    summary_feedback: string | null;
    evaluation_confidence: number | null;
    questions: InterviewQuestionItem[];
  };
}

export interface AssessmentResultsPayload {
  attempt: AssessmentAttemptDetail;
  result: {
    id: string;
    assessment_type: string;
    score: number;
    max_score: number;
    percentage: number;
    accuracy_pct: number | null;
    time_taken_seconds: number;
    weak_topics: string[];
    strengths: string[];
    feedback_summary: string;
    skill_breakdown: Record<string, Record<string, number>>;
    needs_reassessment: boolean;
    reassessment_requested: boolean;
    created_at: string | null;
  };
  sections: Array<{
    section_name: string;
    total_items: number;
    correct_count: number;
    incorrect_count: number;
    unanswered_count: number;
    score: number;
    max_score: number;
  }>;
}

export interface AssessmentHistoryItem {
  attempt_id: string;
  title: string;
  target_role: string | null;
  difficulty: string | null;
  assessment_type: string;
  score: number;
  max_score: number;
  percentage: number;
  accuracy_pct: number | null;
  time_taken_seconds: number;
  weak_topics: string[];
  strengths: string[];
  needs_reassessment: boolean;
  reassessment_requested: boolean;
  created_at: string | null;
}

export interface TrackSummary {
  attempts: number;
  latest_score: number;
  latest_max: number;
  latest_pct: number;
  average_pct: number;
}

export interface AssessmentAnalyticsData {
  total_completed: number;
  aptitude_summary: TrackSummary | null;
  coding_summary: TrackSummary | null;
  interview_summary: TrackSummary | null;
  skill_specific_summary: TrackSummary | null;
  learning_progress_summary: TrackSummary | null;
  combined_readiness_index: number | null;
  combined_formula_explanation: string;
  skill_progress: Array<{ skill: string; avg_pct: number; evaluations: number }>;
  areas_needing_reassessment: string[];
  trend: Array<{ date: string; type: string; percentage: number; score_label: string }>;
}
