import { useCallback, useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { BookOpen, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api/client';
import type { CohortLearningAnalytics } from '../types/learning';

export function CohortLearningAnalyticsPanel() {
  const [data, setData] = useState<CohortLearningAnalytics | null>(null);
  const [department, setDepartment] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = department ? `?department=${encodeURIComponent(department)}` : '';
      const res = await apiRequest<CohortLearningAnalytics>(`/api/learning/analytics/cohort${qs}`);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cohort learning analytics');
    } finally {
      setLoading(false);
    }
  }, [department]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics]);

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-indigo-600" />
            Cohort Personalized Learning Progress & Bottlenecks
          </h2>
          <p className="text-xs text-slate-500">
            Aggregated dynamically from active student roadmaps, submitted projects, and readiness assessments.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            placeholder="Filter department (e.g. CSE)"
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
          />
          <button
            onClick={loadAnalytics}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}

      {loading || !data ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-6 text-center text-xs text-slate-500">
          Loading cohort learning metrics...
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Active Learners</p>
              <p className="text-2xl font-bold text-slate-900 mt-1">{data.active_learners_count}</p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Avg Progress</p>
              <p className="text-2xl font-bold text-indigo-600 mt-1">{data.avg_progress_pct}%</p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Study Hours (Act / Est)</p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {data.total_actual_hours}h / {data.total_estimated_hours}h
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Submitted Projects</p>
              <p className="text-2xl font-bold text-emerald-600 mt-1">{data.submitted_projects_count}</p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Assessment Pass Rate</p>
              <p className="text-2xl font-bold text-slate-900 mt-1">
                {data.assessment_pass_rate_pct !== null ? `${data.assessment_pass_rate_pct}%` : 'N/A'}
              </p>
            </div>
          </div>

          <div className="grid lg:grid-cols-2 gap-4">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-900">Top Unclosed Bottleneck Skills</h3>
              {data.top_bottleneck_skills.length === 0 ? (
                <p className="text-xs text-slate-500">No pending bottleneck skills.</p>
              ) : (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.top_bottleneck_skills.slice(0, 8)}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="skill_name" tick={{ fontSize: 11 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="pending_students" name="Pending Learners" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-900">Student Roadmaps Overview</h3>
              {data.student_paths.length === 0 ? (
                <p className="text-xs text-slate-500">No active student roadmaps found.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="py-2 pr-2">Student</th>
                        <th className="py-2 pr-2">Target Role</th>
                        <th className="py-2 pr-2">Ver</th>
                        <th className="py-2 pr-2">Progress</th>
                        <th className="py-2">Hours</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.student_paths.map((sp) => (
                        <tr key={sp.learning_path_id}>
                          <td className="py-2 pr-2 font-semibold text-slate-800">{sp.student_name}</td>
                          <td className="py-2 pr-2 text-slate-600">{sp.target_role}</td>
                          <td className="py-2 pr-2">v{sp.current_version}</td>
                          <td className="py-2 pr-2 font-bold text-indigo-600">{sp.overall_progress_pct}%</td>
                          <td className="py-2 text-slate-500">
                            {sp.total_actual_hours}h / {sp.total_estimated_hours}h
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
