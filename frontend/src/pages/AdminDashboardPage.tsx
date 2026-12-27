import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Award,
  BarChart3,
  Bell,
  BookOpen,
  Briefcase,
  Calendar,
  Check,
  Database,
  FileBarChart2,
  FileText,
  FlaskConical,
  LayoutDashboard,
  RefreshCw,
  Save,
  Search,
  Settings,
  Shield,
  Sliders,
  Users,
  X,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import { CohortGapAnalyticsPanel } from '../components/CohortGapAnalyticsPanel';
import { CohortLearningAnalyticsPanel } from '../components/CohortLearningAnalyticsPanel';
import { EligibilityAdminPanel } from '../components/EligibilityAdminPanel';
import type { NavTab } from '../components/Layout';
import { GovernancePanel } from '../components/governance/GovernancePanel';
import { ReportsCredentialsPanel } from '../components/credentials/ReportsCredentialsPanel';
import { IndustryIntelligencePanel } from '../components/industry/IndustryIntelligencePanel';
import { PredictiveAnalyticsPanel } from '../components/analytics/PredictiveAnalyticsPanel';
import { PlacementDriveManagementAdminPanel } from '../components/PlacementDriveManagementAdminPanel';
import { QuestionBankPanel } from '../components/QuestionBankPanel';
import { PlatformBadge } from '../components/PlatformBadge';
import { ShowcaseBadge, StatusBadge } from '../components/StatusBadge';
import {
  TnpAnnouncementsTab,
  TnpCalendarTab,
  TnpMockDrivesTab,
  TnpReportsTab,
  TnpSettingsAndAuditTab,
} from '../components/tnp/TnpOperationsTabs';
import { TnpOutcomesTab, TnpOverviewTab } from '../components/tnp/TnpOverviewAndOutcomesTab';
import { TnpStudentDirectoryTab } from '../components/tnp/TnpStudentDirectoryTab';
import type { ConsolidatedReport, ThresholdConfig } from '../types/verification';

interface AdminRecord {
  profile_id: string;
  student_id: string;
  student_name: string;
  student_email: string;
  student_roll_no: string | null;
  department: string | null;
  platform: string;
  username: string | null;
  url: string;
  verification_status: string;
  verification_level: number;
  verification_score: number | null;
  evidence_coverage: number;
  ownership_status: string;
  rule_version: number;
  status_explanation: string | null;
  last_verified_at: string | null;
  is_synthetic_demo: boolean;
  showcase: {
    can_showcase: boolean;
    visibility_label: string;
    is_admin_override: boolean;
  };
}

interface ReviewItem {
  review_id: string;
  profile_id: string;
  student_id: string;
  student_name: string;
  student_email: string;
  platform: string;
  username: string | null;
  url: string;
  current_profile_status: string;
  current_score: number | null;
  evidence_coverage: number;
  ownership_status: string;
  review_type: string;
  review_status: string;
  student_notes: string | null;
  supporting_evidence_url: string | null;
  decision_reason: string | null;
  anomalies: Array<{ code: string; severity: string; description: string }>;
  created_at: string | null;
}

interface AuditLogItem {
  id: string;
  actor_user_id: string | null;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  previous_state: Record<string, unknown> | null;
  new_state: Record<string, unknown> | null;
  reason: string | null;
  created_at: string | null;
}

interface IntegrationItem {
  platform: string;
  display_name: string;
  adapter_name: string;
  supports_official_api: boolean;
  supports_ownership_challenge: boolean;
  last_api_status: string;
  last_error_message: string | null;
  failure_count: number;
  last_checked_at: string | null;
}

interface LiveServiceStatus {
  key: string;
  name: string;
  connected: boolean;
  mode: string;
  languages?: string[];
  detail: string;
  required_env: string[];
}

interface RuntimeLogEntry {
  timestamp: string;
  level: string;
  logger: string;
  message: string;
  request_id?: string;
  event?: string;
  method?: string;
  path?: string;
  status_code?: number;
  duration_ms?: number;
  user_id?: string;
  error_type?: string;
}

type AdminTab =
  | 'tnp-overview'
  | 'tnp-students'
  | 'tnp-outcomes'
  | 'tnp-mock-drives'
  | 'tnp-calendar'
  | 'tnp-announcements'
  | 'tnp-reports'
  | 'tnp-settings'
  | 'records'
  | 'reviews'
  | 'thresholds'
  | 'audit'
  | 'health'
  | 'cohort-gaps'
  | 'cohort-learning'
  | 'question-bank'
  | 'placement-eligibility'
  | 'drive-management'
  | 'tnp-predictive'
  | 'tnp-industry'
  | 'tnp-governance'
  | 'tnp-accreditation';

const SIDEBAR_TO_ADMIN_TAB: Partial<Record<NavTab, AdminTab>> = {
  'admin-dashboard': 'tnp-overview',
  'tnp-students': 'tnp-students',
  'tnp-drives': 'drive-management',
  'tnp-outcomes': 'tnp-outcomes',
  'tnp-mock-drives': 'tnp-mock-drives',
  'tnp-eligibility': 'placement-eligibility',
  'tnp-verifications': 'records',
  'tnp-assessments': 'question-bank',
  'tnp-gaps': 'cohort-gaps',
  'tnp-learning': 'cohort-learning',
  'tnp-calendar': 'tnp-calendar',
  'tnp-announcements': 'tnp-announcements',
  'tnp-reports': 'tnp-reports',
  'tnp-settings': 'tnp-settings',
  'tnp-predictive': 'tnp-predictive',
  'tnp-industry': 'tnp-industry',
  'tnp-governance': 'tnp-governance',
  'tnp-accreditation': 'tnp-accreditation',
};

export function AdminDashboardPage({ activeSection }: { activeSection?: NavTab }) {
  const [tab, setTab] = useState<AdminTab>(
    (activeSection && SIDEBAR_TO_ADMIN_TAB[activeSection]) || 'tnp-overview'
  );

  useEffect(() => {
    if (activeSection && SIDEBAR_TO_ADMIN_TAB[activeSection]) {
      setTab(SIDEBAR_TO_ADMIN_TAB[activeSection]!);
    }
  }, [activeSection]);
  const [records, setRecords] = useState<AdminRecord[]>([]);
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [thresholds, setThresholds] = useState<ThresholdConfig[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [integrations, setIntegrations] = useState<IntegrationItem[]>([]);
  const [liveServices, setLiveServices] = useState<LiveServiceStatus[]>([]);
  const [runtimeLogs, setRuntimeLogs] = useState<RuntimeLogEntry[]>([]);
  const [logLevelFilter, setLogLevelFilter] = useState<string>('ALL');
  const [logSearch, setLogSearch] = useState<string>('');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [platformFilter, setPlatformFilter] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Review modal state
  const [reviewTarget, setReviewTarget] = useState<AdminRecord | ReviewItem | null>(null);
  const [decision, setDecision] = useState<'APPROVED' | 'REJECTED' | 'NEEDS_MORE_EVIDENCE'>('APPROVED');
  const [newStatus, setNewStatus] = useState('VERIFIED');
  const [decisionReason, setDecisionReason] = useState('');
  const [verifyOwnership, setVerifyOwnership] = useState(true);
  const [overrideShowcase, setOverrideShowcase] = useState<boolean | null>(true);

  // Consolidated student modal
  const [studentReport, setStudentReport] = useState<ConsolidatedReport | null>(null);

  async function loadAll() {
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (statusFilter) qs.set('status', statusFilter);
      if (platformFilter) qs.set('platform', platformFilter);

      const [recRes, revRes, thrRes, logRes, intRes, liveRes, rtRes] = await Promise.all([
        apiRequest<{ records: AdminRecord[] }>(`/api/admin/verification/records?${qs.toString()}`),
        apiRequest<{ reviews: ReviewItem[] }>('/api/admin/verification/reviews'),
        apiRequest<{ thresholds: ThresholdConfig[] }>('/api/admin/verification/thresholds'),
        apiRequest<{ logs: AuditLogItem[] }>('/api/admin/verification/audit-logs'),
        apiRequest<{ integrations: IntegrationItem[] }>('/api/admin/verification/integrations'),
        apiRequest<{ services: LiveServiceStatus[] }>('/api/admin/verification/integrations/live-status'),
        apiRequest<{ logs: RuntimeLogEntry[] }>('/api/admin/verification/logs/runtime?limit=150'),
      ]);
      setRecords(recRes.records);
      setReviews(revRes.reviews);
      setThresholds(thrRes.thresholds);
      setAuditLogs(logRes.logs);
      setIntegrations(intRes.integrations);
      setLiveServices(liveRes.services || []);
      setRuntimeLogs(rtRes.logs || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load admin console.');
    }
  }

  useEffect(() => {
    loadAll();
  }, [statusFilter, platformFilter]);

  async function handleRecheck(profileId: string) {
    setNotice(null);
    try {
      await apiRequest(`/api/admin/verification/profiles/${profileId}/recheck`, { method: 'POST' });
      setNotice('Re-verification completed and logged.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Recheck failed.');
    }
  }

  async function handleSubmitReview(e: React.FormEvent) {
    e.preventDefault();
    if (!reviewTarget) return;
    setError(null);
    try {
      await apiRequest(`/api/admin/verification/profiles/${reviewTarget.profile_id}/review`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          new_status: newStatus,
          reason: decisionReason,
          override_showcase: overrideShowcase,
          verify_ownership: verifyOwnership,
        }),
      });
      setReviewTarget(null);
      setDecisionReason('');
      setNotice('Manual review decision recorded in audit logs and showcase permissions updated.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record review.');
    }
  }

  async function handleSaveThresholds() {
    setError(null);
    setNotice(null);
    try {
      await apiRequest('/api/admin/verification/thresholds', {
        method: 'PUT',
        body: JSON.stringify({
          thresholds: thresholds.map((t) => ({
            platform: t.platform,
            verified_min_score: Number(t.verified_min_score),
            partially_verified_min_score: Number(t.partially_verified_min_score),
            min_evidence_coverage: Number(t.min_evidence_coverage),
            require_ownership_for_verified: t.require_ownership_for_verified,
            allow_partial_showcase: t.allow_partial_showcase,
            weights: t.weights,
          })),
        }),
      });
      setNotice('Threshold & weight configuration saved (version incremented & showcase policies re-evaluated).');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save thresholds.');
    }
  }

  async function openConsolidatedReport(studentId: string) {
    try {
      const rep = await apiRequest<ConsolidatedReport>(`/api/admin/verification/students/${studentId}/report`);
      setStudentReport(rep);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load student report.');
    }
  }

  const pendingReviewsCount = reviews.filter((r) => r.review_status === 'PENDING').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            T&P Verification Administration
          </h1>
          <p className="text-sm text-slate-500">
            Review flagged profiles, configure scoring rules/thresholds, audit overrides, and monitor API health.
          </p>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {/* Sub-navigation tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { id: 'tnp-overview', label: 'T&P Overview', icon: <LayoutDashboard className="w-4 h-4" /> },
          { id: 'tnp-students', label: 'Students & Readiness', icon: <Users className="w-4 h-4" /> },
          { id: 'drive-management', label: 'Drive Management & Stats', icon: <BarChart3 className="w-4 h-4" /> },
          { id: 'tnp-outcomes', label: 'Placement Outcomes', icon: <Award className="w-4 h-4" /> },
          { id: 'tnp-mock-drives', label: 'Mock Drives', icon: <FlaskConical className="w-4 h-4" /> },
          { id: 'placement-eligibility', label: 'Placement Eligibility', icon: <Briefcase className="w-4 h-4" /> },
          { id: 'records', label: `Verification Records (${records.length})`, icon: <FileText className="w-4 h-4" /> },
          { id: 'reviews', label: `Review Queue (${pendingReviewsCount})`, icon: <AlertTriangle className="w-4 h-4" /> },
          { id: 'thresholds', label: 'Thresholds & Weights', icon: <Sliders className="w-4 h-4" /> },
          { id: 'audit', label: 'Verification Audit', icon: <Check className="w-4 h-4" /> },
          { id: 'health', label: 'API Health', icon: <Activity className="w-4 h-4" /> },
          { id: 'cohort-gaps', label: 'Cohort Gaps & Demand', icon: <BarChart3 className="w-4 h-4" /> },
          { id: 'cohort-learning', label: 'Cohort Learning', icon: <BookOpen className="w-4 h-4" /> },
          { id: 'question-bank', label: 'Question Bank & Assessments', icon: <Database className="w-4 h-4" /> },
          { id: 'tnp-calendar', label: 'Calendar', icon: <Calendar className="w-4 h-4" /> },
          { id: 'tnp-announcements', label: 'Announcements', icon: <Bell className="w-4 h-4" /> },
          { id: 'tnp-reports', label: 'Reports & Export', icon: <FileBarChart2 className="w-4 h-4" /> },
          { id: 'tnp-settings', label: 'T&P Settings & Audit', icon: <Settings className="w-4 h-4" /> },
          { id: 'tnp-predictive', label: 'Predictive Analytics', icon: <Activity className="w-4 h-4" /> },
          { id: 'tnp-industry', label: 'Industry Intelligence', icon: <Briefcase className="w-4 h-4" /> },
          { id: 'tnp-governance', label: 'Trust & Governance', icon: <Shield className="w-4 h-4" /> },
          { id: 'tnp-accreditation', label: 'Accreditation & Badges', icon: <Award className="w-4 h-4" /> },
        ].map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id as AdminTab)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
              tab === item.id
                ? 'bg-indigo-600 text-white'
                : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
            }`}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>}

      {/* Tab 1: Records */}
      {tab === 'records' && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap gap-3 items-center">
            <div className="flex-1 min-w-[200px] relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && loadAll()}
                placeholder="Search student name, email, handle..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <select
              value={platformFilter}
              onChange={(e) => setPlatformFilter(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">All Platforms</option>
              {['github', 'codeforces', 'leetcode', 'kaggle', 'codechef', 'hackerrank', 'linkedin', 'generic'].map((p) => (
                <option key={p} value={p}>{p.toUpperCase()}</option>
              ))}
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">All Statuses</option>
              {['VERIFIED', 'PARTIALLY_VERIFIED', 'NEEDS_REVIEW', 'INSUFFICIENT_EVIDENCE', 'UNSUPPORTED', 'UNVERIFIED', 'VERIFICATION_FAILED'].map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <button
              onClick={loadAll}
              className="px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold"
            >
              Filter
            </button>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="py-3 px-4">Student</th>
                  <th className="py-3 px-4">Platform</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Score / Cov</th>
                  <th className="py-3 px-4">Showcase</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {records.map((r) => (
                  <tr key={r.profile_id} className="hover:bg-slate-50/70">
                    <td className="py-3 px-4">
                      <p className="font-semibold text-slate-900">{r.student_name}</p>
                      <p className="text-xs text-slate-500">{r.student_email}</p>
                      <button
                        onClick={() => openConsolidatedReport(r.student_id)}
                        className="text-[11px] font-semibold text-indigo-600 hover:underline mt-0.5"
                      >
                        Consolidated Report
                      </button>
                    </td>
                    <td className="py-3 px-4">
                      <PlatformBadge platform={r.platform} />
                      <p className="text-xs font-mono text-slate-500 mt-0.5">{r.username || r.url}</p>
                    </td>
                    <td className="py-3 px-4">
                      <StatusBadge status={r.verification_status} />
                      <p className="text-[11px] text-slate-500 mt-1">Ownership: {r.ownership_status}</p>
                    </td>
                    <td className="py-3 px-4">
                      <p className="font-bold text-slate-900">
                        {r.verification_score !== null ? `${r.verification_score}/100` : 'N/A'}
                      </p>
                      <p className="text-xs text-slate-500">{r.evidence_coverage}% cov (v{r.rule_version})</p>
                    </td>
                    <td className="py-3 px-4">
                      <ShowcaseBadge canShowcase={r.showcase.can_showcase} label={r.showcase.visibility_label} />
                    </td>
                    <td className="py-3 px-4 text-right space-x-2">
                      <button
                        onClick={() => {
                          setReviewTarget(r);
                          setNewStatus(r.verification_status === 'NEEDS_REVIEW' ? 'VERIFIED' : r.verification_status);
                        }}
                        className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold"
                      >
                        Review / Override
                      </button>
                      <button
                        onClick={() => handleRecheck(r.profile_id)}
                        className="px-2.5 py-1 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 text-xs font-semibold"
                      >
                        Recheck
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 2: Reviews */}
      {tab === 'reviews' && (
        <div className="space-y-3">
          {reviews.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No verification reviews or appeals in queue.
            </div>
          ) : (
            reviews.map((rev) => (
              <div key={rev.review_id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-3">
                    <PlatformBadge platform={rev.platform} />
                    <div>
                      <p className="font-semibold text-slate-900 text-sm">
                        {rev.student_name} ({rev.username || rev.url})
                      </p>
                      <p className="text-xs text-slate-500">
                        {rev.review_type} • Current: {rev.current_profile_status} • Score: {rev.current_score ?? 'N/A'}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`text-xs font-semibold px-2.5 py-0.5 rounded-full ${
                        rev.review_status === 'PENDING'
                          ? 'bg-orange-100 text-orange-800'
                          : 'bg-slate-100 text-slate-700'
                      }`}
                    >
                      {rev.review_status}
                    </span>
                    {rev.review_status === 'PENDING' && (
                      <button
                        onClick={() => {
                          setReviewTarget(rev);
                          setNewStatus('VERIFIED');
                        }}
                        className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
                      >
                        Decide Review
                      </button>
                    )}
                  </div>
                </div>
                {rev.student_notes && (
                  <p className="text-xs text-slate-700 bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <strong>Notes:</strong> {rev.student_notes}
                  </p>
                )}
                {rev.anomalies.length > 0 && (
                  <div className="space-y-1">
                    {rev.anomalies.map((a, i) => (
                      <p key={i} className="text-xs text-orange-800 bg-orange-50 px-3 py-1.5 rounded-lg">
                        [{a.severity}] {a.code}: {a.description}
                      </p>
                    ))}
                  </div>
                )}
                {rev.decision_reason && (
                  <p className="text-xs text-emerald-800 bg-emerald-50 p-2.5 rounded-lg">
                    <strong>Admin Decision:</strong> {rev.decision_reason}
                  </p>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* Tab 3: Thresholds & Weights */}
      {tab === 'thresholds' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={handleSaveThresholds}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold shadow-xs"
            >
              <Save className="w-4 h-4" />
              Save All Thresholds & Re-Evaluate Showcase
            </button>
          </div>
          <div className="grid md:grid-cols-2 gap-4">
            {thresholds.map((t, idx) => (
              <div key={t.platform} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
                <div className="flex items-center justify-between">
                  <PlatformBadge platform={t.platform} />
                  <span className="text-xs font-mono text-slate-500">
                    Thresh v{t.version} • Rule v{t.rule_version}
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-3 text-xs">
                  <div>
                    <label className="block font-semibold text-slate-600 mb-1">Verified Min</label>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={t.verified_min_score}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setThresholds((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, verified_min_score: val } : x))
                        );
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-600 mb-1">Partial Min</label>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={t.partially_verified_min_score}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setThresholds((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, partially_verified_min_score: val } : x))
                        );
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-600 mb-1">Min Coverage %</label>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={t.min_evidence_coverage}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setThresholds((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, min_evidence_coverage: val } : x))
                        );
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300"
                    />
                  </div>
                </div>
                <div className="flex flex-wrap gap-4 text-xs">
                  <label className="inline-flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={t.require_ownership_for_verified}
                      onChange={(e) =>
                        setThresholds((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, require_ownership_for_verified: e.target.checked } : x
                          )
                        )
                      }
                    />
                    Require ownership for VERIFIED
                  </label>
                  <label className="inline-flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={t.allow_partial_showcase}
                      onChange={(e) =>
                        setThresholds((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, allow_partial_showcase: e.target.checked } : x
                          )
                        )
                      }
                    />
                    Allow labeled PARTIAL showcase
                  </label>
                </div>
                <div className="border-t border-slate-100 pt-3">
                  <p className="text-[11px] font-semibold uppercase text-slate-500 mb-2">Scoring Weights</p>
                  <div className="grid grid-cols-2 gap-2">
                    {Object.entries(t.weights || {}).map(([wKey, wVal]) => (
                      <div key={wKey} className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-slate-600 truncate capitalize">
                          {wKey.replaceAll('_', ' ')}
                        </span>
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={wVal}
                          onChange={(e) => {
                            const nextW = Number(e.target.value);
                            setThresholds((prev) =>
                              prev.map((x, i) =>
                                i === idx
                                  ? { ...x, weights: { ...x.weights, [wKey]: nextW } }
                                  : x
                              )
                            );
                          }}
                          className="w-16 px-2 py-1 rounded border border-slate-300 text-right"
                        />
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tab 4: Audit Logs */}
      {tab === 'audit' && (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                <th className="py-3 px-4">Timestamp</th>
                <th className="py-3 px-4">Actor Role</th>
                <th className="py-3 px-4">Action</th>
                <th className="py-3 px-4">Entity</th>
                <th className="py-3 px-4">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditLogs.map((l) => (
                <tr key={l.id}>
                  <td className="py-2.5 px-4 text-slate-500 whitespace-nowrap">
                    {l.created_at ? new Date(l.created_at).toLocaleString() : '-'}
                  </td>
                  <td className="py-2.5 px-4 font-semibold text-slate-700">{l.actor_role}</td>
                  <td className="py-2.5 px-4 font-mono text-indigo-700">{l.action}</td>
                  <td className="py-2.5 px-4 text-slate-600">
                    {l.entity_type} ({l.entity_id.slice(0, 12)})
                  </td>
                  <td className="py-2.5 px-4 text-slate-700">{l.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Tab 5: API Health & Live Integrations */}
      {tab === 'health' && (
        <div className="space-y-6">
          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">Live External Services & Real Runtime Integrations</h3>
            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {liveServices.map((svc) => (
                <div key={svc.key} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-xs font-bold text-slate-900">{svc.name}</p>
                    <span
                      className={`text-[10px] font-semibold px-2 py-0.5 rounded-full whitespace-nowrap ${
                        svc.connected
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-amber-50 text-amber-700'
                      }`}
                    >
                      {svc.mode}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-600 leading-relaxed">{svc.detail}</p>
                  {!svc.connected && svc.required_env.length > 0 && (
                    <p className="text-[10px] font-mono text-slate-500 bg-slate-50 px-2 py-1 rounded">
                      Env: {svc.required_env.join(', ')}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">Platform Verification Adapters</h3>
            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {integrations.map((integ) => (
                <div key={integ.platform} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-2">
                  <div className="flex items-center justify-between">
                    <PlatformBadge platform={integ.platform} />
                    <span
                      className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${
                        integ.last_api_status === 'HEALTHY'
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {integ.last_api_status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500">
                    Official API: {integ.supports_official_api ? 'Yes' : 'No (Authorized Evidence)'}
                  </p>
                  <p className="text-xs text-slate-500">Failures recorded: {integ.failure_count}</p>
                  {integ.last_error_message && (
                    <p className="text-[11px] text-rose-600 bg-rose-50 p-2 rounded-lg">
                      {integ.last_error_message}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Live System, Request &amp; Auth Logs</h3>
                <p className="text-[11px] text-slate-500">
                  Structured JSON logs with automatic secret redaction and X-Request-ID correlation (in-memory ring buffer).
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={logLevelFilter}
                  onChange={(e) => setLogLevelFilter(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white font-semibold"
                >
                  <option value="ALL">All Levels</option>
                  <option value="INFO">INFO</option>
                  <option value="WARNING">WARNING</option>
                  <option value="ERROR">ERROR</option>
                </select>
                <input
                  type="text"
                  value={logSearch}
                  onChange={(e) => setLogSearch(e.target.value)}
                  placeholder="Filter path, event, request_id..."
                  className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs w-52"
                />
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const q = new URLSearchParams({ limit: '150' });
                      if (logLevelFilter !== 'ALL') q.set('level', logLevelFilter);
                      if (logSearch.trim()) q.set('search', logSearch.trim());
                      const rt = await apiRequest<{ logs: RuntimeLogEntry[] }>(
                        `/api/admin/verification/logs/runtime?${q.toString()}`
                      );
                      setRuntimeLogs(rt.logs || []);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : 'Failed to refresh runtime logs.');
                    }
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Refresh
                </button>
              </div>
            </div>
            <div className="overflow-x-auto max-h-96 overflow-y-auto border border-slate-200 rounded-xl">
              <table className="w-full text-left text-[11px]">
                <thead className="bg-slate-50 text-slate-600 sticky top-0">
                  <tr>
                    <th className="px-3 py-2 font-semibold">Timestamp (UTC)</th>
                    <th className="px-3 py-2 font-semibold">Level</th>
                    <th className="px-3 py-2 font-semibold">Event / Logger</th>
                    <th className="px-3 py-2 font-semibold">Message</th>
                    <th className="px-3 py-2 font-semibold">Latency</th>
                    <th className="px-3 py-2 font-semibold">Request ID</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {runtimeLogs
                    .filter((l) => logLevelFilter === 'ALL' || l.level === logLevelFilter)
                    .filter((l) => {
                      const s = logSearch.trim().toLowerCase();
                      if (!s) return true;
                      return `${l.event || ''} ${l.message} ${l.path || ''} ${l.request_id || ''} ${l.logger}`
                        .toLowerCase()
                        .includes(s);
                    })
                    .map((entry, idx) => (
                      <tr key={`${entry.request_id || 'log'}-${idx}`} className="hover:bg-slate-50">
                        <td className="px-3 py-1.5 text-slate-500 whitespace-nowrap">
                          {entry.timestamp.replace('T', ' ').slice(0, 19)}
                        </td>
                        <td className="px-3 py-1.5">
                          <span
                            className={`px-1.5 py-0.5 rounded font-semibold ${
                              entry.level === 'ERROR'
                                ? 'bg-rose-100 text-rose-700'
                                : entry.level === 'WARNING'
                                ? 'bg-amber-100 text-amber-800'
                                : 'bg-emerald-50 text-emerald-700'
                            }`}
                          >
                            {entry.level}
                          </span>
                        </td>
                        <td className="px-3 py-1.5 text-indigo-700 whitespace-nowrap">
                          {entry.event || entry.logger}
                        </td>
                        <td className="px-3 py-1.5 text-slate-800">{entry.message}</td>
                        <td className="px-3 py-1.5 text-slate-500 whitespace-nowrap">
                          {entry.duration_ms !== undefined ? `${entry.duration_ms}ms` : '—'}
                        </td>
                        <td className="px-3 py-1.5 text-slate-400 whitespace-nowrap">
                          {entry.request_id ? entry.request_id.slice(0, 8) : '—'}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 6: Cohort Gaps & Industry Demand */}
      {tab === 'cohort-gaps' && <CohortGapAnalyticsPanel />}

      {/* Tab 7: Cohort Personalized Learning Progress */}
      {tab === 'cohort-learning' && <CohortLearningAnalyticsPanel />}

      {/* Tab 8: Question Bank & Cohort Assessments */}
      {tab === 'question-bank' && <QuestionBankPanel />}

      {/* Tab 9: Placement Eligibility Management */}
      {tab === 'placement-eligibility' && <EligibilityAdminPanel />}

      {/* Tab 10: Placement Drive Management & Stats */}
      {tab === 'drive-management' && <PlacementDriveManagementAdminPanel />}

      {/* Tab 11-18: T&P Administration Dashboard Views */}
      {tab === 'tnp-overview' && <TnpOverviewTab />}
      {tab === 'tnp-students' && <TnpStudentDirectoryTab />}
      {tab === 'tnp-outcomes' && <TnpOutcomesTab />}
      {tab === 'tnp-mock-drives' && <TnpMockDrivesTab />}
      {tab === 'tnp-calendar' && <TnpCalendarTab />}
      {tab === 'tnp-announcements' && <TnpAnnouncementsTab />}
      {tab === 'tnp-reports' && <TnpReportsTab />}
      {tab === 'tnp-settings' && <TnpSettingsAndAuditTab />}
      {tab === 'tnp-predictive' && <PredictiveAnalyticsPanel />}
      {tab === 'tnp-industry' && <IndustryIntelligencePanel />}
      {tab === 'tnp-governance' && <GovernancePanel />}
      {tab === 'tnp-accreditation' && <ReportsCredentialsPanel mode="admin" />}

      {/* Review Decision Modal */}
      {reviewTarget && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleSubmitReview}
            className="bg-white rounded-2xl max-w-lg w-full p-6 space-y-4 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900">Manual T&P Review Decision</h3>
              <button type="button" onClick={() => setReviewTarget(null)}>
                <X className="w-5 h-5 text-slate-400" />
              </button>
            </div>
            <p className="text-xs text-slate-600">
              Student: <strong>{reviewTarget.student_name}</strong> • Platform:{' '}
              <strong>{reviewTarget.platform.toUpperCase()}</strong>
            </p>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Decision</label>
                <select
                  value={decision}
                  onChange={(e) => setDecision(e.target.value as 'APPROVED' | 'REJECTED' | 'NEEDS_MORE_EVIDENCE')}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                >
                  <option value="APPROVED">APPROVED</option>
                  <option value="REJECTED">REJECTED</option>
                  <option value="NEEDS_MORE_EVIDENCE">NEEDS_MORE_EVIDENCE</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">New Profile Status</label>
                <select
                  value={newStatus}
                  onChange={(e) => setNewStatus(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                >
                  <option value="VERIFIED">VERIFIED</option>
                  <option value="PARTIALLY_VERIFIED">PARTIALLY_VERIFIED</option>
                  <option value="UNVERIFIED">UNVERIFIED</option>
                  <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
                  <option value="INSUFFICIENT_EVIDENCE">INSUFFICIENT_EVIDENCE</option>
                </select>
              </div>
            </div>
            <div className="flex flex-col gap-2 text-xs">
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={verifyOwnership}
                  onChange={(e) => setVerifyOwnership(e.target.checked)}
                />
                Confirm manual ownership verification
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={overrideShowcase === true}
                  onChange={(e) => setOverrideShowcase(e.target.checked)}
                />
                Allow Recruiter Showcase (Override)
              </label>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Audit Reason (Required)
              </label>
              <textarea
                required
                minLength={5}
                rows={3}
                value={decisionReason}
                onChange={(e) => setDecisionReason(e.target.value)}
                placeholder="Document justification for audit log..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReviewTarget(null)}
                className="px-4 py-2 text-xs font-semibold text-slate-600"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
              >
                Save Decision & Audit Log
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Consolidated Student Report Modal */}
      {studentReport && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 space-y-4 shadow-xl max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900">
                Consolidated Report: {studentReport.student.full_name}
              </h3>
              <button onClick={() => setStudentReport(null)}>
                <X className="w-5 h-5 text-slate-400" />
              </button>
            </div>
            <div className="grid grid-cols-3 gap-2 text-xs">
              <div className="p-2.5 bg-slate-50 rounded-xl">
                Submitted: <strong>{studentReport.summary.total_profiles_submitted}</strong>
              </div>
              <div className="p-2.5 bg-emerald-50 rounded-xl text-emerald-800">
                Verified: <strong>{studentReport.summary.verified_profiles}</strong>
              </div>
              <div className="p-2.5 bg-orange-50 rounded-xl text-orange-800">
                Review: <strong>{studentReport.summary.requiring_review}</strong>
              </div>
            </div>
            <div className="space-y-2">
              {studentReport.profiles.map((p) => (
                <div key={p.profile_id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between">
                  <div>
                    <PlatformBadge platform={p.platform} />
                    <p className="text-xs text-slate-500 mt-0.5">{p.url}</p>
                  </div>
                  <div className="text-right">
                    <StatusBadge status={p.status} />
                    <p className="text-xs font-bold mt-1">
                      {p.score !== null ? `${p.score}/100` : 'N/A'} ({p.evidence_coverage}% cov)
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
