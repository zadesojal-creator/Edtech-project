import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  FileSearch,
  Lock,
  MessageSquare,
  RefreshCw,
  Scale,
  Shield,
  Sliders,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest } from '../../api/client';
import type {
  GovernanceAuditEventItem,
  GovernanceDecisionItem,
  GovernanceFairnessAlertItem,
  GovernanceFairnessRunItem,
  GovernanceIntegrityCheck,
  GovernanceModelMonitoringResponse,
  GovernanceOverviewResponse,
  GovernancePolicyItem,
  GovernanceReviewCaseItem,
} from '../../types/governance';

type GovTab =
  | 'overview'
  | 'explainability'
  | 'fairness'
  | 'audit'
  | 'integrity'
  | 'reviews'
  | 'monitoring'
  | 'policies';

export const GovernancePanel: React.FC = () => {
  const [subTab, setSubTab] = useState<GovTab>('overview');
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [overview, setOverview] = useState<GovernanceOverviewResponse | null>(null);
  const [decisions, setDecisions] = useState<GovernanceDecisionItem[]>([]);
  const [selectedDecision, setSelectedDecision] = useState<GovernanceDecisionItem | null>(null);
  const [filterType, setFilterType] = useState('');
  const [filterSearch, setFilterSearch] = useState('');

  const [fairnessRuns, setFairnessRuns] = useState<GovernanceFairnessRunItem[]>([]);
  const [fairnessAlerts, setFairnessAlerts] = useState<GovernanceFairnessAlertItem[]>([]);
  const [metricChoice, setMetricChoice] = useState('PLACEMENT_ELIGIBILITY');
  const [groupChoice, setGroupChoice] = useState('department');
  const [includeDemoFairness, setIncludeDemoFairness] = useState(false);

  const [auditEvents, setAuditEvents] = useState<GovernanceAuditEventItem[]>([]);
  const [auditSearch, setAuditSearch] = useState('');
  const [integrityHistory, setIntegrityHistory] = useState<GovernanceIntegrityCheck[]>([]);

  const [reviews, setReviews] = useState<GovernanceReviewCaseItem[]>([]);
  const [newCaseTitle, setNewCaseTitle] = useState('');
  const [newCaseDesc, setNewCaseDesc] = useState('');
  const [commentText, setCommentText] = useState<Record<string, string>>({});

  const [modelMon, setModelMon] = useState<GovernanceModelMonitoringResponse | null>(null);
  const [activePolicy, setActivePolicy] = useState<GovernancePolicyItem | null>(null);
  const [policyHistory, setPolicyHistory] = useState<GovernancePolicyItem[]>([]);
  const [polMinSample, setPolMinSample] = useState(5);
  const [polThreshold, setPolThreshold] = useState(0.8);
  const [polRetention, setPolRetention] = useState(1825);
  const [polNotes, setPolNotes] = useState('');

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const decQ = new URLSearchParams();
      if (filterType) decQ.set('decision_type', filterType);
      if (filterSearch.trim()) decQ.set('search', filterSearch.trim());
      const audQ = auditSearch.trim() ? `?search=${encodeURIComponent(auditSearch.trim())}` : '';

      const [ov, decRes, fairRes, audRes, intRes, revRes, monRes, polRes] = await Promise.all([
        apiRequest<GovernanceOverviewResponse>('/api/governance/overview'),
        apiRequest<{ items: GovernanceDecisionItem[] }>(
          `/api/governance/decisions${decQ.toString() ? `?${decQ.toString()}` : ''}`
        ),
        apiRequest<{
          runs: GovernanceFairnessRunItem[];
          alerts: GovernanceFairnessAlertItem[];
        }>('/api/governance/fairness/dashboard'),
        apiRequest<{ items: GovernanceAuditEventItem[] }>(`/api/governance/audit/events${audQ}`),
        apiRequest<GovernanceIntegrityCheck[]>('/api/governance/audit/integrity-reports'),
        apiRequest<GovernanceReviewCaseItem[]>('/api/governance/reviews'),
        apiRequest<GovernanceModelMonitoringResponse>('/api/governance/model-monitoring'),
        apiRequest<{ active_policy: GovernancePolicyItem; history: GovernancePolicyItem[] }>(
          '/api/governance/policies'
        ),
      ]);
      setOverview(ov);
      setDecisions(decRes.items);
      setFairnessRuns(fairRes.runs);
      setFairnessAlerts(fairRes.alerts);
      setAuditEvents(audRes.items);
      setIntegrityHistory(intRes);
      setReviews(revRes);
      setModelMon(monRes);
      setActivePolicy(polRes.active_policy);
      setPolicyHistory(polRes.history);
      setPolMinSample(polRes.active_policy.fairness_min_sample_size);
      setPolThreshold(polRes.active_policy.four_fifths_threshold);
      setPolRetention(polRes.active_policy.audit_retention_days);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load governance data.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await fn();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed: ${key}`);
    } finally {
      setBusy(null);
    }
  };

  const handleRunFairness = () =>
    runAction('fairness', async () => {
      const res = await apiRequest<GovernanceFairnessRunItem>('/api/governance/fairness/analyze', {
        method: 'POST',
        body: JSON.stringify({
          outcome_metric: metricChoice,
          grouping_attribute: groupChoice,
          include_synthetic_demo: includeDemoFairness,
        }),
      });
      setNotice(`Fairness analysis completed with status: ${res.status} (N=${res.overall_sample_size}).`);
    });

  const handleVerifyChain = () =>
    runAction('verify-chain', async () => {
      const res = await apiRequest<GovernanceIntegrityCheck>('/api/governance/audit/verify-chain', {
        method: 'POST',
      });
      setNotice(`Integrity check finished (${res.status}): ${res.summary}`);
    });

  const handleAlertReview = (alertId: string, status: 'RESOLVED' | 'DISMISSED') =>
    runAction(`alert-${alertId}`, async () => {
      await apiRequest(`/api/governance/fairness/alerts/${alertId}/review`, {
        method: 'POST',
        body: JSON.stringify({ status, review_note: `Marked ${status} by T&P Admin` }),
      });
      setNotice(`Fairness alert marked ${status}.`);
    });

  const handleCreateReview = (e: React.FormEvent) => {
    e.preventDefault();
    void runAction('create-review', async () => {
      await apiRequest('/api/governance/reviews', {
        method: 'POST',
        body: JSON.stringify({
          trigger_type: 'UNEXPLAINED_RESULT',
          priority: 'MEDIUM',
          entity_type: 'institutional_review',
          entity_id: `rev-${Date.now()}`,
          title: newCaseTitle,
          description: newCaseDesc,
        }),
      });
      setNewCaseTitle('');
      setNewCaseDesc('');
      setNotice('Governance review case opened and recorded in audit chain.');
    });
  };

  const handleAddComment = (caseId: string) =>
    runAction(`comment-${caseId}`, async () => {
      const txt = (commentText[caseId] || '').trim();
      if (!txt) return;
      await apiRequest(`/api/governance/reviews/${caseId}/comments`, {
        method: 'POST',
        body: JSON.stringify({ comment: txt }),
      });
      setCommentText((prev) => ({ ...prev, [caseId]: '' }));
      setNotice('Reviewer comment added.');
    });

  const handleResolveCase = (caseId: string, status: 'RESOLVED' | 'REJECTED') =>
    runAction(`resolve-${caseId}`, async () => {
      await apiRequest(`/api/governance/reviews/${caseId}/resolve`, {
        method: 'POST',
        body: JSON.stringify({
          status,
          resolution: status,
          resolution_reason: `Completed human review via T&P Governance Workspace (${status}).`,
        }),
      });
      setNotice(`Review case marked ${status} cleanly.`);
    });

  const handleUpdatePolicy = (e: React.FormEvent) => {
    e.preventDefault();
    void runAction('policy', async () => {
      const pol = await apiRequest<GovernancePolicyItem>('/api/governance/policies', {
        method: 'PUT',
        body: JSON.stringify({
          fairness_min_sample_size: polMinSample,
          four_fifths_threshold: polThreshold,
          audit_retention_days: polRetention,
          recruiter_explanation_redaction: true,
          notes: polNotes || 'Updated via Governance Policy tab',
        }),
      });
      setPolNotes('');
      setNotice(`Activated Governance Policy v${pol.version_number}.`);
    });
  };

  const tabs: Array<{ id: GovTab; label: string; icon: React.ReactNode }> = [
    { id: 'overview', label: 'Governance Overview', icon: <Shield className="w-4 h-4" /> },
    { id: 'explainability', label: 'Decision Explainability', icon: <FileSearch className="w-4 h-4" /> },
    { id: 'fairness', label: 'Fairness Monitoring', icon: <Scale className="w-4 h-4" /> },
    { id: 'audit', label: 'Audit Trail', icon: <Lock className="w-4 h-4" /> },
    { id: 'integrity', label: 'Integrity Verification', icon: <CheckCircle2 className="w-4 h-4" /> },
    { id: 'reviews', label: 'Review & Appeals', icon: <MessageSquare className="w-4 h-4" /> },
    { id: 'monitoring', label: 'Model Monitoring', icon: <Activity className="w-4 h-4" /> },
    { id: 'policies', label: 'Governance Policies', icon: <Sliders className="w-4 h-4" /> },
  ];

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 text-slate-100">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-teal-300">
              <Shield className="w-4 h-4" />
              Fairness, Explainability & Audit Governance Agent
            </div>
            <h2 className="mt-1 text-xl font-bold text-white">
              Transparent Decision Lineage, Tamper-Evident Audit Chain & Four-Fifths Screening
            </h2>
            <p className="mt-1 text-xs text-slate-300">
              Observes and explains decisions without silently altering module outcomes. Never infers protected
              demographics and verifies SHA-256 hash-chain continuity across institutional events.
            </p>
          </div>
          <button
            onClick={() => void loadAll()}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setSubTab(t.id)}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                subTab === t.id
                  ? 'bg-teal-600/20 text-teal-200 border-teal-500/50'
                  : 'bg-slate-950/60 text-slate-300 border-slate-800 hover:text-white'
              }`}
            >
              {t.icon}
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500 bg-rose-950/90 p-3 text-xs font-medium text-rose-100">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500 bg-emerald-950/90 p-3 text-xs font-medium text-emerald-100">
          {notice}
        </div>
      )}

      {overview && subTab === 'overview' && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <GovStat label="Audited Events (Hash-Chained)" value={overview.total_audited_events} />
            <GovStat label="Decision Explanations" value={overview.decision_explanations_count} />
            <GovStat label="Open Review Cases" value={overview.open_review_cases} />
            <GovStat label="Audit Integrity Status" value={overview.audit_integrity_status} />
            <GovStat label="Fairness Analyses Run" value={overview.fairness_analyses_completed} />
            <GovStat label="Open Fairness Alerts" value={overview.open_fairness_alerts} />
            <GovStat label="Model Drift Alerts" value={overview.model_monitoring_alerts} />
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-2">
            <h3 className="font-semibold text-white text-sm">Recent Tamper-Evident Audit Activity</h3>
            {overview.recent_events.length === 0 ? (
              <p className="text-slate-400">No audit events recorded yet.</p>
            ) : (
              overview.recent_events.slice(0, 8).map((ev) => (
                <div key={ev.id} className="rounded border border-slate-800 bg-slate-950/60 p-2.5 flex flex-wrap justify-between gap-2">
                  <div>
                    <span className="font-semibold text-teal-300">#{ev.sequence_num}</span>{' '}
                    <strong className="text-white">{ev.action}</strong> ({ev.source_module})
                    <div className="text-slate-400">
                      Actor: {ev.actor_role} | Entity: {ev.entity_type}:{ev.entity_id}
                    </div>
                  </div>
                  <div className="font-mono text-[11px] text-slate-400">
                    sha256:{ev.integrity_hash.slice(0, 14)}...
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {subTab === 'explainability' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={filterType}
                onChange={(e) => setFilterType(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-white"
              >
                <option value="">All 11 Decision Types</option>
                <option value="SKILL_PROFICIENCY">Skill Proficiency</option>
                <option value="PROFILE_VERIFICATION">Profile Verification</option>
                <option value="SKILL_GAP_ANALYSIS">Skill Gap Analysis</option>
                <option value="LEARNING_PATH_PRIORITIZATION">Learning Path</option>
                <option value="APTITUDE_ASSESSMENT">Aptitude Assessment</option>
                <option value="CODING_ASSESSMENT">Coding Assessment</option>
                <option value="TECHNICAL_INTERVIEW">Technical Interview</option>
                <option value="PLACEMENT_ELIGIBILITY">Placement Eligibility</option>
                <option value="PREDICTIVE_PLACEMENT">Predictive Analytics</option>
                <option value="CANDIDATE_SHORTLISTING">Candidate Shortlisting</option>
                <option value="INDUSTRY_SKILL_DEMAND">Industry Skill Demand</option>
              </select>
              <input
                placeholder="Search entity ID, student ID, status..."
                value={filterSearch}
                onChange={(e) => setFilterSearch(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <button
                onClick={() => void loadAll()}
                className="rounded bg-teal-600 hover:bg-teal-500 px-3 py-1.5 font-semibold text-white"
              >
                Filter Decisions
              </button>
            </div>

            {decisions.length === 0 ? (
              <p className="text-slate-400">No decisions matched the current filter.</p>
            ) : (
              <div className="space-y-2">
                {decisions.slice(0, 30).map((d) => (
                  <div
                    key={d.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div>
                      <div className="font-semibold text-white">
                        {d.decision_type} — <span className="text-teal-300">{d.decision_status}</span>
                      </div>
                      <div className="text-slate-400">
                        Module: {d.source_module} | Version: {d.applied_version} | Entity: {d.entity_id}
                      </div>
                    </div>
                    <button
                      onClick={() => setSelectedDecision(d)}
                      className="rounded border border-teal-500/40 bg-teal-600/20 px-3 py-1 text-teal-200 hover:bg-teal-600/30"
                    >
                      Inspect Lineage
                    </button>
                  </div>
                ))}
              </div>
            )}

            {selectedDecision && (
              <div className="mt-4 rounded-xl border border-teal-500/50 bg-slate-950 p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="font-semibold text-white text-sm">
                    Decision Lineage: {selectedDecision.decision_type} ({selectedDecision.decision_status})
                  </div>
                  <button onClick={() => setSelectedDecision(null)} className="text-slate-400 hover:text-white">
                    Close
                  </button>
                </div>
                <div>Rule/Model Version: <strong>{selectedDecision.applied_version}</strong> | Confidence: {selectedDecision.confidence_or_uncertainty}</div>
                <div className="text-emerald-300">
                  <strong>Positive Factors:</strong> {JSON.stringify(selectedDecision.positive_factors)}
                </div>
                <div className="text-rose-300">
                  <strong>Negative Factors:</strong> {JSON.stringify(selectedDecision.negative_factors)}
                </div>
                <div className="text-amber-300">
                  <strong>Missing Info:</strong> {selectedDecision.missing_information.join('; ') || 'None'}
                </div>
                <div className="text-slate-400">
                  <strong>Limitations:</strong> {selectedDecision.limitations}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {subTab === 'fairness' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-3 text-xs text-slate-200">
            <h3 className="font-semibold text-white text-sm">Run Four-Fifths (80%) Cohort Fairness Screening</h3>
            <div className="flex flex-wrap items-center gap-3">
              <select
                value={metricChoice}
                onChange={(e) => setMetricChoice(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              >
                <option value="PLACEMENT_ELIGIBILITY">Placement Eligibility</option>
                <option value="ASSESSMENT_PASS">Assessment Pass (&gt;=50%)</option>
                <option value="CANDIDATE_SHORTLISTING">Candidate Shortlisting</option>
                <option value="OFFER_RATE">Offer Rate</option>
                <option value="PREDICTIVE_READINESS">Predictive Readiness Tier</option>
              </select>
              <select
                value={groupChoice}
                onChange={(e) => setGroupChoice(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              >
                <option value="department">Branch / Department (Authorized)</option>
                <option value="graduation_year">Graduation Batch (Authorized)</option>
                <option value="gender">Gender (Restricted / Uncollected Check)</option>
              </select>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={includeDemoFairness}
                  onChange={(e) => setIncludeDemoFairness(e.target.checked)}
                />
                Include Synthetic Demo
              </label>
              <button
                onClick={handleRunFairness}
                disabled={busy !== null}
                className="rounded bg-teal-600 hover:bg-teal-500 px-4 py-1.5 font-semibold text-white"
              >
                {busy === 'fairness' ? 'Analyzing...' : 'Run Fairness Screening'}
              </button>
            </div>
          </div>

          {fairnessRuns.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-3">
              <div className="flex items-center justify-between">
                <div className="font-semibold text-white text-sm">
                  Latest Screening: {fairnessRuns[0].outcome_metric} by {fairnessRuns[0].grouping_attribute}
                </div>
                <span className="px-2 py-0.5 rounded bg-slate-800 font-semibold text-amber-300">
                  {fairnessRuns[0].status}
                </span>
              </div>
              <p className="text-slate-300">{fairnessRuns[0].limitations}</p>
              {fairnessRuns[0].group_metrics.length > 0 && (
                <div className="h-52">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={fairnessRuns[0].group_metrics}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="group" stroke="#94a3b8" fontSize={11} />
                      <YAxis stroke="#94a3b8" fontSize={11} />
                      <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }} />
                      <Bar dataKey="selection_rate_pct" name="Selection Rate (%)" fill="#14b8a6" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          )}

          {fairnessAlerts.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-2">
              <h4 className="font-semibold text-white text-sm">Fairness Disparity Alerts ({fairnessAlerts.length})</h4>
              {fairnessAlerts.map((al) => (
                <div key={al.id} className="rounded border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap justify-between items-center gap-2">
                  <div>
                    <strong className="text-amber-300">{al.outcome_metric}</strong>: '{al.flagged_group}' vs '{al.reference_group}' (ratio={al.selection_rate_ratio}) — Status: {al.status}
                  </div>
                  {al.status === 'OPEN' && (
                    <div className="flex gap-2">
                      <button
                        onClick={() => handleAlertReview(al.id, 'RESOLVED')}
                        className="rounded bg-emerald-700 px-2.5 py-1 text-white"
                      >
                        Resolve
                      </button>
                      <button
                        onClick={() => handleAlertReview(al.id, 'DISMISSED')}
                        className="rounded bg-slate-800 px-2.5 py-1 text-slate-200"
                      >
                        Dismiss
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === 'audit' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-3">
          <div className="flex items-center gap-2">
            <input
              placeholder="Search action, entity, hash, reason..."
              value={auditSearch}
              onChange={(e) => setAuditSearch(e.target.value)}
              className="rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white flex-1"
            />
            <button onClick={() => void loadAll()} className="rounded bg-slate-800 px-3 py-1.5 text-white">
              Search Chain
            </button>
          </div>
          {auditEvents.map((ev) => (
            <div key={ev.id} className="rounded border border-slate-800 bg-slate-950/70 p-3 space-y-1">
              <div className="flex justify-between">
                <span className="font-semibold text-white">
                  #{ev.sequence_num} {ev.action} [{ev.source_module}]
                </span>
                <span className="text-slate-400">{ev.created_at?.slice(0, 19)}</span>
              </div>
              <div className="text-slate-400">
                Actor: {ev.actor_role} ({ev.actor_user_id || 'system'}) | Entity: {ev.entity_type}:{ev.entity_id}
              </div>
              <div className="font-mono text-[11px] text-teal-300 break-all">
                hash: {ev.integrity_hash} | prev: {ev.previous_event_hash.slice(0, 16)}...
              </div>
            </div>
          ))}
        </div>
      )}

      {subTab === 'integrity' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-semibold text-white text-sm">Cryptographic SHA-256 Hash-Chain Verification</h3>
              <p className="text-slate-400">
                Detects tampering, deleted sequence numbers, or modified event payloads per tenant partition.
              </p>
            </div>
            <button
              onClick={handleVerifyChain}
              disabled={busy !== null}
              className="rounded-lg bg-teal-600 hover:bg-teal-500 px-4 py-2 font-semibold text-white"
            >
              {busy === 'verify-chain' ? 'Verifying...' : 'Verify Audit Chain Now'}
            </button>
          </div>
          {integrityHistory.map((chk) => (
            <div key={chk.id} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-1">
              <div className="flex justify-between font-semibold">
                <span className={chk.status === 'PASSED' ? 'text-emerald-300' : 'text-rose-300'}>
                  {chk.status} ({chk.events_checked} events checked)
                </span>
                <span className="text-slate-400">{chk.checked_at?.slice(0, 19)}</span>
              </div>
              <div>{chk.summary}</div>
              <div className="text-slate-400 text-[11px]">{chk.limitation_note}</div>
            </div>
          ))}
        </div>
      )}

      {subTab === 'reviews' && (
        <div className="space-y-4 text-xs text-slate-200">
          <form onSubmit={handleCreateReview} className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-2">
            <div className="font-semibold text-white text-sm">Open Governance Review Case</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <input
                required
                placeholder="Case title"
                value={newCaseTitle}
                onChange={(e) => setNewCaseTitle(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              />
              <input
                required
                placeholder="Description & concern details"
                value={newCaseDesc}
                onChange={(e) => setNewCaseDesc(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              />
            </div>
            <button type="submit" className="rounded bg-teal-600 hover:bg-teal-500 px-3 py-1.5 font-semibold text-white">
              Open Review Case
            </button>
          </form>

          {reviews.map((rc) => (
            <div key={rc.id} className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-2">
              <div className="flex flex-wrap justify-between gap-2">
                <div className="font-semibold text-white text-sm">
                  {rc.title} <span className="text-amber-300">[{rc.trigger_type} / {rc.priority}]</span>
                </div>
                <span className="px-2 py-0.5 rounded bg-slate-800 font-semibold text-teal-300">{rc.status}</span>
              </div>
              <div className="text-slate-300">{rc.description}</div>
              {rc.previous_decision_ref && <div className="text-slate-400">Original Ref: {rc.previous_decision_ref}</div>}
              {rc.comments.length > 0 && (
                <div className="rounded bg-slate-950 p-2 space-y-1">
                  {rc.comments.map((cm) => (
                    <div key={cm.id}>
                      <strong>{cm.author_role}:</strong> {cm.comment}
                    </div>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap gap-2 pt-1">
                <input
                  placeholder="Add comment..."
                  value={commentText[rc.id] || ''}
                  onChange={(e) => setCommentText((prev) => ({ ...prev, [rc.id]: e.target.value }))}
                  className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1 text-white"
                />
                <button
                  onClick={() => handleAddComment(rc.id)}
                  className="rounded bg-slate-800 px-2.5 py-1 text-white"
                >
                  Comment
                </button>
                {!['RESOLVED', 'CLOSED', 'REJECTED'].includes(rc.status) && (
                  <>
                    <button
                      onClick={() => handleResolveCase(rc.id, 'RESOLVED')}
                      className="rounded bg-emerald-700 px-2.5 py-1 text-white"
                    >
                      Resolve
                    </button>
                    <button
                      onClick={() => handleResolveCase(rc.id, 'REJECTED')}
                      className="rounded bg-rose-800 px-2.5 py-1 text-white"
                    >
                      Reject
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {modelMon && subTab === 'monitoring' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-white text-sm">Predictive Model Fairness & Drift Monitoring</h3>
            <span className="px-2 py-0.5 rounded bg-slate-800 font-semibold text-amber-300">{modelMon.status}</span>
          </div>
          {modelMon.status === 'INSUFFICIENT_DATA' ? (
            <div className="rounded border border-amber-500/40 bg-amber-950/60 p-3 flex items-center gap-2 text-amber-200">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              {modelMon.message}
            </div>
          ) : (
            modelMon.model_versions.map((mv) => (
              <div key={mv.id} className="rounded border border-slate-800 bg-slate-950/70 p-3">
                <strong className="text-white">
                  v{mv.version_number} ({mv.algorithm}) — {mv.approval_status}
                </strong>
                <div className="text-slate-400">{mv.limitations}</div>
              </div>
            ))
          )}
        </div>
      )}

      {activePolicy && subTab === 'policies' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-4">
          <h3 className="font-semibold text-white text-sm">
            Active Governance Policy v{activePolicy.version_number}
          </h3>
          <form onSubmit={handleUpdatePolicy} className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="space-y-1">
              <span>Min Subgroup Sample Size</span>
              <input
                type="number"
                min={2}
                value={polMinSample}
                onChange={(e) => setPolMinSample(Number(e.target.value))}
                className="w-full rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              />
            </label>
            <label className="space-y-1">
              <span>Four-Fifths Threshold (0.50–0.95)</span>
              <input
                type="number"
                step="0.05"
                min={0.5}
                max={0.95}
                value={polThreshold}
                onChange={(e) => setPolThreshold(Number(e.target.value))}
                className="w-full rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              />
            </label>
            <label className="space-y-1">
              <span>Audit Retention (Days)</span>
              <input
                type="number"
                min={90}
                value={polRetention}
                onChange={(e) => setPolRetention(Number(e.target.value))}
                className="w-full rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
              />
            </label>
            <input
              placeholder="Policy update rationale..."
              value={polNotes}
              onChange={(e) => setPolNotes(e.target.value)}
              className="md:col-span-2 rounded bg-slate-950 border border-slate-700 px-3 py-1.5 text-white"
            />
            <button type="submit" className="rounded bg-teal-600 hover:bg-teal-500 px-4 py-1.5 font-semibold text-white">
              Save Policy Version
            </button>
          </form>
          <div className="text-slate-400">Policy Version History: {policyHistory.length} version(s) recorded.</div>
        </div>
      )}
    </div>
  );
};

const GovStat: React.FC<{ label: string; value: string | number }> = ({ label, value }) => (
  <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
    <div className="text-xs text-slate-400">{label}</div>
    <div className="mt-1 text-xl font-bold text-white">{value}</div>
  </div>
);
