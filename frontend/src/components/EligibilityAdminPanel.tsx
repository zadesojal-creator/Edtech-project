import { useCallback, useEffect, useState } from 'react';
import { Briefcase, Download, Play, Plus, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiRequest } from '../api/client';
import type { EligibilityReport, PlacementDriveItem } from '../types/eligibility';

interface AppealRow {
  id: string;
  evaluation_id: string;
  student_name: string;
  reason: string;
  status: string;
  decision_reason: string | null;
}

export function EligibilityAdminPanel() {
  const [drives, setDrives] = useState<PlacementDriveItem[]>([]);
  const [selectedDriveId, setSelectedDriveId] = useState<string>('');
  const [candidates, setCandidates] = useState<EligibilityReport[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [appeals, setAppeals] = useState<AppealRow[]>([]);

  // Filters
  const [statusFilter, setStatusFilter] = useState('');
  const [branchFilter, setBranchFilter] = useState('');
  const [minCgpaFilter, setMinCgpaFilter] = useState('');

  // Create Drive form
  const [showCreate, setShowCreate] = useState(false);
  const [title, setTitle] = useState('');
  const [company, setCompany] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [minCgpa, setMinCgpa] = useState('7.0');
  const [maxBacklogs, setMaxBacklogs] = useState('0');
  const [branches, setBranches] = useState('Computer Science & Engineering, CSE');
  const [gradYear, setGradYear] = useState(() => String(new Date().getFullYear()));
  const [reqSkills, setReqSkills] = useState('Python, SQL');
  const [minCoding, setMinCoding] = useState('');
  const [previewMsg, setPreviewMsg] = useState<string | null>(null);

  // Override / Appeal Modal state
  const [overrideTarget, setOverrideTarget] = useState<EligibilityReport | null>(null);
  const [overrideStatus, setOverrideStatus] = useState('ELIGIBLE');
  const [overrideReason, setOverrideReason] = useState('');

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadSummary = useCallback(
    async (driveId: string) => {
      if (!driveId) return;
      const qs = new URLSearchParams();
      if (statusFilter) qs.set('status', statusFilter);
      if (branchFilter.trim()) qs.set('branch', branchFilter.trim());
      if (minCgpaFilter.trim()) qs.set('min_cgpa', minCgpaFilter.trim());
      const res = await apiRequest<{
        counts: Record<string, number>;
        candidates: EligibilityReport[];
        appeals: AppealRow[];
      }>(`/api/eligibility/drives/${driveId}/summary?${qs.toString()}`);
      setCounts(res.counts || {});
      setCandidates(res.candidates || []);
      setAppeals(res.appeals || []);
    },
    [statusFilter, branchFilter, minCgpaFilter]
  );

  const loadDrives = useCallback(async () => {
    setError(null);
    try {
      const res = await apiRequest<{ drives: PlacementDriveItem[] }>('/api/eligibility/drives');
      setDrives(res.drives || []);
      const targetId = selectedDriveId || res.drives?.[0]?.id || '';
      if (targetId) {
        setSelectedDriveId(targetId);
        await loadSummary(targetId);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load placement drives');
    }
  }, [selectedDriveId, loadSummary]);

  useEffect(() => {
    loadDrives();
  }, [loadDrives]);

  function buildRulesFromForm() {
    const rules: Array<Record<string, unknown>> = [];
    if (minCgpa.trim()) {
      rules.push({
        field_key: 'cgpa',
        operator: 'GREATER_THAN_OR_EQUAL',
        target_value: Number(minCgpa),
        is_mandatory: true,
      });
    }
    if (maxBacklogs.trim()) {
      rules.push({
        field_key: 'active_backlogs',
        operator: 'LESS_THAN_OR_EQUAL',
        target_value: Number(maxBacklogs),
        is_mandatory: true,
      });
    }
    if (branches.trim()) {
      rules.push({
        field_key: 'branch',
        operator: 'IN',
        target_value: branches.split(',').map((s) => s.trim()).filter(Boolean),
        is_mandatory: true,
      });
    }
    if (gradYear.trim()) {
      rules.push({
        field_key: 'graduation_year',
        operator: 'EQUALS',
        target_value: Number(gradYear),
        is_mandatory: true,
      });
    }
    if (reqSkills.trim()) {
      rules.push({
        field_key: 'required_skills',
        operator: 'IN',
        target_value: reqSkills.split(',').map((s) => s.trim()).filter(Boolean),
        is_mandatory: true,
      });
    }
    if (minCoding.trim()) {
      rules.push({
        field_key: 'coding_score',
        operator: 'GREATER_THAN_OR_EQUAL',
        target_value: Number(minCoding),
        is_mandatory: true,
      });
    }
    return rules;
  }

  async function handlePreviewRules() {
    setError(null);
    try {
      const res = await apiRequest<{ total_students_scanned: number; projected_counts: Record<string, number> }>(
        '/api/eligibility/drives/preview',
        { method: 'POST', body: JSON.stringify({ rules: buildRulesFromForm() }) }
      );
      setPreviewMsg(
        `Preview across ${res.total_students_scanned} students: ${res.projected_counts.ELIGIBLE} Eligible, ${res.projected_counts.NOT_ELIGIBLE} Not Eligible, ${res.projected_counts.INSUFFICIENT_DATA} Insufficient Data.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Preview failed');
    }
  }

  async function handleCreateDrive(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ drive: PlacementDriveItem }>('/api/eligibility/drives', {
        method: 'POST',
        body: JSON.stringify({
          title: title || `${company} ${roleTitle} Drive`,
          company_name: company,
          role_title: roleTitle,
          rules: buildRulesFromForm(),
          activate_immediately: true,
        }),
      });
      setNotice(`Created and activated placement drive for ${res.drive.company_name}.`);
      setShowCreate(false);
      setSelectedDriveId(res.drive.id);
      await loadDrives();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create drive');
    }
  }

  async function handleEvaluateCohort() {
    if (!selectedDriveId) return;
    setError(null);
    try {
      const res = await apiRequest<{ evaluated_count: number }>(
        `/api/eligibility/drives/${selectedDriveId}/evaluate-cohort`,
        { method: 'POST' }
      );
      setNotice(`Evaluated ${res.evaluated_count} student(s) against active drive rules.`);
      await loadSummary(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cohort evaluation failed');
    }
  }

  async function handleSaveOverride(e: React.FormEvent) {
    e.preventDefault();
    if (!overrideTarget) return;
    setError(null);
    try {
      await apiRequest(`/api/eligibility/evaluations/${overrideTarget.evaluation_id}/override`, {
        method: 'POST',
        body: JSON.stringify({
          new_status: overrideStatus,
          reason: overrideReason,
        }),
      });
      setNotice(`Recorded non-destructive override -> ${overrideStatus} for ${overrideTarget.student_name}.`);
      setOverrideTarget(null);
      setOverrideReason('');
      await loadSummary(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Override failed');
    }
  }

  async function handleReviewAppeal(appealId: string, decision: 'APPROVED' | 'REJECTED') {
    setError(null);
    try {
      await apiRequest(`/api/eligibility/appeals/${appealId}/review`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          decision_reason: decision === 'APPROVED' ? 'Verified supporting documents' : 'Criteria unmet',
          override_status: decision === 'APPROVED' ? 'ELIGIBLE' : null,
        }),
      });
      setNotice(`Appeal ${decision.toLowerCase()}.`);
      await loadSummary(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Appeal review failed');
    }
  }

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <Briefcase className="w-4 h-4 text-indigo-600" />
            Configurable Placement Drives & Eligibility Control
          </h2>
          <p className="text-xs text-slate-500">
            Configure drive-specific criteria, preview rule impact, run cohort checks, manage appeals & non-destructive overrides.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => setShowCreate((v) => !v)}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
          >
            <Plus className="w-3.5 h-3.5" />
            New Drive Rules
          </button>
          {selectedDriveId && (
            <>
              <button
                onClick={handleEvaluateCohort}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-semibold"
              >
                <Play className="w-3.5 h-3.5" />
                Evaluate Cohort
              </button>
              <a
                href={`/api/eligibility/drives/${selectedDriveId}/export.csv`}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700"
              >
                <Download className="w-3.5 h-3.5" />
                Export CSV
              </a>
            </>
          )}
          <button
            onClick={loadDrives}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs">{notice}</div>}

      {showCreate && (
        <form onSubmit={handleCreateDrive} className="bg-white rounded-2xl border border-indigo-200 p-4 space-y-3 text-xs">
          <p className="font-bold text-slate-900">Configure Placement Drive & Eligibility Rules</p>
          <div className="grid sm:grid-cols-3 gap-3">
            <input value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Company Name" required className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={roleTitle} onChange={(e) => setRoleTitle(e.target.value)} placeholder="Role Title" required className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Drive Title (optional)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={minCgpa} onChange={(e) => setMinCgpa(e.target.value)} placeholder="Min CGPA (e.g. 7.0)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={maxBacklogs} onChange={(e) => setMaxBacklogs(e.target.value)} placeholder="Max Active Backlogs (e.g. 0)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={gradYear} onChange={(e) => setGradYear(e.target.value)} placeholder="Graduation Year (e.g. 2026)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={branches} onChange={(e) => setBranches(e.target.value)} placeholder="Eligible Branches (comma separated)" className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-2" />
            <input value={minCoding} onChange={(e) => setMinCoding(e.target.value)} placeholder="Min Coding Score (/100, optional)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={reqSkills} onChange={(e) => setReqSkills(e.target.value)} placeholder="Required Skills (comma separated)" className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-3" />
          </div>
          {previewMsg && <p className="p-2 rounded-lg bg-indigo-50 text-indigo-800 font-semibold">{previewMsg}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={handlePreviewRules} className="px-3 py-1.5 rounded-xl border border-indigo-300 text-indigo-700 font-semibold">
              Preview Rule Impact
            </button>
            <button type="submit" className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold">
              Create & Activate Rules
            </button>
          </div>
        </form>
      )}

      {drives.length > 0 && (
        <div className="flex flex-wrap gap-2 items-center text-xs">
          <select
            value={selectedDriveId}
            onChange={(e) => {
              setSelectedDriveId(e.target.value);
              loadSummary(e.target.value);
            }}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white font-semibold"
          >
            {drives.map((d) => (
              <option key={d.id} value={d.id}>
                {d.company_name} — {d.role_title} (v{d.active_version}, {d.drive_status})
              </option>
            ))}
          </select>
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-300 bg-white">
            <option value="">All Statuses</option>
            <option value="ELIGIBLE">ELIGIBLE</option>
            <option value="NOT_ELIGIBLE">NOT_ELIGIBLE</option>
            <option value="INSUFFICIENT_DATA">INSUFFICIENT_DATA</option>
            <option value="PENDING_REVIEW">PENDING_REVIEW</option>
            <option value="CONDITIONALLY_ELIGIBLE">CONDITIONALLY_ELIGIBLE</option>
          </select>
          <input value={branchFilter} onChange={(e) => setBranchFilter(e.target.value)} placeholder="Filter branch..." className="px-3 py-2 rounded-xl border border-slate-300" />
          <input value={minCgpaFilter} onChange={(e) => setMinCgpaFilter(e.target.value)} placeholder="Min CGPA..." className="w-28 px-3 py-2 rounded-xl border border-slate-300" />
        </div>
      )}

      {selectedDriveId && (
        <>
          <div className="grid grid-cols-3 lg:grid-cols-6 gap-2 text-xs">
            {Object.entries(counts).map(([k, v]) => (
              <div key={k} className="bg-white rounded-xl border border-slate-200 p-3">
                <p className="text-[11px] text-slate-500">{k.replace(/_/g, ' ')}</p>
                <p className="text-xl font-bold text-slate-900 mt-0.5">{v}</p>
              </div>
            ))}
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3">Student</th>
                  <th className="py-2 pr-3">Branch / Year</th>
                  <th className="py-2 pr-3">CGPA</th>
                  <th className="py-2 pr-3">Effective Status</th>
                  <th className="py-2 pr-3">Breakdown</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {candidates.map((c) => (
                  <tr key={c.evaluation_id}>
                    <td className="py-2 pr-3 font-semibold text-slate-800">{c.student_name}</td>
                    <td className="py-2 pr-3 text-slate-600">
                      {c.department || 'N/A'} • {c.graduation_year || 'N/A'}
                    </td>
                    <td className="py-2 pr-3">{c.cgpa ?? 'Missing'}</td>
                    <td className="py-2 pr-3 font-bold text-indigo-700">
                      {c.effective_status}
                      {c.has_admin_override && <span className="ml-1 text-[10px] text-amber-700">(Override)</span>}
                    </td>
                    <td className="py-2 pr-3 text-slate-500">
                      Pass {c.counts.passed} • Fail {c.counts.failed} • Missing {c.counts.missing}
                    </td>
                    <td className="py-2">
                      <button
                        onClick={() => setOverrideTarget(c)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 font-semibold text-slate-700"
                      >
                        <ShieldCheck className="w-3.5 h-3.5" />
                        Override
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {appeals.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2 text-xs">
              <p className="font-bold text-slate-900">Student Appeals Queue</p>
              {appeals.map((ap) => (
                <div key={ap.id} className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-bold text-slate-800">{ap.student_name}</span> ({ap.status}): {ap.reason}
                  </div>
                  {ap.status === 'PENDING' && (
                    <div className="flex gap-2">
                      <button onClick={() => handleReviewAppeal(ap.id, 'APPROVED')} className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-semibold">
                        Approve + Eligible
                      </button>
                      <button onClick={() => handleReviewAppeal(ap.id, 'REJECTED')} className="px-3 py-1 rounded-lg bg-rose-600 text-white font-semibold">
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {overrideTarget && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form onSubmit={handleSaveOverride} className="bg-white rounded-2xl max-w-md w-full p-5 space-y-3 text-xs">
            <h3 className="font-bold text-slate-900 text-sm">
              Non-Destructive Eligibility Override: {overrideTarget.student_name}
            </h3>
            <p className="text-slate-500">Original deterministic status ({overrideTarget.original_status}) stays preserved in audit history.</p>
            <select value={overrideStatus} onChange={(e) => setOverrideStatus(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300">
              <option value="ELIGIBLE">ELIGIBLE</option>
              <option value="CONDITIONALLY_ELIGIBLE">CONDITIONALLY_ELIGIBLE</option>
              <option value="NOT_ELIGIBLE">NOT_ELIGIBLE</option>
              <option value="PENDING_REVIEW">PENDING_REVIEW</option>
            </select>
            <textarea
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Mandatory audit justification..."
              required
              rows={3}
              className="w-full p-2.5 rounded-xl border border-slate-300"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setOverrideTarget(null)} className="px-3 py-1.5 rounded-xl border border-slate-300">
                Cancel
              </button>
              <button type="submit" className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold">
                Save Override
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
