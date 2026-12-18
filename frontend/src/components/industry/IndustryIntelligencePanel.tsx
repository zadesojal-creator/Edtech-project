import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  Briefcase,
  CheckCircle2,
  Database,
  FileText,
  Globe,
  RefreshCw,
  Shield,
  Sparkles,
  TrendingUp,
  Upload,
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
import { apiRequest, uploadMultipart } from '../../api/client';
import type {
  IndustryCollectionJobItem,
  IndustryDashboardResponse,
  IndustryDataSourceItem,
  IndustryJobPostingItem,
  IndustryJobSkillItem,
  IndustryLearningRecItem,
  IndustryReviewItem,
  IndustryRoleProfileItem,
} from '../../types/industry';

type SubTab =
  | 'overview'
  | 'sources'
  | 'postings'
  | 'demand'
  | 'trends'
  | 'roles'
  | 'reviews';

export const IndustryIntelligencePanel: React.FC = () => {
  const [subTab, setSubTab] = useState<SubTab>('overview');
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [dashboard, setDashboard] = useState<IndustryDashboardResponse | null>(null);
  const [sources, setSources] = useState<IndustryDataSourceItem[]>([]);
  const [jobsHistory, setJobsHistory] = useState<IndustryCollectionJobItem[]>([]);
  const [postings, setPostings] = useState<IndustryJobPostingItem[]>([]);
  const [selectedPostingId, setSelectedPostingId] = useState<string | null>(null);
  const [selectedPostingReqs, setSelectedPostingReqs] = useState<IndustryJobSkillItem[]>([]);
  const [roleProfiles, setRoleProfiles] = useState<IndustryRoleProfileItem[]>([]);
  const [reviews, setReviews] = useState<IndustryReviewItem[]>([]);
  const [learningRecs, setLearningRecs] = useState<IndustryLearningRecItem[]>([]);

  // Filters for postings
  const [filterCompany, setFilterCompany] = useState('');
  const [filterRole, setFilterRole] = useState('');
  const [filterLocation, setFilterLocation] = useState('');

  // Form states
  const [newSourceName, setNewSourceName] = useState('');
  const [newSourceAdapter, setNewSourceAdapter] = useState('COMPANY_CAREER_PAGE');
  const [newSourceUrl, setNewSourceUrl] = useState('');

  const [subTitle, setSubTitle] = useState('');
  const [subCompany, setSubCompany] = useState('');
  const [subLocation, setSubLocation] = useState('');
  const [subText, setSubText] = useState('');
  const [subUrl, setSubUrl] = useState('');
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const qParts: string[] = [];
      if (filterCompany.trim()) qParts.push(`company=${encodeURIComponent(filterCompany.trim())}`);
      if (filterRole.trim()) qParts.push(`role=${encodeURIComponent(filterRole.trim())}`);
      if (filterLocation.trim()) qParts.push(`location=${encodeURIComponent(filterLocation.trim())}`);
      const q = qParts.length ? `?${qParts.join('&')}` : '';

      const [dash, srcRes, cjRes, postRes, roleRes, revRes, lrRes] = await Promise.all([
        apiRequest<IndustryDashboardResponse>('/api/industry/dashboard'),
        apiRequest<IndustryDataSourceItem[]>('/api/industry/sources'),
        apiRequest<IndustryCollectionJobItem[]>('/api/industry/collection/jobs'),
        apiRequest<{ items: IndustryJobPostingItem[] }>(`/api/industry/jobs${q}`),
        apiRequest<IndustryRoleProfileItem[]>('/api/industry/roles'),
        apiRequest<IndustryReviewItem[]>('/api/industry/reviews'),
        apiRequest<IndustryLearningRecItem[]>('/api/industry/learning-recommendations'),
      ]);
      setDashboard(dash);
      setSources(srcRes);
      setJobsHistory(cjRes);
      setPostings(postRes.items);
      setRoleProfiles(roleRes);
      setReviews(revRes);
      setLearningRecs(lrRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Industry Skill Intelligence.');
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
      setError(err instanceof Error ? err.message : `Action failed: ${key}`);
    } finally {
      setBusy(null);
    }
  };

  const handleRunCollection = (sourceId?: string) =>
    runAction('collect', async () => {
      const res = await apiRequest<IndustryCollectionJobItem>('/api/industry/collection/run', {
        method: 'POST',
        body: JSON.stringify({ source_id: sourceId ?? null }),
      });
      setNotice(
        `Collection finished (${res.status}): ${res.new_postings_count} new postings ingested, ${res.duplicate_skipped_count} duplicates skipped, ${res.error_count} source errors.`
      );
    });

  const handleCreateSource = (e: React.FormEvent) => {
    e.preventDefault();
    void runAction('add-source', async () => {
      const created = await apiRequest<IndustryDataSourceItem>('/api/industry/sources', {
        method: 'POST',
        body: JSON.stringify({
          name: newSourceName,
          adapter_type: newSourceAdapter,
          endpoint_url: newSourceUrl || null,
          is_enabled: true,
        }),
      });
      setNewSourceName('');
      setNewSourceUrl('');
      setNotice(`Registered source '${created.name}' (${created.health_status}).`);
    });
  };

  const handleToggleSource = (src: IndustryDataSourceItem) =>
    runAction(`toggle-${src.id}`, async () => {
      await apiRequest(`/api/industry/sources/${src.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_enabled: !src.is_enabled }),
      });
      setNotice(`Source '${src.name}' ${!src.is_enabled ? 'enabled' : 'disabled'}.`);
    });

  const handleSubmitPosting = (e: React.FormEvent) => {
    e.preventDefault();
    void runAction('submit-jd', async () => {
      if (uploadFile) {
        const fd = new FormData();
        fd.append('file', uploadFile);
        fd.append('title', subTitle);
        fd.append('company_name', subCompany);
        if (subLocation) fd.append('location', subLocation);
        const res = await uploadMultipart<{ posting: IndustryJobPostingItem; requirements: IndustryJobSkillItem[] }>(
          '/api/industry/jobs/upload',
          fd
        );
        setNotice(
          `Uploaded '${res.posting.title}' and extracted ${res.requirements.length} skill requirement(s).`
        );
        setUploadFile(null);
      } else {
        const res = await apiRequest<{ posting: IndustryJobPostingItem; requirements: IndustryJobSkillItem[] }>(
          '/api/industry/jobs/submit',
          {
            method: 'POST',
            body: JSON.stringify({
              title: subTitle,
              company_name: subCompany,
              location: subLocation || null,
              raw_description: subText || null,
              source_url: subUrl || null,
            }),
          }
        );
        setNotice(
          `Processed '${res.posting.title}' (${res.requirements.length} skill signals extracted).`
        );
      }
      setSubTitle('');
      setSubCompany('');
      setSubLocation('');
      setSubText('');
      setSubUrl('');
    });
  };

  const handleInspectPosting = async (jobId: string) => {
    setSelectedPostingId(jobId);
    try {
      const res = await apiRequest<{ requirements: IndustryJobSkillItem[] }>(
        `/api/industry/jobs/${jobId}/requirements`
      );
      setSelectedPostingReqs(res.requirements);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load posting skills.');
    }
  };

  const handleApproveRole = (roleId: string) =>
    runAction(`approve-role-${roleId}`, async () => {
      const res = await apiRequest<IndustryRoleProfileItem>(`/api/industry/roles/${roleId}/approve`, {
        method: 'POST',
        body: JSON.stringify({ sync_to_gap_agent: true }),
      });
      setNotice(
        `Approved '${res.role_name}' (v${res.current_version}) and synced requirement feed to Industry Skill Gap Agent.`
      );
    });

  const handleRefreshLearningRecs = () =>
    runAction('refresh-learning', async () => {
      const recs = await apiRequest<IndustryLearningRecItem[]>(
        '/api/industry/learning-recommendations/refresh',
        { method: 'POST' }
      );
      setNotice(`Generated ${recs.length} learning roadmap recommendation(s) from verified resources.`);
    });

  const handleReviewLearningRec = (recId: string, status: 'APPROVED' | 'DISMISSED') =>
    runAction(`lr-${recId}`, async () => {
      await apiRequest(`/api/industry/learning-recommendations/${recId}/review`, {
        method: 'POST',
        body: JSON.stringify({ status, review_note: `Marked ${status} by T&P Admin` }),
      });
      setNotice(`Learning recommendation marked ${status}.`);
    });

  const handleResolveReview = (reviewId: string, approve: boolean) =>
    runAction(`rev-${reviewId}`, async () => {
      await apiRequest(`/api/industry/reviews/${reviewId}/${approve ? 'approve' : 'reject'}`, {
        method: 'POST',
        body: JSON.stringify({
          create_alias: approve,
          review_note: approve ? 'Approved into taxonomy & alias dictionary' : 'Rejected noisy candidate',
        }),
      });
      setNotice(`Skill review ${approve ? 'approved' : 'rejected'}.`);
    });

  const tabs: Array<{ id: SubTab; label: string; icon: React.ReactNode }> = [
    { id: 'overview', label: 'Overview', icon: <BarChart3 className="w-4 h-4" /> },
    { id: 'sources', label: 'Sources & Collection', icon: <Database className="w-4 h-4" /> },
    { id: 'postings', label: 'Job Postings & Upload', icon: <FileText className="w-4 h-4" /> },
    { id: 'demand', label: 'Skill Demand', icon: <Sparkles className="w-4 h-4" /> },
    { id: 'trends', label: 'Emerging Trends', icon: <TrendingUp className="w-4 h-4" /> },
    { id: 'roles', label: 'Role Profiles & Sync', icon: <Briefcase className="w-4 h-4" /> },
    { id: 'reviews', label: `Review Queue (${reviews.filter((r) => r.status === 'PENDING').length})`, icon: <Shield className="w-4 h-4" /> },
  ];

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 text-slate-100">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-cyan-300">
              <Globe className="w-4 h-4" />
              Industry Skill Demand Intelligence Agent
            </div>
            <h2 className="mt-1 text-xl font-bold text-white">
              Verified Market Requirements, Taxonomy Normalization & Demand Sync
            </h2>
            <p className="mt-1 text-xs text-slate-300">
              Collects from authorized APIs, placement drives, O*NET/ESCO standards, and verified JD uploads.
              Never fabricates postings, salary figures, or market percentages.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => handleRunCollection()}
              disabled={busy !== null}
              className="flex items-center gap-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy === 'collect' ? 'animate-spin' : ''}`} />
              {busy === 'collect' ? 'Collecting...' : 'Run Collection'}
            </button>
            <button
              onClick={() => void loadAll()}
              disabled={loading}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Refresh
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setSubTab(t.id)}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                subTab === t.id
                  ? 'bg-cyan-600/20 text-cyan-200 border-cyan-500/50'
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

      {dashboard && subTab === 'overview' && (
        <div className="space-y-5">
          {dashboard.demand.sample_status !== 'SUFFICIENT_SAMPLE' && (
            <div className="rounded-xl border border-amber-500/60 bg-amber-950/80 p-4 flex items-start gap-3 text-xs text-amber-100">
              <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0" />
              <div>
                <div className="font-semibold">{dashboard.demand.sample_status}</div>
                <p className="mt-1">{dashboard.demand.disclosure_note}</p>
              </div>
            </div>
          )}

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <MetricCard label="Active Valid Postings" value={dashboard.overview.active_postings} />
            <MetricCard label="Companies Represented" value={dashboard.overview.companies_represented} />
            <MetricCard label="Normalized Skills Seen" value={dashboard.overview.distinct_normalized_skills} />
            <MetricCard label="Pending Human Reviews" value={dashboard.overview.pending_reviews} />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-2">
              <div className="font-semibold text-white text-sm">Source Health & Freshness</div>
              <div>Total Configured Sources: {dashboard.source_health.total}</div>
              <div>Healthy Sources: {dashboard.source_health.healthy}</div>
              <div>Blocked / Degraded Sources: {dashboard.source_health.blocked_or_degraded}</div>
              <div>
                Last Successful Collection:{' '}
                {dashboard.overview.last_successful_collection?.slice(0, 19) || 'Never run'}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-200 space-y-2">
              <div className="font-semibold text-white text-sm">Data Hygiene Summary</div>
              <div>Duplicates Prevented: {dashboard.data_quality.duplicate_postings_prevented}</div>
              <div>Expired Postings Filtered: {dashboard.data_quality.expired_postings}</div>
              <div>Unmapped Skill Mentions: {dashboard.data_quality.unmapped_skill_mentions}</div>
              <div>Low-Confidence Extractions: {dashboard.data_quality.low_confidence_skill_extractions}</div>
            </div>
          </div>
        </div>
      )}

      {subTab === 'sources' && (
        <div className="space-y-5">
          <form
            onSubmit={handleCreateSource}
            className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-3 text-xs text-slate-200"
          >
            <div className="font-semibold text-white text-sm">Register Authorized Source</div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <input
                required
                placeholder="Source name (e.g., Acme Careers)"
                value={newSourceName}
                onChange={(e) => setNewSourceName(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
              <select
                value={newSourceAdapter}
                onChange={(e) => setNewSourceAdapter(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              >
                <option value="COMPANY_CAREER_PAGE">Company Career Page URL</option>
                <option value="AUTHORIZED_JOB_API">Authorized Job API (Adzuna)</option>
                <option value="PUBLIC_DATASET">Public Dataset (O*NET / ESCO)</option>
                <option value="PLACEMENT_DRIVE_SYNC">Placement Drive Repository</option>
              </select>
              <input
                placeholder="Endpoint URL (SSRF-validated)"
                value={newSourceUrl}
                onChange={(e) => setNewSourceUrl(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
            </div>
            <button
              type="submit"
              disabled={busy !== null}
              className="rounded-lg bg-cyan-600 hover:bg-cyan-500 px-4 py-1.5 font-semibold text-white"
            >
              Add Authorized Source
            </button>
          </form>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-3 text-xs">
            <h3 className="font-semibold text-white text-sm">Configured Source Adapters ({sources.length})</h3>
            {sources.map((s) => (
              <div
                key={s.id}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
              >
                <div className="space-y-1">
                  <div className="font-semibold text-white">
                    {s.name} <span className="text-slate-400">[{s.adapter_type}]</span>
                  </div>
                  <div className="text-slate-400">
                    Health: <strong className="text-slate-200">{s.health_status}</strong> | Last collected:{' '}
                    {s.last_collected_at?.slice(0, 19) || 'Never'}
                  </div>
                  {s.last_error && <div className="text-amber-300">{s.last_error}</div>}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleRunCollection(s.id)}
                    disabled={busy !== null || !s.is_enabled}
                    className="rounded bg-cyan-700 hover:bg-cyan-600 px-2.5 py-1 text-white disabled:opacity-40"
                  >
                    Run Source
                  </button>
                  <button
                    onClick={() => handleToggleSource(s)}
                    disabled={busy !== null}
                    className="rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200"
                  >
                    {s.is_enabled ? 'Disable' : 'Enable'}
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-2 text-xs text-slate-200">
            <h4 className="font-semibold text-white text-sm">Collection Job History</h4>
            {jobsHistory.length === 0 ? (
              <p className="text-slate-400">No collection jobs executed yet.</p>
            ) : (
              jobsHistory.slice(0, 8).map((j) => (
                <div key={j.id} className="rounded border border-slate-800 bg-slate-950/60 p-2.5">
                  <div className="font-semibold text-white">
                    {j.status} — Fetched {j.fetched_count} | New {j.new_postings_count} | Duplicates{' '}
                    {j.duplicate_skipped_count} | Errors {j.error_count}
                  </div>
                  {j.error_summary && <div className="text-amber-300 mt-0.5">{j.error_summary}</div>}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {subTab === 'postings' && (
        <div className="space-y-5">
          <form
            onSubmit={handleSubmitPosting}
            className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-3 text-xs text-slate-200"
          >
            <div className="font-semibold text-white text-sm flex items-center gap-2">
              <Upload className="w-4 h-4 text-cyan-300" />
              Ingest Real Job Description (Text, SSRF-Safe URL, or PDF/DOCX/TXT Upload)
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <input
                required
                placeholder="Job Title (e.g., Backend Engineer)"
                value={subTitle}
                onChange={(e) => setSubTitle(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
              <input
                required
                placeholder="Company Name"
                value={subCompany}
                onChange={(e) => setSubCompany(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
              <input
                placeholder="Location (optional)"
                value={subLocation}
                onChange={(e) => setSubLocation(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <input
                placeholder="Authorized Career URL (optional if text/file provided)"
                value={subUrl}
                onChange={(e) => setSubUrl(e.target.value)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
              />
              <input
                type="file"
                accept=".pdf,.docx,.txt"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-slate-300"
              />
            </div>
            <textarea
              rows={3}
              placeholder="Paste job description text (required skills, preferred skills, experience)..."
              value={subText}
              onChange={(e) => setSubText(e.target.value)}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-white"
            />
            <button
              type="submit"
              disabled={busy !== null}
              className="rounded-lg bg-cyan-600 hover:bg-cyan-500 px-4 py-1.5 font-semibold text-white"
            >
              Ingest & Extract Skills
            </button>
          </form>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 space-y-3 text-xs text-slate-200">
            <div className="flex flex-wrap items-center gap-2">
              <input
                placeholder="Filter company..."
                value={filterCompany}
                onChange={(e) => setFilterCompany(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <input
                placeholder="Filter role..."
                value={filterRole}
                onChange={(e) => setFilterRole(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <input
                placeholder="Filter location..."
                value={filterLocation}
                onChange={(e) => setFilterLocation(e.target.value)}
                className="rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-white"
              />
              <button
                onClick={() => void loadAll()}
                className="rounded bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-white"
              >
                Apply Filters
              </button>
            </div>

            {postings.length === 0 ? (
              <p className="text-slate-400">No valid job postings ingested yet.</p>
            ) : (
              <div className="space-y-2">
                {postings.map((p) => (
                  <div
                    key={p.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div>
                      <div className="font-semibold text-white text-sm">
                        {p.title} — <span className="text-cyan-300">{p.company_name}</span>
                      </div>
                      <div className="text-slate-400">
                        Role: {p.role_name} | Source: {p.source_type} | Exp: {p.experience_level} | Conf:{' '}
                        {Math.round(p.extraction_confidence * 100)}%
                      </div>
                    </div>
                    <button
                      onClick={() => void handleInspectPosting(p.id)}
                      className="rounded border border-cyan-500/40 bg-cyan-600/20 px-3 py-1 text-cyan-200 hover:bg-cyan-600/30"
                    >
                      Inspect Skills ({p.skills_count ?? 0})
                    </button>
                  </div>
                ))}
              </div>
            )}

            {selectedPostingId && (
              <div className="mt-4 rounded-xl border border-cyan-500/40 bg-slate-950 p-4 space-y-2">
                <div className="font-semibold text-white">
                  Extracted Skill Evidence ({selectedPostingReqs.length})
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  {selectedPostingReqs.map((r) => (
                    <div key={r.id} className="rounded border border-slate-800 bg-slate-900 p-2.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-white">{r.canonical_name}</span>
                        <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[11px] text-cyan-300">
                          {r.requirement_type}
                        </span>
                      </div>
                      <div className="text-slate-400 text-[11px] mt-1">
                        Orig: {r.original_text} | Method: {r.extraction_method} | Prof:{' '}
                        {r.explicit_proficiency || 'Unstated'} | Status: {r.review_status}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {dashboard && subTab === 'demand' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 text-xs text-slate-200 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold text-white text-base">Top Demanded Normalized Skills</h3>
              <span className="text-slate-400">
                Sample Size N={dashboard.demand.postings_analyzed} distinct postings
              </span>
            </div>
            <p className="text-amber-300">{dashboard.demand.disclosure_note}</p>
            {dashboard.demand.skills.length === 0 ? (
              <p className="text-slate-400">No skill demand observations available yet.</p>
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={dashboard.demand.skills.slice(0, 12)}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="skill_name" stroke="#94a3b8" fontSize={11} />
                    <YAxis stroke="#94a3b8" fontSize={11} />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                    />
                    <Bar dataKey="mandatory_count" name="Mandatory Postings" fill="#06b6d4" />
                    <Bar dataKey="preferred_count" name="Preferred Postings" fill="#6366f1" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
        </div>
      )}

      {dashboard && subTab === 'trends' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 text-xs text-slate-200 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-white text-base">
              Emerging & Declining Skill Trends ({dashboard.trends.window_days}-Day Window)
            </h3>
            <span className="px-2 py-0.5 rounded bg-slate-800 font-semibold text-amber-300">
              {dashboard.trends.status}
            </span>
          </div>
          <p className="text-slate-300">{dashboard.trends.message}</p>
          {dashboard.trends.trends.length > 0 && (
            <div className="space-y-2">
              {dashboard.trends.trends.map((t) => (
                <div
                  key={t.skill_name}
                  className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
                >
                  <div>
                    <div className="font-semibold text-white">{t.skill_name}</div>
                    <div className="text-slate-400">{t.rationale}</div>
                  </div>
                  <span className="px-2 py-0.5 rounded border border-slate-700 bg-slate-900 text-cyan-300 font-semibold">
                    {t.trend_status} ({t.pct_point_change >= 0 ? '+' : ''}
                    {t.pct_point_change}%)
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === 'roles' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 space-y-3 text-xs text-slate-200">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold text-white text-base">
                Versioned Role Requirement Profiles ({roleProfiles.length})
              </h3>
              <button
                onClick={handleRefreshLearningRecs}
                disabled={busy !== null}
                className="flex items-center gap-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 px-3 py-1.5 font-semibold text-white"
              >
                <BookOpen className="w-3.5 h-3.5" />
                Generate Learning Path Recommendations
              </button>
            </div>
            {roleProfiles.length === 0 ? (
              <p className="text-slate-400">No role profiles generated yet. Run collection or submit a JD.</p>
            ) : (
              roleProfiles.map((rp) => (
                <div
                  key={rp.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-semibold text-white text-sm">{rp.role_name}</span>
                      <span className="ml-2 text-slate-400">
                        v{rp.current_version} | Sample: {rp.sample_size} posting(s) across {rp.companies_count}{' '}
                        company/companies
                      </span>
                    </div>
                    {rp.is_approved_for_gap_agent ? (
                      <span className="flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Synced to Skill Gap Agent
                      </span>
                    ) : (
                      <button
                        onClick={() => handleApproveRole(rp.id)}
                        disabled={busy !== null}
                        className="rounded bg-emerald-600 hover:bg-emerald-500 px-3 py-1 font-semibold text-white"
                      >
                        Approve & Sync to Skill Gap Agent
                      </button>
                    )}
                  </div>
                  <div className="text-slate-300">
                    <strong>Required:</strong>{' '}
                    {rp.required_skills.map((s) => `${s.skill_name} (${s.demand_pct}%)`).join(', ') || 'None'}
                  </div>
                  <div className="text-slate-400">
                    <strong>Preferred:</strong>{' '}
                    {rp.preferred_skills.map((s) => `${s.skill_name} (${s.demand_pct}%)`).join(', ') || 'None'}
                  </div>
                  <div className="text-amber-300 text-[11px]">{rp.limitations}</div>
                </div>
              ))
            )}
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 space-y-3 text-xs text-slate-200">
            <h4 className="font-semibold text-white text-sm">
              Demand-Driven Learning Path Recommendations ({learningRecs.length})
            </h4>
            {learningRecs.length === 0 ? (
              <p className="text-slate-400">Click "Generate Learning Path Recommendations" to evaluate impact.</p>
            ) : (
              learningRecs.map((lr) => (
                <div
                  key={lr.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="space-y-1 max-w-2xl">
                    <div className="font-semibold text-white">
                      {lr.skill_name} ({lr.role_name}) — {lr.trend_status}
                    </div>
                    <div className="text-slate-300">{lr.rationale}</div>
                    <div className="text-slate-400">
                      Affected target students: {lr.affected_students_count} | Verified resources:{' '}
                      {lr.verified_resources.length}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-slate-300">{lr.status}</span>
                    {lr.status === 'PENDING_REVIEW' && (
                      <>
                        <button
                          onClick={() => handleReviewLearningRec(lr.id, 'APPROVED')}
                          disabled={busy !== null}
                          className="rounded bg-emerald-600/20 border border-emerald-500/40 px-2.5 py-1 text-emerald-200"
                        >
                          Approve
                        </button>
                        <button
                          onClick={() => handleReviewLearningRec(lr.id, 'DISMISSED')}
                          disabled={busy !== null}
                          className="rounded bg-slate-800 border border-slate-700 px-2.5 py-1 text-slate-300"
                        >
                          Dismiss
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {subTab === 'reviews' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-5 space-y-3 text-xs text-slate-200">
          <h3 className="font-semibold text-white text-base">
            Unknown & Low-Confidence Skill Mapping Review Queue ({reviews.length})
          </h3>
          {reviews.length === 0 ? (
            <p className="text-slate-400">No skill review items in queue.</p>
          ) : (
            reviews.map((rv) => (
              <div
                key={rv.id}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3"
              >
                <div className="space-y-1 max-w-2xl">
                  <div className="font-semibold text-white">
                    "{rv.proposed_term}" <span className="text-amber-300">[{rv.reason}]</span> —{' '}
                    {rv.company_name} ({rv.posting_title})
                  </div>
                  <div className="text-slate-400">Evidence: {rv.evidence_snippet}</div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-300">{rv.status}</span>
                  {rv.status === 'PENDING' && (
                    <>
                      <button
                        onClick={() => handleResolveReview(rv.id, true)}
                        disabled={busy !== null}
                        className="rounded bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-white font-semibold"
                      >
                        Approve & Map
                      </button>
                      <button
                        onClick={() => handleResolveReview(rv.id, false)}
                        disabled={busy !== null}
                        className="rounded bg-slate-800 hover:bg-slate-700 px-2.5 py-1 text-slate-200"
                      >
                        Reject
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
};

const MetricCard: React.FC<{ label: string; value: number | string }> = ({ label, value }) => (
  <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
    <div className="text-xs text-slate-400">{label}</div>
    <div className="mt-1 text-2xl font-bold text-white">{value}</div>
  </div>
);
