export interface EligibilityRuleItem {
  id?: string;
  rule_code?: string;
  group_key?: string | null;
  category?: string;
  criterion_label?: string;
  field_key: string;
  operator: string;
  target_value: unknown;
  is_mandatory: boolean;
  allow_conditional: boolean;
  requires_verified: boolean;
  conditional_note?: string | null;
}

export interface PlacementDriveItem {
  id: string;
  title: string;
  company_name: string;
  role_title: string;
  description: string | null;
  application_deadline: string | null;
  drive_status: string;
  active_version: number;
  created_by_role: string;
  active_rule_set: {
    id: string;
    version_number: number;
    status: string;
    approval_status: string;
    allow_conditional: boolean;
    group_logic: string;
    rules: EligibilityRuleItem[];
  } | null;
}

export interface EligibilityChecklistRow {
  rule_code: string;
  category: string;
  criterion: string;
  student_value: string;
  requirement: string;
  result: string;
  is_mandatory: boolean;
  explanation: string;
}

export interface EligibilityReport {
  evaluation_id: string;
  student_id: string;
  student_name: string | null;
  department: string | null;
  graduation_year: number | null;
  drive_id: string;
  drive_title: string | null;
  company_name: string | null;
  role_title: string | null;
  application_deadline: string | null;
  drive_status: string | null;
  rule_set_version: number;
  evaluated_at: string | null;
  original_status: string;
  effective_status: string;
  has_admin_override: boolean;
  override: {
    id: string;
    previous_status: string;
    new_status: string;
    reason: string;
    evidence_reference: string | null;
    rule_set_version: number;
    created_at: string | null;
  } | null;
  summary_explanation: string;
  counts: {
    passed: number;
    failed: number;
    missing: number;
    unverified: number;
    conditional: number;
  };
  checklist: EligibilityChecklistRow[];
  passed_rules: EligibilityChecklistRow[];
  failed_rules: EligibilityChecklistRow[];
  missing_information: EligibilityChecklistRow[];
  unverified_requirements: EligibilityChecklistRow[];
  pending_review_items: EligibilityChecklistRow[];
  supporting_evidence: Array<{
    source_module: string;
    summary: string;
    verification_status: string;
  }>;
  cgpa?: number | null;
  active_backlogs?: number | null;
}

export interface StudentDriveEntry {
  drive: PlacementDriveItem;
  evaluation: EligibilityReport | null;
  appeal: {
    id: string;
    status: string;
    reason: string;
    decision_reason: string | null;
    created_at: string | null;
  } | null;
  review_requests: Array<{
    id: string;
    request_type: string;
    requested_items: string[];
    notes: string;
    status: string;
    student_response_note: string | null;
    submitted_document_url: string | null;
  }>;
}
