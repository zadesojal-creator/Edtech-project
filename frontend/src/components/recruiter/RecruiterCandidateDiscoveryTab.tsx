import { useEffect, useState } from 'react';
import { Bookmark, Eye, GitCompare, Search, ShieldCheck } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { ManagedDriveItem } from '../../types/placement';
import type {
  CandidateComparisonResult,
  DiscoveredCandidate,
  RecruiterCandidateDetail,
} from '../../types/recruiter';
import { RecruiterCandidateProfileModal } from './RecruiterCandidateProfileModal';

export function RecruiterCandidateDiscoveryTab() {
  const [candidates, setCandidates] = useState<DiscoveredCandidate[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);

  const [skillsCatalog, setSkillsCatalog] = useState<Array<{ id: string; canonical_name: string }>>([]);
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [savedSearches, setSavedSearches] = useState<Array<{ id: string; name: string; filters_json: Record<string, unknown> }>>([]);

  // Filters
  const [q, setQ] = useState('');
  const [batch, setBatch] = useState('');
  const [branch, setBranch] = useState('');
  const [minCgpa, setMinCgpa] = useState('');
  const [selectedSkillId, setSelectedSkillId] = useState('');
  const [verifiedGithub, setVerifiedGithub] = useState(false);
  const [verifiedCoding, setVerifiedCoding] = useState(false);
  const [hasProjects, setHasProjects] = useState(false);
  const [hasAssessments, setHasAssessments] = useState(false);
  const [selectedDriveId, setSelectedDriveId] = useState('');
  const [eligibilityFilter, setEligibilityFilter] = useState('');

  const [selectedCompareIds, setSelectedCompareIds] = useState<string[]>([]);
  const [comparison, setComparison] = useState<CandidateComparisonResult | null>(null);
  const [profileDetail, setProfileDetail] = useState<RecruiterCandidateDetail | null>(null);
  const [saveName, setSaveName] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadMetadata() {
    try {
      const [skRes, drvRes, ssRes] = await Promise.all([
        apiRequest<{ skills: Array<{ id: string; canonical_name: string }> }>('/api/recruiter/skills-catalog'),
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/recruiter/drives'),
        apiRequest<{ saved_searches: Array<{ id: string; name: string; filters_json: Record<string, unknown> }> }>(
          '/api/recruiter/saved-searches'
        ),
      ]);
      setSkillsCatalog(skRes.skills || []);
      setDrives(drvRes.drives || []);
      setSavedSearches(ssRes.saved_searches || []);
      if (drvRes.drives?.length && !selectedDriveId) {
        setSelectedDriveId(drvRes.drives[0].id);
      }
    } catch {
      // handled gracefully
    }
  }

  async function runSearch(targetPage = 1) {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      qs.set('page', String(targetPage));
      qs.set('page_size', '8');
      if (q.trim()) qs.set('q', q.trim());
      if (batch.trim()) qs.set('batch', batch.trim());
      if (branch.trim()) qs.set('branch', branch.trim());
      if (minCgpa.trim()) qs.set('min_cgpa', minCgpa.trim());
      if (selectedSkillId) qs.set('skill_ids', selectedSkillId);
      if (verifiedGithub) qs.set('verified_github', 'true');
      if (verifiedCoding) qs.set('verified_coding', 'true');
      if (hasProjects) qs.set('has_projects', 'true');
      if (hasAssessments) qs.set('has_assessments', 'true');
      if (selectedDriveId) qs.set('drive_id', selectedDriveId);
      if (eligibilityFilter) qs.set('eligibility_status', eligibilityFilter);

      const res = await apiRequest<{
        candidates: DiscoveredCandidate[];
        total: number;
        page: number;
        total_pages: number;
      }>(`/api/recruiter/candidates?${qs.toString()}`);
      setCandidates(res.candidates || []);
      setTotal(res.total || 0);
      setPage(res.page || 1);
      setTotalPages(res.total_pages || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to search candidates.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadMetadata();
    runSearch(1);
  }, []);

  async function openProfile(studentId: string) {
    setError(null);
    try {
      const qs = selectedDriveId ? `?drive_id=${selectedDriveId}` : '';
      const res = await apiRequest<RecruiterCandidateDetail>(`/api/recruiter/candidates/${studentId}${qs}`);
      setProfileDetail(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load candidate profile.');
    }
  }

  async function runCompare() {
    if (!selectedDriveId || selectedCompareIds.length < 2) {
      setError('Select a placement drive and at least 2 candidates to compare.');
      return;
    }
    setError(null);
    try {
      const res = await apiRequest<CandidateComparisonResult>('/api/recruiter/candidates/compare', {
        method: 'POST',
        body: JSON.stringify({
          drive_id: selectedDriveId,
          student_ids: selectedCompareIds,
        }),
      });
      setComparison(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Candidate comparison failed.');
    }
  }

  async function handleSaveSearch() {
    if (!saveName.trim()) return;
    try {
      await apiRequest('/api/recruiter/saved-searches', {
        method: 'POST',
        body: JSON.stringify({
          name: saveName.trim(),
          filters_json: { q, batch, branch, minCgpa, selectedSkillId, verifiedGithub, verifiedCoding },
        }),
      });
      setSaveName('');
      await loadMetadata();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save search.');
    }
  }

  return (
    <div className="space-y-5">
      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
          {error}
        </div>
      )}

      {/* Search & Taxonomy Filters */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-bold text-slate-900 text-sm">
            Candidate Discovery & Normalized Skill Search ({total} found)
          </h2>
          <div className="flex items-center gap-2">
            <input
              placeholder="Save search name..."
              value={saveName}
              onChange={(e) => setSaveName(e.target.value)}
              className="px-2.5 py-1.5 rounded-xl border border-slate-300"
            />
            <button
              onClick={handleSaveSearch}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 font-semibold text-slate-700"
            >
              <Bookmark className="w-3.5 h-3.5" /> Save Filter
            </button>
          </div>
        </div>

        <div className="grid sm:grid-cols-3 lg:grid-cols-7 gap-2.5">
          <input
            placeholder="Name search..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <input
            placeholder="Branch (e.g. CSE)"
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <input
            placeholder="Batch (e.g. 2026)"
            value={batch}
            onChange={(e) => setBatch(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <input
            placeholder="Min CGPA (e.g. 7.5)"
            value={minCgpa}
            onChange={(e) => setMinCgpa(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <select
            value={selectedSkillId}
            onChange={(e) => setSelectedSkillId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">Any Normalized Skill</option>
            {skillsCatalog.map((s) => (
              <option key={s.id} value={s.id}>{s.canonical_name}</option>
            ))}
          </select>
          <select
            value={selectedDriveId}
            onChange={(e) => setSelectedDriveId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">All Candidates (No Drive Context)</option>
            {drives.map((d) => (
              <option key={d.id} value={d.id}>{d.company_name} — {d.role_title}</option>
            ))}
          </select>
          <select
            value={eligibilityFilter}
            onChange={(e) => setEligibilityFilter(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">Any Eligibility</option>
            <option value="ELIGIBLE">ELIGIBLE</option>
            <option value="CONDITIONALLY_ELIGIBLE">CONDITIONALLY_ELIGIBLE</option>
            <option value="PENDING_REVIEW">PENDING_REVIEW</option>
            <option value="INSUFFICIENT_DATA">INSUFFICIENT_DATA</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex flex-wrap gap-3 text-slate-700">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={verifiedGithub} onChange={(e) => setVerifiedGithub(e.target.checked)} />
              Verified GitHub
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={verifiedCoding} onChange={(e) => setVerifiedCoding(e.target.checked)} />
              Verified Coding Profile
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={hasProjects} onChange={(e) => setHasProjects(e.target.checked)} />
              Has Projects
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={hasAssessments} onChange={(e) => setHasAssessments(e.target.checked)} />
              Completed Assessments
            </label>
          </div>
          <div className="flex gap-2">
            {selectedCompareIds.length >= 2 && (
              <button
                onClick={runCompare}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white font-semibold"
              >
                <GitCompare className="w-4 h-4" /> Compare ({selectedCompareIds.length})
              </button>
            )}
            <button
              onClick={() => runSearch(1)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold"
            >
              <Search className="w-4 h-4" /> Apply Filters
            </button>
          </div>
        </div>

        {savedSearches.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-100">
            <span className="text-[11px] text-slate-400">Saved:</span>
            {savedSearches.map((ss) => (
              <button
                key={ss.id}
                onClick={() => {
                  const f = ss.filters_json;
                  setQ(String(f.q || ''));
                  setBatch(String(f.batch || ''));
                  setMinCgpa(String(f.minCgpa || ''));
                  setSelectedSkillId(String(f.selectedSkillId || ''));
                  setVerifiedGithub(Boolean(f.verifiedGithub));
                  setVerifiedCoding(Boolean(f.verifiedCoding));
                }}
                className="px-2 py-0.5 rounded bg-slate-100 hover:bg-indigo-50 text-slate-700 text-[11px] font-medium"
              >
                {ss.name}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Candidate Results */}
      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-xs text-slate-500">
          Searching candidate records...
        </div>
      ) : candidates.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-xs text-slate-500">
          No students match the selected discovery filters.
        </div>
      ) : (
        <div className="grid md:grid-cols-2 gap-4">
          {candidates.map((c) => {
            const checked = selectedCompareIds.includes(c.student_id);
            return (
              <div key={c.student_id} className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2.5 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-bold text-slate-900 text-sm">{c.full_name}</p>
                    <p className="text-slate-500">
                      {c.department || 'Branch N/A'} • Batch {c.graduation_year || 'N/A'} • CGPA:{' '}
                      <strong>{c.cgpa ?? 'Unavailable'}</strong>
                    </p>
                  </div>
                  <label className="inline-flex items-center gap-1 text-[11px] text-slate-600 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        setSelectedCompareIds((prev) =>
                          e.target.checked ? [...prev, c.student_id] : prev.filter((id) => id !== c.student_id)
                        );
                      }}
                    />
                    Compare
                  </label>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {c.drive_eligibility_status && (
                    <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 font-semibold">
                      Eligibility: {c.drive_eligibility_status}
                    </span>
                  )}
                  {c.verified_platforms.map((vp) => (
                    <span key={vp} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold uppercase">
                      <ShieldCheck className="w-3 h-3" /> {vp}
                    </span>
                  ))}
                  {c.top_skills.slice(0, 4).map((sk) => (
                    <span key={sk.skill_id} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                      {sk.skill} ({sk.proficiency})
                    </span>
                  ))}
                </div>

                <div className="flex items-center justify-between pt-1 border-t border-slate-100">
                  <span className="text-slate-500">
                    Projects: {c.projects_count} • Assessments: {c.completed_assessments_count}
                  </span>
                  <button
                    onClick={() => openProfile(c.student_id)}
                    className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-slate-900 text-white font-semibold"
                  >
                    <Eye className="w-3.5 h-3.5" /> Inspect Profile
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex justify-center gap-2 text-xs">
          <button
            disabled={page <= 1}
            onClick={() => runSearch(page - 1)}
            className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white disabled:opacity-40"
          >
            Prev
          </button>
          <span className="px-3 py-1.5 text-slate-600">
            Page {page} of {totalPages}
          </span>
          <button
            disabled={page >= totalPages}
            onClick={() => runSearch(page + 1)}
            className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}

      {/* Candidate Comparison Matrix */}
      {comparison && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3 text-xs">
          <div className="flex items-start justify-between">
            <div>
              <h3 className="font-bold text-slate-900 text-sm">
                Explainable Candidate Comparison: {comparison.company_name} — {comparison.role_title}
              </h3>
              <p className="text-[11px] text-slate-500 mt-0.5">{comparison.formula}</p>
            </div>
            <button onClick={() => setComparison(null)} className="text-slate-500 font-semibold">
              Close
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3">Candidate</th>
                  <th className="py-2 pr-3">Eligibility</th>
                  <th className="py-2 pr-3">Req. Skills</th>
                  <th className="py-2 pr-3">Verified Evidence</th>
                  <th className="py-2 pr-3">Assessments</th>
                  <th className="py-2 pr-3">Evidence Cov.</th>
                  <th className="py-2">Weighted Index (Advisory)</th>
                </tr>
              </thead>
              <tbody>
                {comparison.candidates.map((cand) => (
                  <tr key={cand.student_id} className="border-b border-slate-100">
                    <td className="py-2 pr-3 font-bold text-slate-900">{cand.full_name}</td>
                    <td className="py-2 pr-3">{cand.eligibility_status}</td>
                    <td className="py-2 pr-3">
                      {cand.dimensions.required_skill_coverage.value !== null
                        ? `${cand.dimensions.required_skill_coverage.value}%`
                        : 'Missing / N/A'}
                    </td>
                    <td className="py-2 pr-3">
                      {cand.dimensions.verified_evidence.value !== null
                        ? `${cand.dimensions.verified_evidence.value}`
                        : 'Unavailable'}
                    </td>
                    <td className="py-2 pr-3">
                      {cand.dimensions.assessment_performance.value !== null
                        ? `${cand.dimensions.assessment_performance.value}%`
                        : 'Unavailable'}
                    </td>
                    <td className="py-2 pr-3">{cand.evidence_coverage_pct}%</td>
                    <td className="py-2 font-bold text-indigo-700">
                      {cand.weighted_comparison_index !== null ? `${cand.weighted_comparison_index}` : 'Insufficient Data'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {profileDetail && (
        <RecruiterCandidateProfileModal detail={profileDetail} onClose={() => setProfileDetail(null)} />
      )}
    </div>
  );
}
