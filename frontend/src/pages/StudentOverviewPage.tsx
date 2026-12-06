import {
  ArrowRight,
  ExternalLink,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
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
import { PlatformBadge } from '../components/PlatformBadge';
import { ShowcaseBadge, StatusBadge } from '../components/StatusBadge';
import type { StudentPlatformProfile } from '../types/verification';

interface StudentOverviewPageProps {
  profiles: StudentPlatformProfile[];
  loading: boolean;
  onAddMore: () => void;
  onSelectProfile: (profileId: string) => void;
  onRunVerification: (profileIds?: string[]) => void;
  onDeleteProfile: (profileId: string) => void;
}

export function StudentOverviewPage({
  profiles,
  loading,
  onAddMore,
  onSelectProfile,
  onRunVerification,
  onDeleteProfile,
}: StudentOverviewPageProps) {
  const total = profiles.length;
  const verified = profiles.filter((p) => p.verification_status === 'VERIFIED').length;
  const needsReview = profiles.filter((p) => p.verification_status === 'NEEDS_REVIEW').length;
  const unverified = profiles.filter((p) =>
    ['UNVERIFIED', 'INSUFFICIENT_EVIDENCE', 'UNSUPPORTED', 'VERIFICATION_FAILED'].includes(
      p.verification_status
    )
  ).length;
  const completedCount = profiles.filter((p) => !['PENDING', 'PROCESSING'].includes(p.verification_status)).length;
  const overallProgress = total > 0 ? Math.round((completedCount / total) * 100) : 0;

  const chartData = profiles.map((p) => ({
    name: p.platform.toUpperCase(),
    score: p.verification_score ?? 0,
    coverage: p.evidence_coverage ?? 0,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Profile Verification Overview
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Each submitted profile is verified independently. One failed or unsupported account never invalidates your verified profiles.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => onRunVerification()}
            disabled={loading || total === 0}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-sm font-semibold text-slate-700 transition disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Verify Pending / All
          </button>
          <button
            onClick={onAddMore}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Profiles
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Total Submitted</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{total}</p>
        </div>
        <div className="bg-white rounded-2xl border border-emerald-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">Verified (L3)</p>
          <p className="text-2xl font-bold text-emerald-700 mt-1">{verified}</p>
        </div>
        <div className="bg-white rounded-2xl border border-orange-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase tracking-wider text-orange-700">Needs Review</p>
          <p className="text-2xl font-bold text-orange-700 mt-1">{needsReview}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Unverified / Other</p>
          <p className="text-2xl font-bold text-slate-800 mt-1">{unverified}</p>
        </div>
        <div className="col-span-2 lg:col-span-1 bg-white rounded-2xl border border-indigo-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase tracking-wider text-indigo-700">Progress</p>
          <p className="text-2xl font-bold text-indigo-700 mt-1">{overallProgress}%</p>
          <div className="w-full bg-slate-100 rounded-full h-1.5 mt-2">
            <div
              className="bg-indigo-600 h-1.5 rounded-full transition-all"
              style={{ width: `${overallProgress}%` }}
            />
          </div>
        </div>
      </div>

      {/* Chart */}
      {profiles.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-bold text-slate-900">
                Platform-Wise Score vs. Evidence Coverage
              </h2>
              <p className="text-xs text-slate-500">
                Scores are platform-specific and not merged into a single average.
              </p>
            </div>
          </div>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#475569' }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="score" name="Score (/100)" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                <Bar dataKey="coverage" name="Evidence Coverage (%)" fill="#10b981" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Profiles Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="font-bold text-slate-900 text-sm">Submitted External Profiles</h2>
          <span className="text-xs text-slate-500">{total} profile(s)</span>
        </div>

        {profiles.length === 0 ? (
          <div className="p-10 text-center">
            <ShieldCheck className="w-10 h-10 text-slate-300 mx-auto mb-3" />
            <p className="text-sm font-semibold text-slate-700">No external profiles submitted yet</p>
            <p className="text-xs text-slate-500 mt-1 mb-4">
              Add GitHub, Codeforces, LeetCode, Kaggle, LinkedIn, or personal portfolio URLs to begin verification.
            </p>
            <button
              onClick={onAddMore}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white text-sm font-semibold"
            >
              <Plus className="w-4 h-4" />
              Submit Your First Profiles
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <th className="py-3 px-4">Platform & Handle</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Score / Coverage</th>
                  <th className="py-3 px-4">Ownership</th>
                  <th className="py-3 px-4">Recruiter Visibility</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {profiles.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/70 transition">
                    <td className="py-3.5 px-4">
                      <PlatformBadge platform={p.platform} />
                      <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-500">
                        <span className="font-medium text-slate-700">{p.username || 'N/A'}</span>
                        <a
                          href={p.normalized_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-indigo-600 hover:underline inline-flex items-center gap-0.5"
                        >
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <StatusBadge status={p.verification_status} />
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="font-bold text-slate-900">
                        {p.verification_score !== null ? `${p.verification_score}/100` : 'N/A'}
                      </div>
                      <div className="text-xs text-slate-500">
                        Coverage: {p.evidence_coverage}%
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`text-xs font-semibold px-2 py-0.5 rounded ${
                          p.ownership_status === 'VERIFIED' || p.ownership_status === 'MANUAL_VERIFIED'
                            ? 'bg-emerald-50 text-emerald-700'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {p.ownership_status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <ShowcaseBadge
                        canShowcase={Boolean(p.showcase.can_showcase_to_recruiter)}
                        label={p.showcase.visibility_label}
                      />
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          onClick={() => onSelectProfile(p.id)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold transition"
                        >
                          Report
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => onDeleteProfile(p.id)}
                          title="Remove profile"
                          className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
