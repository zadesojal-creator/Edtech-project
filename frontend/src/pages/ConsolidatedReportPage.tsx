import { useEffect, useState } from 'react';
import { Download, ExternalLink, Info } from 'lucide-react';
import { apiRequest, downloadPdf } from '../api/client';
import { PlatformBadge } from '../components/PlatformBadge';
import { ShowcaseBadge, StatusBadge } from '../components/StatusBadge';
import type { ConsolidatedReport } from '../types/verification';

interface ConsolidatedReportPageProps {
  onSelectProfile: (profileId: string) => void;
}

export function ConsolidatedReportPage({ onSelectProfile }: ConsolidatedReportPageProps) {
  const [report, setReport] = useState<ConsolidatedReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    apiRequest<ConsolidatedReport>('/api/verification/student/report')
      .then(setReport)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load report.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return <div className="p-8 text-sm text-slate-500">Generating consolidated verification report...</div>;
  }

  if (error || !report) {
    return (
      <div className="p-6 bg-white rounded-2xl border border-rose-200 text-rose-700 text-sm">
        {error || 'Report unavailable.'}
      </div>
    );
  }

  const { summary, profiles, recommendations } = report;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Consolidated Student Report
          </h1>
          <p className="text-sm text-slate-500">
            Independent multi-platform evidence breakdown for {report.student.full_name}
          </p>
        </div>
        <button
          onClick={() =>
            downloadPdf('/api/verification/student/report/pdf', 'skillbridge_consolidated_report.pdf')
          }
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold shadow-xs"
        >
          <Download className="w-4 h-4" />
          Download PDF Report
        </button>
      </div>

      <div className="p-4 rounded-xl bg-indigo-50 border border-indigo-200 text-indigo-900 text-xs flex items-start gap-2.5">
        <Info className="w-4 h-4 mt-0.5 shrink-0" />
        <span>{summary.note}</span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
        {[
          { label: 'Submitted', val: summary.total_profiles_submitted },
          { label: 'Supported', val: summary.supported_platforms_count },
          { label: 'Verified', val: summary.verified_profiles },
          { label: 'Partial', val: summary.partially_verified_profiles },
          { label: 'Needs Review', val: summary.requiring_review },
          { label: 'Avg Coverage', val: `${summary.average_evidence_coverage}%` },
        ].map((item) => (
          <div key={item.label} className="bg-white rounded-xl border border-slate-200 p-3.5">
            <p className="text-[11px] font-semibold uppercase text-slate-500">{item.label}</p>
            <p className="text-xl font-bold text-slate-900 mt-1">{item.val}</p>
          </div>
        ))}
      </div>

      <div className="grid md:grid-cols-2 gap-4">
        {profiles.map((p) => (
          <div
            key={p.profile_id}
            className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-col justify-between gap-4"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <PlatformBadge platform={p.platform} />
                <StatusBadge status={p.status} />
              </div>
              <div className="text-xs text-slate-500 flex items-center gap-2">
                <span className="font-mono text-slate-700">{p.username || 'N/A'}</span>
                <a href={p.url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline inline-flex items-center gap-0.5">
                  Link <ExternalLink className="w-3 h-3" />
                </a>
              </div>
              <p className="text-xs text-slate-600 leading-relaxed">{p.explanation}</p>
            </div>

            <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-2">
              <div className="flex items-center gap-4 text-xs">
                <span>
                  Score:{' '}
                  <strong className="text-slate-900">
                    {p.score !== null ? `${p.score}/100` : 'N/A'}
                  </strong>
                </span>
                <span>
                  Coverage: <strong className="text-slate-900">{p.evidence_coverage}%</strong>
                </span>
              </div>
              <div className="flex items-center gap-2">
                <ShowcaseBadge
                  canShowcase={Boolean(p.visibility.can_showcase)}
                  label={p.visibility.visibility_label}
                />
                <button
                  onClick={() => onSelectProfile(p.profile_id)}
                  className="text-xs font-semibold text-indigo-600 hover:underline"
                >
                  Details
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {recommendations.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <h2 className="font-bold text-sm text-slate-900 mb-2">
            Actionable Recommendations for Missing Evidence
          </h2>
          <ul className="list-disc pl-5 space-y-1 text-sm text-slate-600">
            {recommendations.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
