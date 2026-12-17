import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Briefcase, Calendar, CheckCircle2, Clock, RefreshCw, Users } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { CompanyItem, ManagedDriveItem } from '../../types/placement';
import type { RecruiterDashboardData } from '../../types/recruiter';

export function RecruiterOverviewTab() {
  const [data, setData] = useState<RecruiterDashboardData | null>(null);
  const [companies, setCompanies] = useState<CompanyItem[]>([]);
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [companyId, setCompanyId] = useState('');
  const [driveId, setDriveId] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadDashboard() {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (companyId) qs.set('company_id', companyId);
      if (driveId) qs.set('drive_id', driveId);
      if (roleTitle.trim()) qs.set('role_title', roleTitle.trim());

      const [dashRes, compRes, drvRes] = await Promise.all([
        apiRequest<RecruiterDashboardData>(`/api/recruiter/dashboard?${qs.toString()}`),
        apiRequest<{ companies: CompanyItem[] }>('/api/recruiter/companies'),
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/recruiter/drives'),
      ]);
      setData(dashRes);
      setCompanies(compRes.companies || []);
      setDrives(drvRes.drives || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load recruiter dashboard.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDashboard();
  }, []);

  const stageChart = data
    ? Object.entries(data.stage_breakdown).map(([stage, count]) => ({ stage, count }))
    : [];

  return (
    <div className="space-y-5">
      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
          {error}
        </div>
      )}

      {/* Filter Bar */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap gap-2">
          <select
            value={companyId}
            onChange={(e) => setCompanyId(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">All Authorized Companies</option>
            {companies.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <select
            value={driveId}
            onChange={(e) => setDriveId(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">All Company Drives</option>
            {drives.map((d) => (
              <option key={d.id} value={d.id}>{d.company_name} — {d.role_title}</option>
            ))}
          </select>
          <input
            placeholder="Filter by role..."
            value={roleTitle}
            onChange={(e) => setRoleTitle(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300"
          />
        </div>
        <button
          onClick={loadDashboard}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold"
        >
          <RefreshCw className="w-3.5 h-3.5" /> Refresh Metrics
        </button>
      </div>

      {loading || !data ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-xs text-slate-500">
          Loading persisted recruitment metrics...
        </div>
      ) : (
        <>
          {/* 9 Database-Derived Metrics */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            {[
              { label: 'Active Drives', val: data.metrics.active_drives, icon: <Briefcase className="w-4 h-4 text-indigo-600" /> },
              { label: 'Total Applications', val: data.metrics.total_applications, icon: <Users className="w-4 h-4 text-slate-700" /> },
              { label: 'Eligible Applicants', val: data.metrics.eligible_applicants, icon: <CheckCircle2 className="w-4 h-4 text-emerald-600" /> },
              { label: 'Awaiting Review', val: data.metrics.awaiting_review, icon: <Clock className="w-4 h-4 text-amber-600" /> },
              { label: 'Shortlisted', val: data.metrics.shortlisted_candidates, icon: <Users className="w-4 h-4 text-indigo-600" /> },
              { label: 'Interviews Scheduled', val: data.metrics.interviews_scheduled, icon: <Calendar className="w-4 h-4 text-indigo-600" /> },
              { label: 'Offers Released', val: data.metrics.offers_released, icon: <Briefcase className="w-4 h-4 text-indigo-700" /> },
              { label: 'Offers Accepted', val: data.metrics.offers_accepted, icon: <CheckCircle2 className="w-4 h-4 text-emerald-700" /> },
              { label: 'Completed Drives', val: data.metrics.completed_drives, icon: <Briefcase className="w-4 h-4 text-slate-500" /> },
            ].map((k) => (
              <div key={k.label} className="bg-white rounded-2xl border border-slate-200 p-4">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>{k.label}</span>
                  {k.icon}
                </div>
                <p className="text-xl font-bold text-slate-900 mt-1">{k.val}</p>
              </div>
            ))}
          </div>

          {/* Pipeline Chart & Drive Progress */}
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="font-bold text-slate-900 text-sm">Recruitment Pipeline Breakdown</h3>
              {stageChart.length === 0 ? (
                <p className="text-xs text-slate-500 py-8 text-center">No applications received yet.</p>
              ) : (
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={stageChart}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="stage" tick={{ fontSize: 10 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3 text-xs">
              <h3 className="font-bold text-slate-900 text-sm">Drive-Wise Hiring Progress</h3>
              {data.drive_progress.length === 0 ? (
                <p className="text-slate-500">No drives created for your authorized companies yet.</p>
              ) : (
                <div className="space-y-2">
                  {data.drive_progress.map((dp) => (
                    <div key={dp.drive_id} className="p-3 rounded-xl bg-slate-50 flex items-center justify-between">
                      <div>
                        <p className="font-bold text-slate-900">{dp.company_name} — {dp.role_title}</p>
                        <p className="text-slate-500">{dp.drive_status}</p>
                      </div>
                      <div className="text-right text-slate-700">
                        Apps: <strong>{dp.applications_count}</strong> • Shortlisted:{' '}
                        <strong>{dp.shortlisted_count}</strong> • Accepted: <strong>{dp.offers_accepted}</strong>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Recent Applications & Upcoming Interviews */}
          <div className="grid lg:grid-cols-2 gap-5 text-xs">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2.5">
              <h3 className="font-bold text-slate-900 text-sm">Recent Applications</h3>
              {data.recent_applications.length === 0 ? (
                <p className="text-slate-500">No applications submitted yet.</p>
              ) : (
                data.recent_applications.map((a) => (
                  <div key={a.application_id} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <div>
                      <p className="font-bold text-slate-900">{a.student_name}</p>
                      <p className="text-slate-500">{a.company_name} — {a.role_title} ({a.eligibility_status})</p>
                    </div>
                    <span className="px-2 py-0.5 h-fit rounded bg-indigo-50 text-indigo-700 font-semibold">{a.status}</span>
                  </div>
                ))
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2.5">
              <h3 className="font-bold text-slate-900 text-sm">Upcoming Interviews</h3>
              {data.upcoming_interviews.length === 0 ? (
                <p className="text-slate-500">No upcoming scheduled interviews.</p>
              ) : (
                data.upcoming_interviews.map((sc) => (
                  <div key={sc.schedule_id} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <div>
                      <p className="font-bold text-slate-900">{sc.student_name} — {sc.round_name}</p>
                      <p className="text-slate-500">
                        {sc.company_name} • {sc.start_datetime ? new Date(sc.start_datetime).toLocaleString() : 'TBD'}
                      </p>
                    </div>
                    <span className="px-2 py-0.5 h-fit rounded bg-amber-50 text-amber-700 font-semibold">{sc.interview_type}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
