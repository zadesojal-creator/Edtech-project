import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  GitCompare,
  HelpCircle,
  Play,
  Plus,
  Search,
  Sparkles,
  XCircle,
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
import { apiRequest } from '../api/client';
import type {
  JobDescriptionItem,
  LearningPathPlanResponse,
  OccupationalStandardItem,
  SkillGapAnalysisReport,
  SkillGapItem,
} from '../types/gap';

export function SkillGapPage() {
  const [jobs, setJobs] = useState<JobDescriptionItem[]>([]);
  const [standards, setStandards] = useState<OccupationalStandardItem[]>([]);
  const [analyses, setAnalyses] = useState<SkillGapAnalysisReport[]>([]);
  const [activeReport, setActiveReport] = useState<SkillGapAnalysisReport | null>(null);
  const [comparisons, setComparisons] = useState<SkillGapAnalysisReport[]>([]);
  const [selectedForCompare, setSelectedForCompare] = useState<string[]>([]);
  const [learningPath, setLearningPath] = useState<LearningPathPlanResponse | null>(null);

  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // JD submission form state
  const [showAddJd, setShowAddJd] = useState(false);
  const [jdTitle, setJdTitle] = useState('');
  const [jdRoleCategory, setJdRoleCategory] = useState('Software Development Engineer');
  const [jdCompany, setJdCompany] = useState('');
  const [jdUrl, setJdUrl] = useState('');
  const [jdText, setJdText] = useState('');

  // Report UI tabs
  const [gapTab, setGapTab] = useState<'meeting' | 'missing' | 'improve' | 'insufficient'>('missing');
  const [showFormula, setShowFormula] = useState(false);
  const [expandedEvidenceId, setExpandedEvidenceId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = search.trim() ? `?search=${encodeURIComponent(search.trim())}` : '';
      const [jobsRes, rolesRes, latestRes] = await Promise.all([
        apiRequest<{ jobs: JobDescriptionItem[] }>(`/api/gap/jobs${qs}`),
        apiRequest<{ occupational_standards: OccupationalStandardItem[] }>('/api/gap/roles'),
        apiRequest<{ analyses: SkillGapAnalysisReport[] }>('/api/gap/latest'),
      ]);
      setJobs(jobsRes.jobs);
      setStandards(rolesRes.occupational_standards);
      setAnalyses(latestRes.analyses);
      if (latestRes.analyses.length > 0 && !activeReport) {
        setActiveReport(latestRes.analyses[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Skill Gap Analysis data.');
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleSubmitJd(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiRequest<JobDescriptionItem>('/api/gap/jobs', {
        method: 'POST',
        body: JSON.stringify({
          title: jdTitle,
          role_category: jdRoleCategory,
          company_name: jdCompany || null,
          source_url: jdUrl || null,
          raw_description: jdText || null,
        }),
      });
      setShowAddJd(false);
      setJdTitle('');
      setJdCompany('');
      setJdUrl('');
      setJdText('');
      setNotice(`Job description '${created.title}' ingested (${created.required_skills_count} skills extracted). Analyzing gap...`);
      const report = await apiRequest<SkillGapAnalysisReport>(`/api/gap/analyze/${created.id}`, {
        method: 'POST',
      });
      setActiveReport(report);
      setLearningPath(null);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to ingest job description.');
    } finally {
      setBusy(false);
    }
  }

  async function handleImportStandard(standardId: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiRequest<JobDescriptionItem>('/api/gap/jobs/import-standard', {
        method: 'POST',
        body: JSON.stringify({ standard_id: standardId }),
      });
      const report = await apiRequest<SkillGapAnalysisReport>(`/api/gap/analyze/${created.id}`, {
        method: 'POST',
      });
      setActiveReport(report);
      setLearningPath(null);
      setNotice(`Imported occupational baseline '${created.title}' and computed gap analysis.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to import occupational standard.');
    } finally {
      setBusy(false);
    }
  }

  async function handleAnalyzeJob(jdId: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const report = await apiRequest<SkillGapAnalysisReport>(`/api/gap/analyze/${jdId}`, {
        method: 'POST',
      });
      setActiveReport(report);
      setLearningPath(null);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Gap analysis failed.');
    } finally {
      setBusy(false);
    }
  }

  async function handleCompareSelected() {
    if (selectedForCompare.length < 2) {
      setError('Select at least 2 job descriptions to compare.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{ comparisons: SkillGapAnalysisReport[] }>('/api/gap/compare', {
        method: 'POST',
        body: JSON.stringify({ job_description_ids: selectedForCompare }),
      });
      setComparisons(res.comparisons);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Role comparison failed.');
    } finally {
      setBusy(false);
    }
  }

  async function handleStartLearningPath(analysisId: string) {
    setBusy(true);
    setError(null);
    try {
      const plan = await apiRequest<LearningPathPlanResponse>(
        `/api/gap/analyses/${analysisId}/learning-path`,
        { method: 'POST' }
      );
      setLearningPath(plan);
      setNotice(`Generated ${plan.summary.total_modules} gap-driven learning module(s) via the Learning Path Agent.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Learning Path generation failed.');
    } finally {
      setBusy(false);
    }
  }

  function toggleCompare(jdId: string) {
    setSelectedForCompare((prev) =>
      prev.includes(jdId) ? prev.filter((id) => id !== jdId) : [...prev, jdId]
    );
  }

  const activeItems: SkillGapItem[] = activeReport
    ? gapTab === 'meeting'
      ? activeReport.sections.meeting_requirements
      : gapTab === 'missing'
      ? activeReport.sections.missing_skills
      : gapTab === 'improve'
      ? activeReport.sections.requires_improvement
      : activeReport.sections.insufficient_evidence
    : [];

  const comparisonChartData = comparisons.map((c) => ({
    name: c.target_role_title.length > 22 ? `${c.target_role_title.slice(0, 20)}…` : c.target_role_title,
    match: c.role_match_score,
    mandatory: c.mandatory_coverage_pct,
    evidence: c.evidence_coverage_pct,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Industry Skill Gap Analysis
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Compare your actual verified & extracted skill profile against real job descriptions and occupational standards.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selectedForCompare.length >= 2 && (
            <button
              onClick={handleCompareSelected}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-indigo-300 bg-indigo-50 text-indigo-700 text-xs font-semibold"
            >
              <GitCompare className="w-4 h-4" />
              Compare ({selectedForCompare.length}) Roles
            </button>
          )}
          <button
            onClick={() => setShowAddJd(!showAddJd)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-xs"
          >
            <Plus className="w-4 h-4" />
            Add Company / Job Description
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>}

      {/* Add Job Description Form */}
      {showAddJd && (
        <form
          onSubmit={handleSubmitJd}
          className="bg-white rounded-2xl border border-indigo-200 p-6 shadow-xs space-y-4"
        >
          <h3 className="font-bold text-sm text-slate-900">
            Ingest Target Company / Job Description
          </h3>
          <div className="grid sm:grid-cols-3 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Job Title</label>
              <input
                type="text"
                required
                value={jdTitle}
                onChange={(e) => setJdTitle(e.target.value)}
                placeholder="e.g., Backend Engineer (Python/FastAPI)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Role Category</label>
              <select
                value={jdRoleCategory}
                onChange={(e) => setJdRoleCategory(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                {[
                  'Software Development Engineer',
                  'Backend Developer',
                  'Frontend Developer',
                  'Data Analyst',
                  'Machine Learning Engineer',
                  'AI Engineer',
                  'Data Scientist',
                ].map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Company Name</label>
              <input
                type="text"
                value={jdCompany}
                onChange={(e) => setJdCompany(e.target.value)}
                placeholder="e.g., FinStack Technologies"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
          </div>
          <div className="text-xs">
            <label className="block font-semibold text-slate-700 mb-1">
              Career Page URL (Optional — SSRF-protected fetch if accessible)
            </label>
            <input
              type="url"
              value={jdUrl}
              onChange={(e) => setJdUrl(e.target.value)}
              placeholder="https://company.example.com/careers/backend-engineer"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div className="text-xs">
            <label className="block font-semibold text-slate-700 mb-1">
              Job Description Text (Required if URL is omitted or protected)
            </label>
            <textarea
              rows={5}
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
              placeholder="Paste the full job description with Required Skills and Preferred Skills..."
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowAddJd(false)}
              className="px-3 py-1.5 text-xs font-semibold text-slate-600"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold disabled:opacity-50"
            >
              {busy ? 'Extracting & Analyzing...' : 'Ingest JD & Analyze Gap'}
            </button>
          </div>
        </form>
      )}

      {/* Search & Available JDs + ESCO/ONET Standards */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search available job descriptions by title, company, or skill..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase text-slate-400">
              Import ESCO / O*NET Baseline:
            </span>
            {standards.map((st) => (
              <button
                key={st.standard_id}
                onClick={() => handleImportStandard(st.standard_id)}
                disabled={busy}
                className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:border-indigo-300 bg-slate-50 text-xs font-medium text-slate-700"
              >
                + {st.role_category}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <p className="text-xs text-slate-500">Loading available job descriptions...</p>
        ) : jobs.length === 0 ? (
          <div className="p-6 rounded-xl bg-slate-50 border border-slate-200 text-center text-xs text-slate-600">
            No job descriptions ingested yet. Paste a genuine company job description above or import an ESCO / O*NET occupational baseline to run gap analysis.
          </div>
        ) : (
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
            {jobs.map((jd) => {
              const checked = selectedForCompare.includes(jd.id);
              const existingAnalysis = analyses.find((a) => a.job_description_id === jd.id);
              return (
                <div
                  key={jd.id}
                  className={`p-4 rounded-xl border transition space-y-2 ${
                    activeReport?.job_description_id === jd.id
                      ? 'border-indigo-400 bg-indigo-50/30'
                      : 'border-slate-200 bg-white'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-[11px] font-semibold uppercase text-indigo-600">
                        {jd.company_name || jd.source_type}
                      </p>
                      <h3 className="font-bold text-sm text-slate-900">{jd.title}</h3>
                    </div>
                    <label className="inline-flex items-center gap-1 text-[11px] text-slate-500 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleCompare(jd.id)}
                      />
                      Compare
                    </label>
                  </div>
                  <p className="text-xs text-slate-500">
                    {jd.required_skills_count} extracted skills • v{jd.current_version} • {jd.source_reliability} reliability
                  </p>
                  <div className="flex items-center justify-between pt-1">
                    {existingAnalysis ? (
                      <span className="text-xs font-bold text-slate-800">
                        Last Match: {existingAnalysis.role_match_score}%
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">Not analyzed yet</span>
                    )}
                    <button
                      onClick={() => handleAnalyzeJob(jd.id)}
                      disabled={busy}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold"
                    >
                      <Play className="w-3 h-3" />
                      Analyze
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Multi-Role Comparison Section */}
      {comparisons.length >= 2 && (
        <div className="bg-white rounded-2xl border border-indigo-200 p-5 shadow-xs space-y-4">
          <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <GitCompare className="w-4 h-4 text-indigo-600" />
            Multi-Role & Company Comparison ({comparisons.length} Roles)
          </h2>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonChartData} margin={{ top: 8, right: 16, left: -12, bottom: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#475569' }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="match" name="Role-Match (%)" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                <Bar dataKey="mandatory" name="Mandatory Cov (%)" fill="#10b981" radius={[6, 6, 0, 0]} />
                <Bar dataKey="evidence" name="Evidence Cov (%)" fill="#f59e0b" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 font-semibold uppercase text-slate-500">
                  <th className="py-2.5 px-3">Role & Company</th>
                  <th className="py-2.5 px-3">Match Score</th>
                  <th className="py-2.5 px-3">Mandatory Cov.</th>
                  <th className="py-2.5 px-3">Meeting</th>
                  <th className="py-2.5 px-3">Missing</th>
                  <th className="py-2.5 px-3">Needs Improve</th>
                  <th className="py-2.5 px-3">Insuff. Ev.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {comparisons.map((c) => (
                  <tr key={c.analysis_id} className="hover:bg-slate-50">
                    <td className="py-2.5 px-3 font-semibold text-slate-900">
                      {c.target_role_title} ({c.company_name || c.source_type})
                    </td>
                    <td className="py-2.5 px-3 font-bold text-indigo-700">{c.role_match_score}%</td>
                    <td className="py-2.5 px-3">{c.mandatory_coverage_pct}%</td>
                    <td className="py-2.5 px-3 text-emerald-700 font-semibold">{c.summary_counts.meeting_requirement}</td>
                    <td className="py-2.5 px-3 text-rose-700 font-semibold">{c.summary_counts.missing}</td>
                    <td className="py-2.5 px-3 text-amber-700 font-semibold">{c.summary_counts.requires_improvement}</td>
                    <td className="py-2.5 px-3 text-slate-600 font-semibold">{c.summary_counts.insufficient_evidence}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Active Personalized Skill-Gap Report */}
      {activeReport && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 uppercase">
                  <Briefcase className="w-4 h-4" />
                  {activeReport.company_name || activeReport.source_type} • Version v{activeReport.requirement_version}
                </div>
                <h2 className="text-xl font-bold text-slate-900 mt-1">{activeReport.target_role_title}</h2>
                {activeReport.source_url && (
                  <a
                    href={activeReport.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:underline mt-0.5"
                  >
                    Requirement Source <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>

              <button
                onClick={() => handleStartLearningPath(activeReport.analysis_id)}
                disabled={busy}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs"
              >
                <BookOpen className="w-4 h-4" />
                Start Personalized Learning Path
              </button>
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="p-3.5 rounded-xl bg-indigo-50 border border-indigo-200">
                <p className="text-[11px] font-semibold uppercase text-indigo-700">Role-Match Score</p>
                <p className="text-2xl font-bold text-indigo-900 mt-0.5">{activeReport.role_match_score}%</p>
              </div>
              <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200">
                <p className="text-[11px] font-semibold uppercase text-emerald-700">Mandatory Coverage</p>
                <p className="text-2xl font-bold text-emerald-900 mt-0.5">{activeReport.mandatory_coverage_pct}%</p>
              </div>
              <div className="p-3.5 rounded-xl bg-sky-50 border border-sky-200">
                <p className="text-[11px] font-semibold uppercase text-sky-700">Preferred Coverage</p>
                <p className="text-2xl font-bold text-sky-900 mt-0.5">{activeReport.preferred_coverage_pct}%</p>
              </div>
              <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200">
                <p className="text-[11px] font-semibold uppercase text-amber-700">Evidence Coverage</p>
                <p className="text-2xl font-bold text-amber-900 mt-0.5">{activeReport.evidence_coverage_pct}%</p>
              </div>
            </div>

            {activeReport.readiness_notes.map((note, idx) => (
              <div key={idx} className="text-xs text-slate-600 bg-slate-50 px-3.5 py-2 rounded-xl border border-slate-200">
                {note}
              </div>
            ))}

            <button
              type="button"
              onClick={() => setShowFormula(!showFormula)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 hover:underline"
            >
              {showFormula ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              Explain Score Formula ({activeReport.scoring_formula_version})
            </button>
            {showFormula && (
              <div className="p-3.5 rounded-xl bg-slate-900 text-slate-100 text-xs space-y-2">
                <p className="font-mono">{activeReport.scoring_breakdown.formula}</p>
                <p className="text-slate-300">
                  Weights: Mandatory={activeReport.scoring_breakdown.mandatory_weight}, Preferred={activeReport.scoring_breakdown.preferred_weight}, Confidence Factor={String(activeReport.scoring_breakdown.confidence_factor_enabled)}
                </p>
              </div>
            )}
          </div>

          {/* 4 Gap Categories Tabs */}
          <div className="flex flex-wrap gap-2">
            {[
              { id: 'missing', label: `Missing Skills (${activeReport.summary_counts.missing})`, icon: <XCircle className="w-4 h-4 text-rose-600" /> },
              { id: 'improve', label: `Requires Improvement (${activeReport.summary_counts.requires_improvement})`, icon: <AlertTriangle className="w-4 h-4 text-amber-600" /> },
              { id: 'insufficient', label: `Insufficient Evidence (${activeReport.summary_counts.insufficient_evidence})`, icon: <HelpCircle className="w-4 h-4 text-slate-600" /> },
              { id: 'meeting', label: `Meeting Requirements (${activeReport.summary_counts.meeting_requirement})`, icon: <CheckCircle2 className="w-4 h-4 text-emerald-600" /> },
            ].map((t) => (
              <button
                key={t.id}
                onClick={() => setGapTab(t.id as typeof gapTab)}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border transition ${
                  gapTab === t.id
                    ? 'bg-slate-900 text-white border-slate-900'
                    : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            ))}
          </div>

          <div className="space-y-3">
            {activeItems.length === 0 ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
                No skills in this category.
              </div>
            ) : (
              activeItems.map((item) => (
                <div key={item.gap_result_id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span className="font-bold text-slate-900">{item.skill_name}</span>
                      <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                        {item.requirement_type}
                      </span>
                      <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                        Priority: {item.priority}
                      </span>
                      {item.taxonomy.mapped && (
                        <span className="text-[11px] px-2 py-0.5 rounded bg-emerald-50 text-emerald-700">
                          ESCO/O*NET Mapped
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-slate-600">
                      Actual: <strong>{item.actual_label}</strong> vs Required:{' '}
                      <strong>{item.required_label}</strong>
                    </div>
                  </div>
                  <p className="text-xs text-slate-700">{item.recommendation_trace}</p>
                  <p className="text-xs text-slate-500 bg-slate-50 p-2.5 rounded-xl border border-slate-100">
                    <strong>JD Rationale ({item.original_required_term}):</strong> "{item.requirement_rationale}"
                  </p>
                  {item.supporting_evidence.length > 0 && (
                    <div>
                      <button
                        onClick={() =>
                          setExpandedEvidenceId(
                            expandedEvidenceId === item.gap_result_id ? null : item.gap_result_id
                          )
                        }
                        className="text-xs font-semibold text-indigo-600 hover:underline"
                      >
                        {expandedEvidenceId === item.gap_result_id
                          ? 'Hide Supporting Evidence'
                          : `View Supporting Evidence (${item.supporting_evidence.length})`}
                      </button>
                      {expandedEvidenceId === item.gap_result_id && (
                        <div className="mt-2 space-y-1.5">
                          {item.supporting_evidence.map((ev, i) => (
                            <div key={i} className="text-xs p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                              <span className="font-bold uppercase text-indigo-700">{ev.source}</span> ({ev.verification_status}) — {ev.description}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* Learning Path Agent Output */}
      {learningPath && (
        <div className="bg-white rounded-2xl border border-emerald-200 p-6 shadow-xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-bold text-slate-900 flex items-center gap-2">
                <Sparkles className="w-5 h-5 text-emerald-600" />
                Learning Path Agent Plan for {learningPath.target_role}
              </h2>
              <p className="text-xs text-slate-500">
                Dynamically generated from your real skill gap analysis ({learningPath.summary.total_modules} modules, {learningPath.summary.high_priority_count} high priority).
              </p>
            </div>
          </div>
          <div className="space-y-3">
            {learningPath.modules.map((mod) => (
              <div key={mod.order} className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-sm text-slate-900">
                    #{mod.order} {mod.skill_name} ({mod.action_type.replaceAll('_', ' ')})
                  </span>
                  <span className="text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                    {mod.current_proficiency} → {mod.target_proficiency}
                  </span>
                </div>
                <p className="text-xs text-slate-600">{mod.learning_objective}</p>
                <ul className="list-disc pl-5 text-xs text-slate-700 space-y-0.5">
                  {mod.activities.map((act, idx) => (
                    <li key={idx}>{act}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
