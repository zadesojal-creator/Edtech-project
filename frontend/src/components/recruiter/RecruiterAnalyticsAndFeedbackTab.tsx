import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ClipboardCheck, RefreshCw } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { ManagedDriveItem } from '../../types/placement';
import type { RecruiterAnalyticsData, RecruiterFeedbackRecord } from '../../types/recruiter';

export function RecruiterAnalyticsTab() {
  const [data, setData] = useState<RecruiterAnalyticsData | null>(null);
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [driveId, setDriveId] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function loadAnalytics(selectedDrive = driveId) {
    setError(null);
    try {
      const qs = selectedDrive ? `?drive_id=${selectedDrive}` : '';
      const [anRes, dRes] = await Promise.all([
        apiRequest<RecruiterAnalyticsData>(`/api/recruiter/analytics${qs}`),
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/recruiter/drives'),
      ]);
      setData(anRes);
      setDrives(dRes.drives || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load analytics.');
    }
  }

  useEffect(() => {
    loadAnalytics();
  }, []);

  return (
    <div className="space-y-5 text-xs">
      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-bold text-slate-900 text-sm">Company Recruitment Analytics (DB-Derived)</h2>
          <p className="text-slate-500">
            Sample Size: {data?.sample_size.drives ?? 0} drives • {data?.sample_size.applications ?? 0} applications •{' '}
            {data?.sample_size.completed_assessments ?? 0} completed assessments
          </p>
        </div>
        <div className="flex gap-2">
          <select
            value={driveId}
            onChange={(e) => {
              setDriveId(e.target.value);
              loadAnalytics(e.target.value);
            }}
            className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">All Company Drives</option>
            {drives.map((d) => (
              <option key={d.id} value={d.id}>{d.company_name} — {d.role_title}</option>
            ))}
          </select>
          <button
            onClick={() => loadAnalytics()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 font-semibold"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>
      </div>

      {data?.small_dataset_notice && (
        <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 font-medium">
          {data.small_dataset_notice}
        </div>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              { label: 'Shortlist Conversion', val: data.conversions.shortlist_rate_pct !== null ? `${data.conversions.shortlist_rate_pct}%` : 'N/A' },
              { label: 'Interview Conversion', val: data.conversions.interview_rate_pct !== null ? `${data.conversions.interview_rate_pct}%` : 'N/A' },
              { label: 'Offer Rate', val: data.conversions.offer_rate_pct !== null ? `${data.conversions.offer_rate_pct}%` : 'N/A' },
              { label: 'Offer Acceptance Rate', val: data.conversions.offer_acceptance_rate_pct !== null ? `${data.conversions.offer_acceptance_rate_pct}%` : 'N/A' },
            ].map((m) => (
              <div key={m.label} className="bg-white rounded-2xl border border-slate-200 p-4">
                <p className="text-slate-500">{m.label}</p>
                <p className="text-xl font-bold text-indigo-700 mt-1">{m.val}</p>
              </div>
            ))}
          </div>

          <div className="grid lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="font-bold text-slate-900 text-sm">Required Skill Coverage Among Applicants</h3>
              {data.skill_coverage.length === 0 ? (
                <p className="text-slate-500 py-8 text-center">No drive required skills or applicants yet.</p>
              ) : (
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.skill_coverage}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="skill" tick={{ fontSize: 10 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="applicants_with_skill" name="Have Skill" fill="#10b981" />
                      <Bar dataKey="applicants_missing_skill" name="Missing Skill" fill="#f43f5e" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="font-bold text-slate-900 text-sm">Applicant Assessment Distribution</h3>
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.assessment_distribution}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="bucket" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="count" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export function RecruiterFeedbackTab() {
  const [applications, setApplications] = useState<Array<{ id: string; student_name: string; company_name: string; role_title: string; status: string }>>([]);
  const [feedbackList, setFeedbackList] = useState<RecruiterFeedbackRecord[]>([]);
  const [form, setForm] = useState({
    application_id: '',
    interview_stage: 'Technical Round 1',
    overall_recommendation: 'HIRE',
    technical_knowledge: 4,
    problem_solving: 4,
    coding_ability: 4,
    communication: 4,
    project_understanding: 4,
    role_competencies: 4,
    strengths: '',
    improvement_areas: '',
    interview_notes: '',
    visible_to_student: false,
  });
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setError(null);
    try {
      const [appRes, fbRes] = await Promise.all([
        apiRequest<{ applications: Array<{ id: string; student_name: string; company_name: string; role_title: string; status: string }> }>('/api/recruiter/applications'),
        apiRequest<{ feedback: RecruiterFeedbackRecord[] }>('/api/recruiter/feedback'),
      ]);
      setApplications(appRes.applications || []);
      setFeedbackList(fbRes.feedback || []);
      if (!form.application_id && appRes.applications?.length) {
        setForm((prev) => ({ ...prev, application_id: appRes.applications[0].id }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load feedback records.');
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!form.application_id) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/recruiter/applications/${form.application_id}/feedback`, {
        method: 'POST',
        body: JSON.stringify({
          interview_stage: form.interview_stage,
          overall_recommendation: form.overall_recommendation,
          scores: {
            technical_knowledge: Number(form.technical_knowledge),
            problem_solving: Number(form.problem_solving),
            coding_ability: Number(form.coding_ability),
            communication: Number(form.communication),
            project_understanding: Number(form.project_understanding),
            role_competencies: Number(form.role_competencies),
          },
          strengths: form.strengths || null,
          improvement_areas: form.improvement_areas || null,
          interview_notes: form.interview_notes || null,
          visible_to_student: form.visible_to_student,
        }),
      });
      setNotice('Structured rubric feedback saved (versioned & audited).');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit feedback.');
    }
  }

  return (
    <div className="space-y-5 text-xs">
      {notice && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>
      )}
      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>
      )}

      <form onSubmit={handleSubmit} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h2 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
          <ClipboardCheck className="w-4 h-4 text-indigo-600" /> Structured Interview Evaluation Form (Rubric v1)
        </h2>
        <div className="grid sm:grid-cols-3 gap-2.5">
          <select
            required
            value={form.application_id}
            onChange={(e) => setForm({ ...form, application_id: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">Select Applicant *</option>
            {applications.map((a) => (
              <option key={a.id} value={a.id}>
                {a.student_name} — {a.role_title} ({a.status})
              </option>
            ))}
          </select>
          <input
            required
            placeholder="Interview Stage *"
            value={form.interview_stage}
            onChange={(e) => setForm({ ...form, interview_stage: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <select
            value={form.overall_recommendation}
            onChange={(e) => setForm({ ...form, overall_recommendation: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="STRONG_HIRE">STRONG_HIRE</option>
            <option value="HIRE">HIRE</option>
            <option value="HOLD">HOLD</option>
            <option value="NO_HIRE">NO_HIRE</option>
          </select>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
          {[
            ['technical_knowledge', 'Tech Knowledge'],
            ['problem_solving', 'Problem Solving'],
            ['coding_ability', 'Coding'],
            ['communication', 'Communication'],
            ['project_understanding', 'Projects'],
            ['role_competencies', 'Role Fit'],
          ].map(([key, label]) => (
            <div key={key} className="p-2 rounded-xl bg-slate-50 border border-slate-200">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">{label} (1-5)</label>
              <input
                type="number"
                min={1}
                max={5}
                value={form[key as keyof typeof form] as number}
                onChange={(e) => setForm({ ...form, [key]: Number(e.target.value) })}
                className="w-full px-2 py-1 rounded-lg border border-slate-300 bg-white"
              />
            </div>
          ))}
        </div>

        <div className="grid sm:grid-cols-2 gap-2.5">
          <textarea
            rows={2}
            placeholder="Strengths"
            value={form.strengths}
            onChange={(e) => setForm({ ...form, strengths: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <textarea
            rows={2}
            placeholder="Areas Requiring Improvement"
            value={form.improvement_areas}
            onChange={(e) => setForm({ ...form, improvement_areas: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
        </div>
        <textarea
          rows={2}
          placeholder="Private Interviewer Notes (protected from student view unless toggled)"
          value={form.interview_notes}
          onChange={(e) => setForm({ ...form, interview_notes: e.target.value })}
          className="w-full px-3 py-2 rounded-xl border border-slate-300"
        />
        <div className="flex items-center justify-between">
          <label className="inline-flex items-center gap-2 text-slate-600">
            <input
              type="checkbox"
              checked={form.visible_to_student}
              onChange={(e) => setForm({ ...form, visible_to_student: e.target.checked })}
            />
            Share feedback summary with student
          </label>
          <button
            type="submit"
            disabled={!form.application_id}
            className="px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold disabled:opacity-50"
          >
            Save Rubric Feedback
          </button>
        </div>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2.5">
        <h3 className="font-bold text-slate-900 text-sm">Submitted Interview Feedback ({feedbackList.length})</h3>
        {feedbackList.length === 0 ? (
          <p className="text-slate-500">No structured feedback recorded yet.</p>
        ) : (
          feedbackList.map((f) => (
            <div key={f.id} className="p-3 rounded-xl border border-slate-200 space-y-1">
              <div className="flex justify-between">
                <p className="font-bold text-slate-900">
                  {f.student_name} — {f.interview_stage} ({f.role_title})
                </p>
                <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 font-bold">
                  {f.overall_recommendation} (v{f.version})
                </span>
              </div>
              <p className="text-slate-600">
                Scores: {Object.entries(f.scores).map(([k, v]) => `${k}: ${v}/5`).join(' • ')}
              </p>
              {f.strengths && <p className="text-emerald-700">Strengths: {f.strengths}</p>}
              {f.improvement_areas && <p className="text-amber-700">Improvements: {f.improvement_areas}</p>}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
