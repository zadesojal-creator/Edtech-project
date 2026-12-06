import { useEffect, useState } from 'react';
import { Download, Layers } from 'lucide-react';
import { apiRequest, downloadPdf } from '../api/client';
import type { SkillReportData } from '../types/skills';

interface SkillReportPageProps {
  onSelectSkill: (skillId: string) => void;
}

export function SkillReportPage({ onSelectSkill }: SkillReportPageProps) {
  const [report, setReport] = useState<SkillReportData | null>(null);
  const [gapPayload, setGapPayload] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      apiRequest<SkillReportData>('/api/skills/report'),
      apiRequest<Record<string, unknown>>('/api/skills/integration/gap-analysis'),
    ])
      .then(([rep, gap]) => {
        setReport(rep);
        setGapPayload(gap);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load skill report.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <div className="p-8 text-sm text-slate-500">Generating Skill Profile Report...</div>;
  if (error || !report) {
    return (
      <div className="p-6 bg-white rounded-2xl border border-rose-200 text-rose-700 text-sm">
        {error || 'Report unavailable.'}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Structured Student Skill Report
          </h1>
          <p className="text-sm text-slate-500">
            Evidence-mapped technical skill inventory for {report.student.full_name}
          </p>
        </div>
        <button
          onClick={() => downloadPdf('/api/skills/report/pdf', 'skillbridge_skill_profile.pdf')}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold shadow-xs"
        >
          <Download className="w-4 h-4" />
          Download Skill Report PDF
        </button>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        {[
          { label: 'Total Skills', val: report.summary.total_skills },
          { label: 'Verified Ev.', val: report.summary.verified_evidence_skills },
          { label: 'Confirmed', val: report.summary.student_confirmed_skills },
          { label: 'Insufficient Ev.', val: report.summary.insufficient_evidence_skills },
          { label: 'Projects', val: report.summary.projects_analyzed },
          { label: 'Completeness', val: `${report.summary.completeness_percentage}%` },
        ].map((item) => (
          <div key={item.label} className="bg-white rounded-xl border border-slate-200 p-3.5">
            <p className="text-[11px] font-semibold uppercase text-slate-500">{item.label}</p>
            <p className="text-xl font-bold text-slate-900 mt-1">{item.val}</p>
          </div>
        ))}
      </div>

      {/* Category Breakdown */}
      <div className="space-y-4">
        {Object.entries(report.skills_by_category).map(([catName, list]) => (
          <div key={catName} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
            <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
              <Layers className="w-4 h-4 text-indigo-600" />
              {catName} ({list.length})
            </h2>
            <div className="grid md:grid-cols-2 gap-3">
              {list.map((sk) => (
                <div
                  key={sk.student_skill_id}
                  onClick={() => onSelectSkill(sk.student_skill_id)}
                  className="p-3.5 rounded-xl border border-slate-200 hover:border-indigo-300 cursor-pointer transition space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-sm text-slate-900">{sk.name}</span>
                    <span className="text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                      {sk.proficiency}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500">
                    Status: {sk.evidence_status} • Confidence: {Math.round(sk.evidence_confidence * 100)}% •{' '}
                    Sources: {sk.sources.join(', ')}
                  </p>
                  {sk.explanation && <p className="text-xs text-slate-600">{sk.explanation}</p>}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Downstream Agent Payload Preview */}
      {gapPayload && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-2">
          <h3 className="font-bold text-sm text-slate-900">
            Skill Gap & Learning Path Agent Integration Output
          </h3>
          <p className="text-xs text-slate-500">
            Structured output exposed at <code>GET /api/skills/integration/gap-analysis</code> for downstream SkillBridge agents.
          </p>
          <pre className="p-3 rounded-xl bg-slate-900 text-slate-100 text-xs overflow-x-auto max-h-56">
            {JSON.stringify(gapPayload, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
