import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Award, Briefcase, Calendar, CheckCircle2, RefreshCw, ShieldCheck, Users } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { TnpDashboardData, TnpOutcomesData } from '../../types/tnp';

export function TnpOverviewTab() {
  const [data, setData] = useState<TnpDashboardData | null>(null);
  const [batch, setBatch] = useState('');
  const [branch, setBranch] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (batch.trim()) qs.set('batch', batch.trim());
      if (branch.trim()) qs.set('branch', branch.trim());
      const res = await apiRequest<TnpDashboardData>(`/api/tnp/dashboard?${qs.toString()}`);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load T&P overview.');
    }
  }

  useEffect(() => {
    load();
  }, []);

  const pipelineChart = data
    ? Object.entries(data.pipeline_breakdown).map(([stage, count]) => ({ stage, count }))
    : [];
  const completenessChart = data
    ? Object.entries(data.student_readiness_overview.completeness_distribution).map(([bucket, count]) => ({ bucket, count }))
    : [];

  return (
    <div className="space-y-5 text-xs">
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}

      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-bold text-slate-900 text-sm">Institutional Placement & Readiness Overview</h2>
          <p className="text-slate-500">Unique student counts (anti-double-counting enforced) across integrated SkillBridge agents.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <input placeholder="Batch (e.g. 2026)" value={batch} onChange={(e) => setBatch(e.target.value)} className="w-28 px-3 py-1.5 rounded-xl border border-slate-300" />
          <input placeholder="Branch" value={branch} onChange={(e) => setBranch(e.target.value)} className="w-32 px-3 py-1.5 rounded-xl border border-slate-300" />
          <button onClick={load} className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold">
            <RefreshCw className="w-3.5 h-3.5" /> Apply Filter
          </button>
        </div>
      </div>

      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            {[
              { label: 'Total Students', val: data.placement_overview.total_students, icon: <Users className="w-4 h-4 text-slate-700" /> },
              { label: 'Verified Evidence', val: data.placement_overview.verified_evidence_students, icon: <ShieldCheck className="w-4 h-4 text-emerald-600" /> },
              { label: 'Eligible (Active)', val: data.placement_overview.eligible_any_active_drive, icon: <CheckCircle2 className="w-4 h-4 text-indigo-600" /> },
              { label: 'Active Companies', val: data.recruitment_overview.active_companies, icon: <Briefcase className="w-4 h-4 text-indigo-600" /> },
              { label: 'Active Drives', val: data.recruitment_overview.active_drives, icon: <Briefcase className="w-4 h-4 text-amber-600" /> },
              { label: 'Placed (Unique)', val: data.placement_overview.placed_accepted_unique_students, icon: <Award className="w-4 h-4 text-emerald-700" /> },
            ].map((k) => (
              <div key={k.label} className="bg-white rounded-2xl border border-slate-200 p-4">
                <div className="flex justify-between text-slate-500"><span>{k.label}</span>{k.icon}</div>
                <p className="text-xl font-bold text-slate-900 mt-1">{k.val}</p>
              </div>
            ))}
          </div>

          <div className="grid lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm">College-Wide Application Pipeline</h3>
              {pipelineChart.length === 0 ? (
                <p className="text-slate-500 py-8 text-center">No applications submitted yet.</p>
              ) : (
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={pipelineChart}>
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

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm">Profile Completeness Distribution</h3>
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={completenessChart}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="bucket" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="count" fill="#10b981" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="grid lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
                <Calendar className="w-4 h-4 text-indigo-600" /> Upcoming Placement Events
              </h3>
              {data.upcoming_events.length === 0 ? (
                <p className="text-slate-500">No upcoming deadlines or scheduled interviews.</p>
              ) : (
                data.upcoming_events.map((ev, idx) => (
                  <div key={idx} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <span className="font-semibold text-slate-800">{ev.title}</span>
                    <span className="text-slate-500">{new Date(ev.timestamp).toLocaleDateString()}</span>
                  </div>
                ))
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm">Recent T&P Administrative Activity</h3>
              {data.recent_activity.length === 0 ? (
                <p className="text-slate-500">No T&P activity logged yet.</p>
              ) : (
                data.recent_activity.slice(0, 6).map((a) => (
                  <div key={a.id} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <span className="font-semibold text-slate-800">{a.action} ({a.entity_type})</span>
                    <span className="text-slate-400">{a.created_at ? new Date(a.created_at).toLocaleString() : ''}</span>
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

export function TnpOutcomesTab() {
  const [data, setData] = useState<TnpOutcomesData | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      const res = await apiRequest<TnpOutcomesData>('/api/tnp/placement/outcomes');
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load placement outcomes.');
    }
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="space-y-5 text-xs">
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}
      <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-indigo-900 font-medium">
        Official Placement Policy Enforced: Students are counted as placed ONLY upon offer acceptance (selection alone is excluded; mock drives are strictly excluded; multi-offer students are counted once).
      </div>
      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-slate-500">Selected (Unique)</p>
              <p className="text-xl font-bold text-slate-900">{data.summary.selected_unique_students}</p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-slate-500">Offers Released / Accepted</p>
              <p className="text-xl font-bold text-indigo-700">
                {data.summary.offers_released_total} / {data.summary.offers_accepted_total}
              </p>
            </div>
            <div className="bg-emerald-50 rounded-2xl border border-emerald-200 p-4">
              <p className="text-emerald-700">Officially Placed (Unique)</p>
              <p className="text-xl font-bold text-emerald-800">{data.summary.officially_placed_unique_students}</p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-slate-500">Multiple-Offer Students</p>
              <p className="text-xl font-bold text-slate-900">{data.summary.multiple_offer_students}</p>
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
            <h3 className="font-bold text-slate-900 text-sm">Authorized Compensation Statistics</h3>
            <p className="text-slate-500">{data.salary_statistics.note}</p>
            <div className="flex flex-wrap gap-6 pt-1 text-slate-800">
              <span>Sample Size: <strong>{data.salary_statistics.sample_size}</strong></span>
              <span>Min: <strong>{data.salary_statistics.min_compensation ?? 'N/A'}</strong></span>
              <span>Median: <strong>{data.salary_statistics.median_compensation ?? 'N/A'}</strong></span>
              <span>Max: <strong>{data.salary_statistics.max_compensation ?? 'N/A'}</strong></span>
            </div>
          </div>

          <div className="grid lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm">Company-Wise Outcomes</h3>
              {data.company_wise_outcomes.length === 0 ? (
                <p className="text-slate-500">No offers recorded yet.</p>
              ) : (
                data.company_wise_outcomes.map((c) => (
                  <div key={c.company_name} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <span className="font-bold text-slate-900">{c.company_name}</span>
                    <span>Released: {c.offers_released} • Accepted: {c.offers_accepted} • Rejected: {c.offers_rejected}</span>
                  </div>
                ))
              )}
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="font-bold text-slate-900 text-sm">Branch & Batch Outcomes</h3>
              {data.branch_wise_outcomes.length === 0 ? (
                <p className="text-slate-500">No accepted placements recorded yet.</p>
              ) : (
                data.branch_wise_outcomes.map((b) => (
                  <div key={b.branch} className="p-2.5 rounded-xl bg-slate-50 flex justify-between">
                    <span className="font-bold text-slate-900">{b.branch}</span>
                    <span>Placed: <strong>{b.placed_students}</strong></span>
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
