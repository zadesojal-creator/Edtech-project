import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  KeyRound,
  RefreshCw,
  Send,
  Upload,
  XCircle,
} from 'lucide-react';
import { apiRequest, downloadPdf } from '../api/client';
import { PlatformBadge } from '../components/PlatformBadge';
import { ShowcaseBadge, StatusBadge } from '../components/StatusBadge';
import type { IndividualProfileReport } from '../types/verification';

interface ProfileDetailPageProps {
  profileId: string;
  onBack: () => void;
  onRefreshParent: () => void;
}

export function ProfileDetailPage({
  profileId,
  onBack,
  onRefreshParent,
}: ProfileDetailPageProps) {
  const [report, setReport] = useState<IndividualProfileReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Ownership challenge state
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [challengeInstructions, setChallengeInstructions] = useState<string | null>(null);

  // Authorized evidence JSON upload state
  const [showEvidenceForm, setShowEvidenceForm] = useState(false);
  const [evidenceJson, setEvidenceJson] = useState(
    '{\n  "total_solved": 180,\n  "easy_solved": 70,\n  "medium_solved": 85,\n  "hard_solved": 25,\n  "contest_rating": 1620,\n  "recent_submissions_30d": 12\n}'
  );

  // Appeal state
  const [showAppealForm, setShowAppealForm] = useState(false);
  const [appealReason, setAppealReason] = useState('');
  const [appealEvidenceUrl, setAppealEvidenceUrl] = useState('');

  async function loadReport() {
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<IndividualProfileReport>(
        `/api/verification/profiles/${profileId}/report`
      );
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load profile report.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadReport();
  }, [profileId]);

  async function handleRecheck() {
    setActionBusy(true);
    setNotice(null);
    setError(null);
    try {
      await apiRequest(`/api/verification/profiles/${profileId}/recheck`, { method: 'POST' });
      await loadReport();
      onRefreshParent();
      setNotice('Re-verification completed.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Re-verification failed.');
    } finally {
      setActionBusy(false);
    }
  }

  async function handleGenerateChallenge() {
    setActionBusy(true);
    setError(null);
    try {
      const res = await apiRequest<{
        challenge_token: string;
        instructions: string;
      }>(`/api/profiles/${profileId}/ownership-challenge`, { method: 'POST' });
      setChallengeToken(res.challenge_token);
      setChallengeInstructions(res.instructions);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not generate challenge token.');
    } finally {
      setActionBusy(false);
    }
  }

  async function handleSaveEvidence(e: React.FormEvent) {
    e.preventDefault();
    setActionBusy(true);
    setError(null);
    try {
      const parsed = JSON.parse(evidenceJson);
      await apiRequest(`/api/profiles/${profileId}/authorized-evidence`, {
        method: 'POST',
        body: JSON.stringify({ evidence: parsed }),
      });
      setShowEvidenceForm(false);
      setNotice('Authorized evidence saved. Triggering re-verification...');
      await handleRecheck();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid JSON or upload failed.');
      setActionBusy(false);
    }
  }

  async function handleSubmitAppeal(e: React.FormEvent) {
    e.preventDefault();
    setActionBusy(true);
    setError(null);
    try {
      await apiRequest(`/api/verification/profiles/${profileId}/appeal`, {
        method: 'POST',
        body: JSON.stringify({
          reason: appealReason,
          supporting_evidence_url: appealEvidenceUrl || null,
        }),
      });
      setShowAppealForm(false);
      setAppealReason('');
      setNotice('Appeal submitted to Training & Placement Administrator for manual review.');
      await loadReport();
      onRefreshParent();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit appeal.');
    } finally {
      setActionBusy(false);
    }
  }

  if (loading) {
    return <div className="p-8 text-sm text-slate-500">Loading profile verification report...</div>;
  }

  if (!report) {
    return (
      <div className="p-6 bg-white rounded-2xl border border-rose-200 text-rose-700 text-sm">
        {error || 'Profile report unavailable.'}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          onClick={onBack}
          className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Overview
        </button>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() =>
              downloadPdf(
                `/api/verification/profiles/${profileId}/report/pdf`,
                `skillbridge_${report.platform}_${report.username || 'profile'}.pdf`
              )
            }
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <Download className="w-4 h-4" />
            Export PDF
          </button>
          <button
            onClick={() => setShowAppealForm(!showAppealForm)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-orange-300 bg-orange-50 hover:bg-orange-100 text-xs font-semibold text-orange-800"
          >
            <Send className="w-3.5 h-3.5" />
            Request T&P Review
          </button>
          <button
            onClick={handleRecheck}
            disabled={actionBusy}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${actionBusy ? 'animate-spin' : ''}`} />
            Re-Verify Profile
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}
      {notice && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">
          {notice}
        </div>
      )}

      {/* Header Summary Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-3">
              <PlatformBadge platform={report.platform} />
              <StatusBadge status={report.final_status} />
              <ShowcaseBadge
                canShowcase={report.recruiter_showcase.can_showcase}
                label={report.recruiter_showcase.visibility_label}
              />
            </div>
            <p className="text-sm text-slate-600 pt-1">
              Handle: <span className="font-mono font-semibold text-slate-900">{report.username || 'N/A'}</span> •{' '}
              <a
                href={report.normalized_url}
                target="_blank"
                rel="noreferrer"
                className="text-indigo-600 hover:underline"
              >
                {report.normalized_url}
              </a>
            </p>
            <p className="text-xs text-slate-500">
              Rule Version: v{report.rule_version} • Last Verified:{' '}
              {report.last_verified_at ? new Date(report.last_verified_at).toLocaleString() : 'Never'}
            </p>
          </div>

          <div className="flex items-center gap-6 bg-slate-50 rounded-xl px-5 py-3 border border-slate-200">
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Score</p>
              <p className="text-2xl font-bold text-slate-900">
                {report.verification_score !== null ? `${report.verification_score}` : 'N/A'}
                <span className="text-sm font-normal text-slate-500">/100</span>
              </p>
            </div>
            <div className="h-8 w-px bg-slate-200" />
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Coverage</p>
              <p className="text-2xl font-bold text-indigo-600">{report.evidence_coverage}%</p>
            </div>
            <div className="h-8 w-px bg-slate-200" />
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Level</p>
              <p className="text-2xl font-bold text-slate-900">L{report.verification_level}</p>
            </div>
          </div>
        </div>

        <div className="mt-4 p-4 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-700">
          <span className="font-semibold text-slate-900">Score & Status Explanation: </span>
          {report.verification_explanation}
        </div>
      </div>

      {/* Appeal Modal/Form */}
      {showAppealForm && (
        <form
          onSubmit={handleSubmitAppeal}
          className="bg-white rounded-2xl border border-orange-200 p-5 shadow-xs space-y-3"
        >
          <h3 className="font-bold text-sm text-slate-900">Submit Appeal / Request T&P Manual Review</h3>
          <textarea
            required
            rows={3}
            value={appealReason}
            onChange={(e) => setAppealReason(e.target.value)}
            placeholder="Explain context (e.g., private internships, dual-degree year, ownership proof)..."
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
          <input
            type="url"
            value={appealEvidenceUrl}
            onChange={(e) => setAppealEvidenceUrl(e.target.value)}
            placeholder="Optional supporting evidence URL (e.g., certificate link)"
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowAppealForm(false)}
              className="px-3 py-1.5 text-xs font-semibold text-slate-600"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={actionBusy}
              className="px-4 py-1.5 rounded-lg bg-orange-600 text-white text-xs font-semibold"
            >
              Submit Review Request
            </button>
          </div>
        </form>
      )}

      {/* Ownership & Authorized Evidence Grid */}
      <div className="grid md:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-bold text-sm text-slate-900">Account Ownership Verification</h3>
            <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700">
              {report.ownership.status}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Method: <span className="font-medium text-slate-700">{report.ownership.method || 'NONE'}</span>
          </p>
          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              onClick={handleGenerateChallenge}
              disabled={actionBusy}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 text-xs font-semibold hover:bg-indigo-100"
            >
              <KeyRound className="w-3.5 h-3.5" />
              Generate Ownership Token
            </button>
            <button
              type="button"
              onClick={() => setShowEvidenceForm(!showEvidenceForm)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50"
            >
              <Upload className="w-3.5 h-3.5" />
              Submit Authorized Export
            </button>
          </div>
          {challengeToken && (
            <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-xs space-y-1">
              <p className="font-semibold text-indigo-900">
                Token: <span className="font-mono select-all">{challengeToken}</span>
              </p>
              <p className="text-indigo-700">{challengeInstructions}</p>
            </div>
          )}
          {showEvidenceForm && (
            <form onSubmit={handleSaveEvidence} className="space-y-2 pt-2">
              <label className="block text-xs font-semibold text-slate-700">
                Authorized Platform Export JSON (used when official API is unavailable)
              </label>
              <textarea
                rows={5}
                value={evidenceJson}
                onChange={(e) => setEvidenceJson(e.target.value)}
                className="w-full p-2.5 rounded-xl border border-slate-300 font-mono text-xs"
              />
              <button
                type="submit"
                disabled={actionBusy}
                className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
              >
                Save & Re-Verify
              </button>
            </form>
          )}
        </div>

        {/* Mandatory Conditions Checklist */}
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <h3 className="font-bold text-sm text-slate-900">Mandatory VERIFIED Gate Checks</h3>
          {Object.keys(report.mandatory_checks || {}).length === 0 ? (
            <p className="text-xs text-slate-500">Run live verification to evaluate mandatory checks.</p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {Object.entries(report.mandatory_checks).map(([k, passed]) => (
                <div
                  key={k}
                  className={`flex items-center gap-2 px-3 py-2 rounded-xl border text-xs font-medium ${
                    passed
                      ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                      : 'bg-rose-50 border-rose-200 text-rose-700'
                  }`}
                >
                  {passed ? (
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                  ) : (
                    <XCircle className="w-4 h-4 shrink-0" />
                  )}
                  <span className="capitalize">{k.replaceAll('_', ' ')}</span>
                </div>
              ))}
            </div>
          )}
          <div className="text-xs text-slate-500 pt-1">
            Recruiter Policy: {report.recruiter_showcase.policy_reason}
          </div>
        </div>
      </div>

      {/* Anomalies */}
      {report.suspicious_indicators.length > 0 && (
        <div className="bg-orange-50 rounded-2xl border border-orange-200 p-5 space-y-2">
          <div className="flex items-center gap-2 font-bold text-sm text-orange-900">
            <AlertTriangle className="w-4 h-4" />
            Indicators Requiring T&P Review
          </div>
          {report.suspicious_indicators.map((a) => (
            <div key={a.id} className="text-xs text-orange-800 bg-white/70 p-3 rounded-xl border border-orange-200">
              <span className="font-semibold">[{a.severity}] {a.anomaly_code}:</span> {a.description}
            </div>
          ))}
        </div>
      )}

      {/* Metrics Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200">
          <h3 className="font-bold text-sm text-slate-900">
            Evidence Metrics ({report.collected_metrics.length} collected, {report.missing_metrics.length} unavailable/null)
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                <th className="py-2.5 px-4">Metric</th>
                <th className="py-2.5 px-4">Value</th>
                <th className="py-2.5 px-4">Normalized Score</th>
                <th className="py-2.5 px-4">Evidence Source</th>
                <th className="py-2.5 px-4">Confidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {report.collected_metrics.map((m) => (
                <tr key={m.metric_name}>
                  <td className="py-3 px-4 font-medium text-slate-800 capitalize">
                    {m.metric_name.replaceAll('_', ' ')}
                  </td>
                  <td className="py-3 px-4 font-mono text-xs text-slate-700">
                    {m.metric_value} {m.metric_unit}
                  </td>
                  <td className="py-3 px-4 font-semibold text-indigo-700">
                    {m.normalized_score !== null ? `${m.normalized_score}/100` : 'N/A'}
                  </td>
                  <td className="py-3 px-4 text-xs text-slate-600">{m.evidence_source}</td>
                  <td className="py-3 px-4 text-xs text-slate-600">{Math.round(m.confidence * 100)}%</td>
                </tr>
              ))}
              {report.missing_metrics.map((m) => (
                <tr key={m.metric_name} className="bg-slate-50/60">
                  <td className="py-3 px-4 font-medium text-slate-500 capitalize">
                    {m.metric_name.replaceAll('_', ' ')}
                  </td>
                  <td className="py-3 px-4 font-mono text-xs text-slate-400">null (unavailable)</td>
                  <td className="py-3 px-4 text-xs text-slate-400">Excluded from denominator</td>
                  <td className="py-3 px-4 text-xs text-slate-400">{m.evidence_source}</td>
                  <td className="py-3 px-4 text-xs text-slate-400">0%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {report.recommendations.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <h3 className="font-bold text-sm text-slate-900 mb-2">Recommendations</h3>
          <ul className="list-disc pl-5 space-y-1 text-sm text-slate-600">
            {report.recommendations.map((rec, i) => (
              <li key={i}>{rec}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
