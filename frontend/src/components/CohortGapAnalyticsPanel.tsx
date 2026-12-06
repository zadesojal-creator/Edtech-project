import { useEffect, useState } from 'react';
import { BarChart3, Download, Info } from 'lucide-react';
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
import type { IndustryDemandAnalytics } from '../types/gap';

export function CohortGapAnalyticsPanel() {
  const [data, setData] = useState<IndustryDemandAnalytics | null>(null);
  const [department, setDepartment] = useState('');
  const [gradYear, setGradYear] = useState('');
  const [roleCategory, setRoleCategory] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadAnalytics() {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (department.trim()) qs.set('department', department.trim());
      if (gradYear.trim()) qs.set('graduation_year', gradYear.trim());
      if (roleCategory.trim()) qs.set('role_category', roleCategory.trim());
      const res = await apiRequest<IndustryDemandAnalytics>(
        `/api/gap/analytics/industry-demand?${qs.toString()}`
      );
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cohort analytics.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAnalytics();
  }, []);

  function exportCsv() {
    if (!data) return;
    const rows = [
      ['Skill', 'Industry Demand %', 'Cohort Evidenced %', 'Cohort Gap %', 'Students Missing'],
      ...data.cohort_vs_industry.map((r) => [
        r.skill_name,
        String(r.industry_demand_pct),
        String(r.cohort_evidenced_pct),
        String(r.cohort_gap_pct),
        String(r.students_missing_count),
      ]),
    ];
    const csv = rows.map((r) => r.map((v) => `"${v.replaceAll('"', '""')}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'skillbridge_cohort_gap_analytics.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap gap-3 items-end">
        <div className="flex-1 min-w-[160px]">
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Branch / Department</label>
          <input
            type="text"
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            placeholder="e.g., Computer Science"
            className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
          />
        </div>
        <div className="w-36">
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Graduation Year</label>
          <input
            type="number"
            value={gradYear}
            onChange={(e) => setGradYear(e.target.value)}
            placeholder="2026"
            className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
          />
        </div>
        <div className="flex-1 min-w-[180px]">
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Target Role Category</label>
          <input
            type="text"
            value={roleCategory}
            onChange={(e) => setRoleCategory(e.target.value)}
            placeholder="e.g., Software Development Engineer"
            className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
          />
        </div>
        <button
          onClick={loadAnalytics}
          className="px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold"
        >
          Analyze Cohort
        </button>
        {data && (
          <button
            onClick={exportCsv}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white text-slate-700 text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" />
            Export CSV
          </button>
        )}
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {loading && <div className="p-6 text-xs text-slate-500">Computing cohort & industry demand metrics...</div>}

      {data && (
        <>
          <div className="p-3.5 rounded-xl bg-indigo-50 border border-indigo-200 text-indigo-900 text-xs flex items-start gap-2">
            <Info className="w-4 h-4 mt-0.5 shrink-0" />
            <div>
              <strong>Sample Size:</strong> {data.sample_size} JD(s) • <strong>Cohort Size:</strong>{' '}
              {data.cohort_size} student(s) • <strong>Sources:</strong>{' '}
              {data.sources_included.join(', ') || 'None'} — {data.caveat_notice}
            </div>
          </div>

          {data.cohort_vs_industry.length > 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
              <h3 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-indigo-600" />
                Cohort Evidenced Supply vs. Ingested JD Demand (%)
              </h3>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={data.cohort_vs_industry}
                    margin={{ top: 8, right: 16, left: 8, bottom: 32 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="skill_name" tick={{ fontSize: 10, fill: '#475569' }} angle={-18} textAnchor="end" interval={0} />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#475569' }} />
                    <Tooltip />
                    <Bar dataKey="industry_demand_pct" name="JD Demand (%)" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                    <Bar dataKey="cohort_evidenced_pct" name="Cohort Evidenced (%)" fill="#10b981" radius={[6, 6, 0, 0]} />
                    <Bar dataKey="cohort_gap_pct" name="Gap (%)" fill="#f43f5e" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : (
            <div className="bg-white rounded-2xl border border-slate-200 p-6 text-center text-xs text-slate-500">
              No ingested job descriptions match the selected filters yet.
            </div>
          )}

          {data.frequently_missing_in_cohort.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-x-auto">
              <div className="px-5 py-3 border-b border-slate-200 font-bold text-xs uppercase tracking-wider text-slate-600">
                Frequently Missing / Under-Evidenced Skills Across Cohort
              </div>
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase">
                    <th className="py-2.5 px-4">Skill</th>
                    <th className="py-2.5 px-4">JD Demand %</th>
                    <th className="py-2.5 px-4">Cohort Evidenced %</th>
                    <th className="py-2.5 px-4">Cohort Gap %</th>
                    <th className="py-2.5 px-4">Students Missing Evidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.frequently_missing_in_cohort.map((row) => (
                    <tr key={row.skill_name}>
                      <td className="py-2.5 px-4 font-semibold text-slate-900">{row.skill_name}</td>
                      <td className="py-2.5 px-4">{row.industry_demand_pct}%</td>
                      <td className="py-2.5 px-4 text-emerald-700 font-semibold">{row.cohort_evidenced_pct}%</td>
                      <td className="py-2.5 px-4 text-rose-700 font-bold">{row.cohort_gap_pct}%</td>
                      <td className="py-2.5 px-4">{row.students_missing_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
