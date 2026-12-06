import { useEffect, useState } from 'react';
import { ExternalLink, Lock, ShieldCheck, Users } from 'lucide-react';
import { apiRequest } from '../api/client';
import { PlatformBadge } from '../components/PlatformBadge';
import { ShowcaseBadge, StatusBadge } from '../components/StatusBadge';

interface RecruiterStudentSummary {
  student_id: string;
  full_name: string;
  department: string | null;
  graduation_year: number | null;
  student_roll_no: string | null;
  is_synthetic_demo: boolean;
  showcased_profiles_count: number;
  verified_platforms: string[];
}

interface RecruiterStudentProfilesResponse {
  student: {
    id: string;
    full_name: string;
    department: string | null;
    graduation_year: number | null;
    student_roll_no: string | null;
    is_synthetic_demo: boolean;
  };
  profiles: Array<{
    profile_id: string;
    platform: string;
    username: string | null;
    url: string;
    verification_status: string;
    verification_level: number;
    verification_score: number | null;
    evidence_coverage: number;
    ownership_verified: boolean;
    showcase_as_verified: boolean;
    visibility_label: string;
    policy_note: string;
    last_verified_at: string | null;
    metrics: Array<{
      metric_name: string;
      metric_value: number;
      metric_unit: string | null;
      normalized_score: number | null;
    }>;
  }>;
  count: number;
}

interface DriveEligibleResponse {
  drive_id: string;
  company_name: string;
  role_title: string;
  eligible_candidates: Array<{
    student_id: string;
    full_name: string;
    department: string | null;
    graduation_year: number | null;
    eligibility_status: string;
    rule_set_version: number;
    passed_rules_count: number;
  }>;
  count: number;
}

export function RecruiterPortalPage() {
  const [students, setStudents] = useState<RecruiterStudentSummary[]>([]);
  const [selected, setSelected] = useState<RecruiterStudentProfilesResponse | null>(null);
  const [drives, setDrives] = useState<Array<{ id: string; company_name: string; role_title: string; active_version: number }>>([]);
  const [driveEligible, setDriveEligible] = useState<DriveEligibleResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiRequest<{ students: RecruiterStudentSummary[] }>('/api/recruiter/students')
      .then((res) => {
        setStudents(res.students);
        if (res.students.length > 0) {
          loadStudentProfiles(res.students[0].student_id);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load candidates.'))
      .finally(() => setLoading(false));

    apiRequest<{ drives: Array<{ id: string; company_name: string; role_title: string; active_version: number }> }>('/api/eligibility/drives')
      .then((res) => {
        setDrives(res.drives || []);
        if (res.drives?.length) {
          apiRequest<DriveEligibleResponse>(`/api/recruiter/drives/${res.drives[0].id}/eligible-candidates`)
            .then(setDriveEligible)
            .catch(() => {});
        }
      })
      .catch(() => {});
  }, []);

  async function loadStudentProfiles(studentId: string) {
    setError(null);
    try {
      const res = await apiRequest<RecruiterStudentProfilesResponse>(
        `/api/recruiter/students/${studentId}/profiles`
      );
      setSelected(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load showcased profiles.');
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
          Verified Talent Showcase
        </h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Recruiters see only profiles cleared by backend showcase policies. Unverified, failed, or review-pending accounts are withheld.
        </p>
      </div>

      <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs flex items-center gap-2.5">
        <Lock className="w-4 h-4 shrink-0" />
        <span>
          Backend Showcase Policy Enforced: API endpoints strictly return only profiles permitted for your institution.
        </span>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}

      <div className="grid lg:grid-cols-3 gap-6">
        {/* Candidate list */}
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs space-y-2 h-fit">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500 px-1 pb-2 border-b border-slate-100">
            <Users className="w-4 h-4" />
            Campus Candidates ({students.length})
          </div>
          {loading ? (
            <p className="text-xs text-slate-500 p-2">Loading candidates...</p>
          ) : students.length === 0 ? (
            <p className="text-xs text-slate-500 p-2">No candidates found for this institution.</p>
          ) : (
            students.map((s) => {
              const isSelected = selected?.student.id === s.student_id;
              return (
                <button
                  key={s.student_id}
                  onClick={() => loadStudentProfiles(s.student_id)}
                  className={`w-full text-left p-3 rounded-xl border transition ${
                    isSelected
                      ? 'bg-indigo-50 border-indigo-300'
                      : 'bg-white border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-sm text-slate-900">{s.full_name}</span>
                    <span className="text-xs font-bold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full">
                      {s.showcased_profiles_count} cleared
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 mt-0.5">
                    {s.department || 'Engineering'} • Class of {s.graduation_year || '2026'}
                  </p>
                </button>
              );
            })
          )}
        </div>

        {/* Showcased profiles */}
        <div className="lg:col-span-2 space-y-4">
          {selected ? (
            <>
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">{selected.student.full_name}</h2>
                  <p className="text-xs text-slate-500">
                    Roll: {selected.student.student_roll_no || 'N/A'} • {selected.student.department || 'N/A'}
                  </p>
                </div>
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-indigo-50 text-indigo-700 text-xs font-semibold">
                  <ShieldCheck className="w-4 h-4" />
                  {selected.count} Permitted Profile(s)
                </span>
              </div>

              {selected.profiles.length === 0 ? (
                <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
                  No profiles for this candidate currently meet the institution showcase policy.
                </div>
              ) : (
                selected.profiles.map((p) => (
                  <div key={p.profile_id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-3">
                        <PlatformBadge platform={p.platform} />
                        <StatusBadge status={p.verification_status} />
                        <ShowcaseBadge canShowcase={true} label={p.visibility_label} />
                      </div>
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:underline"
                      >
                        @{p.username || 'profile'}
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    </div>

                    <div className="flex flex-wrap gap-6 text-xs bg-slate-50 p-3 rounded-xl border border-slate-100">
                      <span>
                        Score: <strong className="text-slate-900">{p.verification_score}/100</strong>
                      </span>
                      <span>
                        Evidence Coverage: <strong className="text-slate-900">{p.evidence_coverage}%</strong>
                      </span>
                      <span>
                        Ownership: <strong className="text-emerald-700">{p.ownership_verified ? 'Verified' : 'Pending'}</strong>
                      </span>
                    </div>

                    {p.metrics.length > 0 && (
                      <div className="grid sm:grid-cols-3 gap-2">
                        {p.metrics.map((m) => (
                          <div key={m.metric_name} className="p-2.5 rounded-xl border border-slate-200 text-xs">
                            <p className="text-slate-500 capitalize truncate">
                              {m.metric_name.replaceAll('_', ' ')}
                            </p>
                            <p className="font-bold text-slate-900 mt-0.5">
                              {m.metric_value} {m.metric_unit || ''}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))
              )}
            </>
          ) : (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              Select a candidate to inspect verified external profiles.
            </div>
          )}
        </div>
      </div>

      {/* Authorized Eligible Candidates per Placement Drive */}
      {drives.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-bold text-slate-900 text-sm">Authorized Placement Drive Eligible Candidates</h2>
              <p className="text-xs text-slate-500">
                Displays only cleared ELIGIBLE / CONDITIONALLY_ELIGIBLE candidates; raw private academics and ineligible applicants are hidden.
              </p>
            </div>
            <select
              onChange={(e) => {
                apiRequest<DriveEligibleResponse>(`/api/recruiter/drives/${e.target.value}/eligible-candidates`)
                  .then(setDriveEligible)
                  .catch(() => {});
              }}
              className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
            >
              {drives.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.company_name} — {d.role_title} (v{d.active_version})
                </option>
              ))}
            </select>
          </div>
          {driveEligible && (
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
              {driveEligible.eligible_candidates.length === 0 ? (
                <p className="text-slate-500 col-span-full">No eligible candidates cleared for this drive yet.</p>
              ) : (
                driveEligible.eligible_candidates.map((ec) => (
                  <div key={ec.student_id} className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/40">
                    <p className="font-bold text-slate-900">{ec.full_name}</p>
                    <p className="text-slate-600">{ec.department || 'N/A'} • {ec.graduation_year || 'N/A'}</p>
                    <p className="text-emerald-700 font-semibold mt-1">
                      {ec.eligibility_status} (Rule v{ec.rule_set_version})
                    </p>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
