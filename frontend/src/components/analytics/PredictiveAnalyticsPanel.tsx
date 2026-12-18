import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Database,
  Layers,
  RefreshCw,
  Shield,
  Sliders,
  Sparkles,
  TrendingUp,
  Users,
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
  AnalyticsOverviewResponse,
  CohortForecastItem,
  DataQualityReport,
  DatasetSnapshotSummary,
  DemandForecastItem,
  HistoricalPlacementEda,
  InterventionItem,
  ModelsRegistryResponse,
  SkillRelationshipResponse,
  StudentPredictionItem,
} from '../../types/analytics';

type SubTab = 'overview' | 'eda' | 'data' | 'predictions' | 'demand' | 'interventions' | 'models';

const READINESS_BADGE_MAP: Record<string, string> = {
  HIGHER_ESTIMATED_READINESS: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  MODERATE_ESTIMATED_READINESS: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  ADDITIONAL_SUPPORT_RECOMMENDED: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  INSUFFICIENT_DATA: 'bg-slate-700/60 text-slate-300 border-slate-600',
  NOT_EVALUATED: 'bg-slate-700/60 text-slate-300 border-slate-600',
};

export const PredictiveAnalyticsPanel: React.FC = () => {
  const [subTab, setSubTab] = useState<SubTab>('overview');
  const [includeDemo, setIncludeDemo] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [eda, setEda] = useState<HistoricalPlacementEda | null>(null);
  const [skillRel, setSkillRel] = useState<SkillRelationshipResponse | null>(null);
  const [quality, setQuality] = useState<DataQualityReport | null>(null);
  const [datasets, setDatasets] = useState<DatasetSnapshotSummary[]>([]);
  const [modelsData, setModelsData] = useState<ModelsRegistryResponse | null>(null);
  const [predictions, setPredictions] = useState<StudentPredictionItem[]>([]);
  const [cohortForecasts, setCohortForecasts] = useState<CohortForecastItem[]>([]);
  const [demandMetric, setDemandMetric] = useState<string>('offers_count');
  const [demandForecast, setDemandForecast] = useState<DemandForecastItem | null>(null);
  const [interventions, setInterventions] = useState<InterventionItem[]>([]);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    const q = `include_synthetic_demo=${includeDemo}`;
    try {
      const [ov, edaRes, relRes, qualRes, dsRes, modRes, predRes, cfRes, dfRes, intRes] =
        await Promise.all([
          apiRequest<AnalyticsOverviewResponse>(`/api/analytics/overview?${q}`),
          apiRequest<HistoricalPlacementEda>(`/api/analytics/historical-placement?${q}`),
          apiRequest<SkillRelationshipResponse>(`/api/analytics/skill-relationships?${q}`),
          apiRequest<DataQualityReport>(`/api/analytics/data-quality?${q}`),
          apiRequest<DatasetSnapshotSummary[]>('/api/analytics/datasets'),
          apiRequest<ModelsRegistryResponse>('/api/analytics/models'),
          apiRequest<{ predictions: StudentPredictionItem[] }>(`/api/analytics/predictions?${q}`),
          apiRequest<CohortForecastItem[]>('/api/analytics/cohort-forecasts'),
          apiRequest<{ latest: DemandForecastItem }>(
            `/api/analytics/demand-forecasts?target_metric=${demandMetric}&${q}`
          ),
          apiRequest<InterventionItem[]>(`/api/analytics/interventions?${q}`),
        ]);
      setOverview(ov);
      setEda(edaRes);
      setSkillRel(relRes);
      setQuality(qualRes);
      setDatasets(dsRes);
      setModelsData(modRes);
      setPredictions(predRes.predictions);
      setCohortForecasts(cfRes);
      setDemandForecast(dfRes.latest);
      setInterventions(intRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load predictive analytics.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, [includeDemo, demandMetric]);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setBusyAction(label);
    setError(null);
    setNotice(null);
    try {
      await fn();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed: ${label}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handlePrepareSnapshot = () =>
    runAction('prepare', async () => {
      const snap = await apiRequest<DatasetSnapshotSummary>('/api/analytics/datasets/prepare', {
        method: 'POST',
        body: JSON.stringify({ include_synthetic_demo: includeDemo }),
      });
      setNotice(
        `Prepared dataset snapshot v${snap.version_number} (${snap.record_count} settled rows, ${snap.censored_count} censored).`
      );
    });

  const handleTrainModels = () =>
    runAction('train', async () => {
      const res = await apiRequest<{ status: string; message: string }>('/api/analytics/models/train', {
        method: 'POST',
        body: JSON.stringify({ include_synthetic_demo: includeDemo }),
      });
      setNotice(res.message);
    });

  const handleApproveModel = (modelId: string) =>
    runAction(`approve-${modelId}`, async () => {
      await apiRequest(`/api/analytics/models/${modelId}/approve`, {
        method: 'POST',
        body: JSON.stringify({ reason: 'Approved after T&P fairness & calibration review' }),
      });
      setNotice('Model version approved for advisory inference.');
    });

  const handleRetireModel = (modelId: string) =>
    runAction(`retire-${modelId}`, async () => {
      await apiRequest(`/api/analytics/models/${modelId}/retire`, {
        method: 'POST',
        body: JSON.stringify({ reason: 'Retired via T&P Governance Workspace' }),
      });
      setNotice('Model version retired.');
    });

  const handleMonitorModel = (modelId: string) =>
    runAction(`monitor-${modelId}`, async () => {
      const res = await apiRequest<{ realized_outcomes_count: number; drift_flags: string[] }>(
        `/api/analytics/models/${modelId}/monitor`,
        { method: 'POST' }
      );
      setNotice(
        `Monitoring completed (${res.realized_outcomes_count} realized outcomes). Flags: ${res.drift_flags.join(', ') || 'None'}`
      );
    });

  const handleGeneratePredictions = () =>
    runAction('predict', async () => {
      const res = await apiRequest<{ generated_count: number }>('/api/analytics/predictions/generate', {
        method: 'POST',
        body: JSON.stringify({ include_synthetic_demo: includeDemo }),
      });
      setNotice(`Generated ${res.generated_count} explainable student readiness estimates.`);
    });

  const handleReviewIntervention = (
    id: string,
    reviewStatus: 'APPROVED_FOR_OUTREACH' | 'DISMISSED' | 'COMPLETED'
  ) =>
    runAction(`review-${id}`, async () => {
      await apiRequest(`/api/analytics/interventions/${id}/review`, {
        method: 'POST',
        body: JSON.stringify({
          review_status: reviewStatus,
          review_note: `Updated by T&P Admin to ${reviewStatus}`,
        }),
      });
      setNotice(`Intervention marked ${reviewStatus}.`);
    });

  const subTabs: Array<{ id: SubTab; label: string; icon: React.ReactNode }> = [
    { id: 'overview', label: 'Analytics Overview', icon: <Activity className="w-4 h-4" /> },
    { id: 'eda', label: 'Historical EDA & Skills', icon: <BarChart3 className="w-4 h-4" /> },
    { id: 'data', label: 'Data Quality & Snapshots', icon: <Database className="w-4 h-4" /> },
    { id: 'predictions', label: 'Student Readiness Estimates', icon: <Users className="w-4 h-4" /> },
    { id: 'demand', label: 'Demand Forecasts', icon: <TrendingUp className="w-4 h-4" /> },
    { id: 'interventions', label: 'Support Interventions', icon: <Sparkles className="w-4 h-4" /> },
    { id: 'models', label: 'Model Lifecycle & Fairness', icon: <Shield className="w-4 h-4" /> },
  ];

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-300">
              <Layers className="w-4 h-4" />
              Predictive Placement Analytics Agent
            </div>
            <h2 className="mt-1 text-xl font-bold text-white">
              Institutional Placement Intelligence, Forecasting & Support Governance
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Strictly separates <span className="text-sky-300 font-semibold">Historical Actuals</span>{' '}
              from <span className="text-violet-300 font-semibold">Model-Generated Advisory Estimates</span>.
              Missing data remains explicitly labeled and unvalidated models cannot serve predictions.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-slate-300 bg-slate-950/80 border border-slate-800 px-3 py-1.5 rounded-lg cursor-pointer">
              <input
                type="checkbox"
                checked={includeDemo}
                onChange={(e) => setIncludeDemo(e.target.checked)}
                className="accent-indigo-500"
              />
              Include Synthetic Demo Records
            </label>
            <button
              onClick={() => void loadAll()}
              disabled={loading}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {subTabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setSubTab(t.id)}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                subTab === t.id
                  ? 'bg-indigo-600/20 text-indigo-300 border-indigo-500/40'
                  : 'bg-slate-950/50 text-slate-400 border-slate-800 hover:text-slate-200'
              }`}
            >
              {t.icon}
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {overview && subTab === 'overview' && (
        <div className="space-y-6">
          {!overview.data_readiness.ready_for_modeling && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
              <div className="text-sm text-amber-100">
                <div className="font-semibold">INSUFFICIENT HISTORICAL DATA FOR PREDICTIVE MODELING</div>
                <p className="mt-1 text-xs text-amber-200/90">{overview.data_readiness.reason}</p>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div className="rounded-2xl border border-sky-500/30 bg-slate-900/70 p-5 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                  Historical Actuals (Observed DB)
                </span>
                <span className="text-xs text-slate-400">{overview.historical_actuals.date_range}</span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 pt-1">
                <StatBox label="Non-Demo Students" value={overview.historical_actuals.sample_size_students} />
                <StatBox
                  label="Non-Mock Drives"
                  value={overview.historical_actuals.funnel.total_non_mock_drives}
                />
                <StatBox
                  label="Unique Applicants"
                  value={overview.historical_actuals.funnel.unique_applicant_students}
                />
                <StatBox label="Offers Released" value={overview.historical_actuals.funnel.offers_released} />
                <StatBox
                  label="Unique Students Placed"
                  value={overview.historical_actuals.funnel.unique_students_with_offers}
                />
                <StatBox
                  label="Synthetic Excluded"
                  value={overview.historical_actuals.excluded_synthetic_demo_students}
                />
              </div>
            </div>

            <div className="rounded-2xl border border-violet-500/30 bg-slate-900/70 p-5 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/30">
                  Model-Generated Advisory Layer
                </span>
                <span className="text-xs font-semibold text-slate-300">
                  {overview.predictive_status.status}
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 pt-1">
                <StatBox
                  label="Settled Outcomes"
                  value={overview.data_readiness.settled_labeled_students}
                />
                <StatBox label="Active Censored" value={overview.data_readiness.censored_active_students} />
                <StatBox
                  label="Approved Model"
                  value={
                    overview.predictive_status.approved_model
                      ? `v${overview.predictive_status.approved_model.version_number} (${overview.predictive_status.approved_model.algorithm})`
                      : 'None'
                  }
                />
                <StatBox
                  label="Stored Predictions"
                  value={overview.predictive_status.latest_predictions_count}
                />
                <StatBox
                  label="Support Actions"
                  value={overview.support_interventions.total_recommendations}
                />
                <StatBox
                  label="Pending Review"
                  value={overview.support_interventions.pending_review}
                />
              </div>
              <p className="text-xs text-slate-400">{overview.predictive_status.advisory_notice}</p>
            </div>
          </div>
        </div>
      )}

      {eda && subTab === 'eda' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-base font-semibold text-white">
                Cohort Placement Rates (Denominator: Unique Non-Demo Students)
              </h3>
              <span className="text-xs text-slate-400">
                Sample Size N={eda.sample_size_students} | {eda.date_range}
              </span>
            </div>
            {eda.cohorts.length === 0 ? (
              <p className="text-sm text-slate-400">No non-demo student cohorts matched the active filter.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="py-2 pr-3">Cohort</th>
                      <th className="py-2 pr-3">Total</th>
                      <th className="py-2 pr-3">Participating</th>
                      <th className="py-2 pr-3">Unique Placed</th>
                      <th className="py-2 pr-3">Rate (% of Total)</th>
                      <th className="py-2">Rate (% of Participating)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 text-slate-200">
                    {eda.cohorts.map((c) => (
                      <tr key={c.cohort_label}>
                        <td className="py-2 pr-3 font-medium">{c.cohort_label}</td>
                        <td className="py-2 pr-3">{c.total_students}</td>
                        <td className="py-2 pr-3">{c.participating_students}</td>
                        <td className="py-2 pr-3">{c.unique_placed_students}</td>
                        <td className="py-2 pr-3">
                          {c.placement_rate_of_total_pct !== null ? `${c.placement_rate_of_total_pct}%` : 'N/A'}
                        </td>
                        <td className="py-2">
                          {c.placement_rate_of_participating_pct !== null
                            ? `${c.placement_rate_of_participating_pct}%`
                            : 'N/A (0 applicants)'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
              <h3 className="text-base font-semibold text-white mb-3">Monthly Historical Recruitment Activity</h3>
              {eda.monthly_trend.length === 0 ? (
                <p className="text-sm text-slate-400">No historical non-mock drives or applications found.</p>
              ) : (
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={eda.monthly_trend}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} />
                      <YAxis stroke="#94a3b8" fontSize={11} />
                      <Tooltip
                        contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                      />
                      <Bar dataKey="drives" name="Drives" fill="#6366f1" />
                      <Bar dataKey="applications" name="Applications" fill="#38bdf8" />
                      <Bar dataKey="offers" name="Offers" fill="#10b981" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
              <h3 className="text-base font-semibold text-white mb-1">Skill-to-Outcome Statistical Associations</h3>
              <p className="text-xs text-slate-400 mb-3">{skillRel?.statistical_caveat}</p>
              {skillRel?.status === 'INSUFFICIENT_DATA' ? (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  {skillRel.message}
                </div>
              ) : (
                <div className="overflow-x-auto max-h-56">
                  <table className="w-full text-xs text-left">
                    <thead className="text-slate-400 border-b border-slate-800">
                      <tr>
                        <th className="py-1.5">Skill</th>
                        <th className="py-1.5">With Skill</th>
                        <th className="py-1.5">Placed Rate (With)</th>
                        <th className="py-1.5">Corr (r)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 text-slate-200">
                      {(skillRel?.relationships || []).map((r) => (
                        <tr key={r.skill_name}>
                          <td className="py-1.5 font-medium">{r.skill_name}</td>
                          <td className="py-1.5">
                            {r.students_with_skill}/{r.sample_size}
                          </td>
                          <td className="py-1.5">{r.placement_rate_with_skill_pct}%</td>
                          <td className="py-1.5">{r.correlation}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {quality && subTab === 'data' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-semibold text-white">Historical Data Quality & Leak-Free Snapshot Builder</h3>
              <p className="text-xs text-slate-400 mt-1">{quality.missingness_summary.missing_value_policy}</p>
            </div>
            <button
              onClick={handlePrepareSnapshot}
              disabled={busyAction !== null}
              className="rounded-lg bg-indigo-600 hover:bg-indigo-500 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
            >
              {busyAction === 'prepare' ? 'Preparing Snapshot...' : 'Prepare Point-in-Time Snapshot'}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs space-y-2">
              <div className="font-semibold text-slate-200">Population & Filtering</div>
              <div>Total Tenant Students: {quality.total_students_in_tenant}</div>
              <div>Synthetic Demo Excluded: {quality.excluded_synthetic_demo_students}</div>
              <div>Eligible Non-Demo Records: {quality.eligible_student_records}</div>
              <div>Mock Campaigns Excluded: {quality.drives_summary.mock_drive_campaigns_excluded}</div>
              <div>Active Cycles Censored: {quality.drives_summary.active_open_drives_censored}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs space-y-2">
              <div className="font-semibold text-slate-200">Hygiene & Deduplication</div>
              <div>Withdrawn Apps Excluded: {quality.data_hygiene.withdrawn_applications_excluded}</div>
              <div>Multi-Offer Students Deduplicated: {quality.data_hygiene.multi_offer_students_deduplicated}</div>
              <div>Duplicate Roll Nos: {quality.data_hygiene.duplicate_roll_numbers.length}</div>
              <div>Future/Invalid Timestamps: {quality.data_hygiene.future_or_invalid_timestamps}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs space-y-2">
              <div className="font-semibold text-slate-200">Explicit Missingness Counts</div>
              <div>Missing CGPA: {quality.missingness_summary.students_missing_cgpa}</div>
              <div>No Submitted Assessments: {quality.missingness_summary.students_without_submitted_assessments}</div>
              <div>No Active Skills: {quality.missingness_summary.students_without_active_skills}</div>
              <div className="text-amber-300 pt-1">
                Sensitive Features Blocked: {quality.excluded_sensitive_attributes.join(', ')}
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <h4 className="text-sm font-semibold text-white mb-3">Dataset Snapshot History</h4>
            {datasets.length === 0 ? (
              <p className="text-xs text-slate-400">No dataset snapshots prepared yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="py-2">Version</th>
                      <th className="py-2">Transform</th>
                      <th className="py-2">Rows (Pos / Neg)</th>
                      <th className="py-2">Censored</th>
                      <th className="py-2">Include Demo</th>
                      <th className="py-2">Cutoff</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 text-slate-200">
                    {datasets.map((ds) => (
                      <tr key={ds.id}>
                        <td className="py-2 font-semibold">v{ds.version_number}</td>
                        <td className="py-2">{ds.transformation_version}</td>
                        <td className="py-2">
                          {ds.record_count} ({ds.positive_count} / {ds.negative_count})
                        </td>
                        <td className="py-2">{ds.censored_count}</td>
                        <td className="py-2">{ds.include_synthetic_demo ? 'Yes' : 'No'}</td>
                        <td className="py-2">{ds.observation_cutoff?.slice(0, 19) || 'N/A'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {subTab === 'predictions' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-violet-500/30 bg-slate-900/70 p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-semibold text-white">
                Explainable Advisory Readiness Estimates
              </h3>
              <p className="text-xs text-slate-400 mt-1">
                Only an APPROVED model can emit readiness estimates. Predictions with &lt;30% feature coverage
                report INSUFFICIENT_DATA instead of guessing.
              </p>
            </div>
            <button
              onClick={handleGeneratePredictions}
              disabled={busyAction !== null || !overview?.predictive_status.has_approved_model}
              className="rounded-lg bg-violet-600 hover:bg-violet-500 px-4 py-2 text-xs font-semibold text-white disabled:opacity-40"
            >
              {busyAction === 'predict' ? 'Generating...' : 'Generate Advisory Predictions'}
            </button>
          </div>

          {!overview?.predictive_status.has_approved_model && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-200">
              No APPROVED predictive model is currently active. Visit <strong>Model Lifecycle & Fairness</strong> to
              train and approve a validated candidate model first.
            </div>
          )}

          {cohortForecasts.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
              <h4 className="text-sm font-semibold text-white mb-3">Cohort Readiness Forecasts</h4>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                {cohortForecasts.slice(0, 6).map((cf) => (
                  <div key={cf.id} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                    <div className="font-semibold text-white">{cf.cohort_label}</div>
                    <div className="mt-1 text-slate-400">
                      Cohort Size: {cf.cohort_size} ({cf.denominator_type})
                    </div>
                    <div className="mt-1 text-violet-300 font-semibold">
                      Mean Estimated Readiness:{' '}
                      {cf.predicted_rate_pct !== null ? `${cf.predicted_rate_pct}%` : 'INSUFFICIENT_DATA'}
                    </div>
                    {cf.uncertainty_interval?.ci_95_pct && (
                      <div className="text-slate-400 mt-0.5">
                        95% Interval: [{cf.uncertainty_interval.ci_95_pct[0]}%,{' '}
                        {cf.uncertainty_interval.ci_95_pct[1]}%]
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <h4 className="text-sm font-semibold text-white mb-3">
              Student Predictions ({predictions.length})
            </h4>
            {predictions.length === 0 ? (
              <p className="text-xs text-slate-400">No student predictions stored yet.</p>
            ) : (
              <div className="space-y-3">
                {predictions.map((p) => (
                  <div
                    key={p.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-2 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold text-white text-sm">
                          {p.student_name || p.student_id}
                        </span>
                        <span className="ml-2 text-slate-400">
                          {p.department || 'Unspecified'} | Batch {p.graduation_year || 'N/A'} | Coverage{' '}
                          {p.data_completeness_pct}%
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-violet-300">
                          {p.predicted_probability !== null
                            ? `${Math.round(p.predicted_probability * 100)}% est.`
                            : 'Withheld'}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded border font-semibold ${
                            READINESS_BADGE_MAP[p.readiness_label] || READINESS_BADGE_MAP.NOT_EVALUATED
                          }`}
                        >
                          {p.readiness_label}
                        </span>
                      </div>
                    </div>
                    <div className="text-slate-400">{p.confidence_note}</div>
                    <div className="flex flex-wrap gap-2 pt-1">
                      {(p.contributing_features?.top_factors || []).map((f) => (
                        <span
                          key={f.feature}
                          className="rounded bg-slate-900 border border-slate-800 px-2 py-1 text-[11px] text-slate-300"
                        >
                          {f.feature}: {f.value !== null ? f.value : 'MISSING'} (w={f.relative_importance})
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {subTab === 'demand' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold text-white">Placement Demand Time-Series Forecasting</h3>
              <p className="text-xs text-slate-400">
                Requires at least 6 distinct non-mock monthly historical observations before fitting a trend forecast.
              </p>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <Sliders className="w-4 h-4 text-slate-400" />
              <select
                value={demandMetric}
                onChange={(e) => setDemandMetric(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-slate-200"
              >
                <option value="offers_count">Offers Released / Month</option>
                <option value="accepted_offers_count">Offers Accepted / Month</option>
                <option value="applications_count">Applications / Month</option>
                <option value="drives_count">Placement Drives / Month</option>
              </select>
            </div>
          </div>

          {demandForecast && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-white">
                  Metric: {demandForecast.target_metric}
                </span>
                <span
                  className={`px-2 py-0.5 rounded text-xs font-semibold border ${
                    demandForecast.status === 'READY'
                      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                      : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                  }`}
                >
                  {demandForecast.status}
                </span>
              </div>
              <p className="text-xs text-slate-300">{demandForecast.assumptions}</p>

              {demandForecast.status === 'READY' && (
                <div className="h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={[
                        ...demandForecast.historical_series.map((h) => ({
                          month: h.month,
                          actual: h.value,
                          forecast: null,
                        })),
                        ...demandForecast.forecast_series.map((f) => ({
                          month: `${f.month} (Est)`,
                          actual: null,
                          forecast: f.predicted_value,
                        })),
                      ]}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} />
                      <YAxis stroke="#94a3b8" fontSize={11} />
                      <Tooltip
                        contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                      />
                      <Bar dataKey="actual" name="Observed Actual" fill="#38bdf8" />
                      <Bar dataKey="forecast" name="Forecast" fill="#a855f7" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {subTab === 'interventions' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-white">
                Actionable Student Support Recommendations
              </h3>
              <p className="text-xs text-slate-400">
                Neutral institutional outreach recommendations linked to existing Skill Profiling, Verification,
                Assessment, and Personalized Learning Path agents.
              </p>
            </div>
          </div>

          {interventions.length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 text-sm text-slate-400">
              No active intervention recommendations triggered for the current population.
            </div>
          ) : (
            <div className="space-y-3">
              {interventions.map((item) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 flex flex-wrap items-start justify-between gap-4"
                >
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="font-semibold text-white text-sm">
                        {item.student_name || item.student_id}
                      </span>
                      <span className="text-slate-400">({item.supporting_module})</span>
                      <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                        {item.trigger_code}
                      </span>
                      {item.is_already_completed && (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
                          Resolved
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-slate-300">{item.evidence_summary}</div>
                    <div className="text-xs text-indigo-300">{item.recommended_action}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-300 mr-2">{item.review_status}</span>
                    {item.review_status === 'PENDING_REVIEW' && (
                      <>
                        <button
                          onClick={() => handleReviewIntervention(item.id, 'APPROVED_FOR_OUTREACH')}
                          disabled={busyAction !== null}
                          className="rounded-lg bg-emerald-600/20 border border-emerald-500/40 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-600/30"
                        >
                          Approve Outreach
                        </button>
                        <button
                          onClick={() => handleReviewIntervention(item.id, 'DISMISSED')}
                          disabled={busyAction !== null}
                          className="rounded-lg bg-slate-800 border border-slate-700 px-2.5 py-1 text-xs font-medium text-slate-300 hover:bg-slate-700"
                        >
                          Dismiss
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {modelsData && subTab === 'models' && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-semibold text-white">
                Model Training, Candidate Comparison, Fairness & Approval Governance
              </h3>
              <p className="text-xs text-slate-400">
                Trains DummyClassifier baseline vs LogisticRegression, DecisionTree, and RandomForest via StratifiedKFold CV.
              </p>
            </div>
            <button
              onClick={handleTrainModels}
              disabled={busyAction !== null}
              className="rounded-lg bg-indigo-600 hover:bg-indigo-500 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
            >
              {busyAction === 'train' ? 'Evaluating Models...' : 'Train & Validate Candidate Models'}
            </button>
          </div>

          {modelsData.training_runs.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-3">
              <h4 className="text-sm font-semibold text-white">Latest Training Run</h4>
              <div className="text-xs text-slate-300">
                Status: <strong>{modelsData.training_runs[0].status}</strong> —{' '}
                {modelsData.training_runs[0].message}
              </div>
              {modelsData.training_runs[0].candidate_results.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="text-slate-400 border-b border-slate-800">
                      <tr>
                        <th className="py-1.5">Algorithm</th>
                        <th className="py-1.5">Accuracy</th>
                        <th className="py-1.5">ROC-AUC</th>
                        <th className="py-1.5">Brier</th>
                        <th className="py-1.5">4/5ths Ratio</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 text-slate-200">
                      {modelsData.training_runs[0].candidate_results.map((c) => (
                        <tr key={c.algorithm}>
                          <td className="py-1.5 font-medium">{c.algorithm}</td>
                          <td className="py-1.5">{c.metrics.accuracy}</td>
                          <td className="py-1.5">{c.metrics.roc_auc ?? 'N/A'}</td>
                          <td className="py-1.5">{c.metrics.brier_score}</td>
                          <td className="py-1.5">
                            {c.four_fifths_impact_ratio ?? 'N/A'}{' '}
                            {c.disparate_impact_warning ? '(Warning)' : ''}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-3">
            <h4 className="text-sm font-semibold text-white">Model Versions ({modelsData.models.length})</h4>
            {modelsData.models.length === 0 ? (
              <p className="text-xs text-slate-400">No model versions trained yet.</p>
            ) : (
              <div className="space-y-3">
                {modelsData.models.map((mv) => (
                  <div
                    key={mv.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-2 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold text-white text-sm">
                          v{mv.version_number} — {mv.algorithm}
                        </span>
                        <span className="ml-2 text-slate-400">{mv.validation_method}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`px-2 py-0.5 rounded font-semibold border ${
                            mv.approval_status === 'APPROVED'
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                              : mv.approval_status === 'CANDIDATE'
                              ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                              : 'bg-slate-800 text-slate-400 border-slate-700'
                          }`}
                        >
                          {mv.approval_status}
                        </span>
                        {mv.approval_status === 'CANDIDATE' && (
                          <button
                            onClick={() => handleApproveModel(mv.id)}
                            disabled={busyAction !== null}
                            className="rounded bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-white font-medium flex items-center gap-1"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" /> Approve
                          </button>
                        )}
                        {mv.approval_status !== 'RETIRED' && (
                          <button
                            onClick={() => handleRetireModel(mv.id)}
                            disabled={busyAction !== null}
                            className="rounded bg-slate-800 hover:bg-slate-700 px-2.5 py-1 text-slate-200"
                          >
                            Retire
                          </button>
                        )}
                        <button
                          onClick={() => handleMonitorModel(mv.id)}
                          disabled={busyAction !== null}
                          className="rounded bg-indigo-600/20 border border-indigo-500/40 px-2.5 py-1 text-indigo-200 hover:bg-indigo-600/30"
                        >
                          Monitor Drift
                        </button>
                      </div>
                    </div>
                    <div className="text-slate-300">
                      ROC-AUC: {String(mv.metrics.roc_auc ?? 'N/A')} | Brier: {String(mv.metrics.brier_score)} |
                      Baseline Brier: {String(mv.metrics.baseline_brier_score)} | Fairness:{' '}
                      {mv.fairness_report.note}
                    </div>
                    <div className="text-slate-400">{mv.limitations}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

const StatBox: React.FC<{ label: string; value: string | number }> = ({ label, value }) => (
  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
    <div className="text-[11px] text-slate-400">{label}</div>
    <div className="mt-0.5 text-lg font-bold text-white">{value}</div>
  </div>
);
