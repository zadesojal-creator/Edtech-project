import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Briefcase,
  CheckCircle2,
  Clock,
  FileCheck2,
  HelpCircle,
  RefreshCw,
  Send,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type { StudentDriveEntry } from '../types/eligibility';

const STATUS_BADGE: Record<string, string> = {
  ELIGIBLE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  NOT_ELIGIBLE: 'bg-rose-50 text-rose-700 border-rose-200',
  CONDITIONALLY_ELIGIBLE: 'bg-amber-50 text-amber-800 border-amber-200',
  INSUFFICIENT_DATA: 'bg-sky-50 text-sky-700 border-sky-200',
  PENDING_REVIEW: 'bg-purple-50 text-purple-700 border-purple-200',
  APPLICATION_CLOSED: 'bg-slate-100 text-slate-600 border-slate-300',
};

export function StudentEligibilityPage() {
  const [items, setItems] = useState<StudentDriveEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [appealDraft, setAppealDraft] = useState<Record<string, string>>({});
  const [appealUrl, setAppealUrl] = useState<Record<string, string>>({});
  const [docNoteDraft, setDocNoteDraft] = useState<Record<string, string>>({});
  const [docNameDraft, setDocNameDraft] = useState<Record<string, string>>({});

  const loadDrives = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<{ items: StudentDriveEntry[] }>('/api/eligibility/student/drives');
      setItems(res.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load placement drives');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDrives();
  }, [loadDrives]);

  async function handleCheckEligibility(driveId: string) {
    setBusyId(`eval-${driveId}`);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/eligibility/drives/${driveId}/evaluate`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      setNotice('Evaluated placement eligibility against active drive criteria.');
      await loadDrives();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not evaluate eligibility');
    } finally {
      setBusyId(null);
    }
  }

  async function handleSubmitAppeal(evalId: string) {
    const reason = (appealDraft[evalId] || '').trim();
    if (!reason) {
      setError('Enter an appeal justification referencing your verified records.');
      return;
    }
    setBusyId(`appeal-${evalId}`);
    setError(null);
    try {
      await apiRequest('/api/eligibility/appeals', {
        method: 'POST',
        body: JSON.stringify({
          evaluation_id: evalId,
          reason,
          supporting_evidence_url: (appealUrl[evalId] || '').trim() || null,
        }),
      });
      setNotice('Appeal submitted to T&P Administration for review.');
      setAppealDraft((d) => ({ ...d, [evalId]: '' }));
      await loadDrives();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Appeal submission failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handleRespondDocument(reqId: string) {
    const note = (docNoteDraft[reqId] || '').trim();
    if (!note) {
      setError('Provide a response note for the requested documents.');
      return;
    }
    setBusyId(`doc-${reqId}`);
    setError(null);
    try {
      await apiRequest(`/api/eligibility/reviews/${reqId}/respond`, {
        method: 'POST',
        body: JSON.stringify({
          response_note: note,
          document_name: (docNameDraft[reqId] || '').trim() || undefined,
        }),
      });
      setNotice('Submitted document update for T&P review.');
      await loadDrives();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Document response failed');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
            <Briefcase className="w-5 h-5 text-indigo-600" />
            Placement Drive Eligibility
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Transparent rule-by-rule eligibility checks using your persisted Academic Records, Skills, Verification Status, and Assessment scores.
          </p>
        </div>
        <button
          onClick={loadDrives}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-xs text-slate-500">
          Loading active placement drives...
        </div>
      ) : items.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
          <Briefcase className="w-9 h-9 text-slate-300 mx-auto" />
          <h2 className="text-sm font-bold text-slate-800">No Active Placement Drives Configured Yet</h2>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Once T&P Administrators or Recruiters publish and activate a placement drive rule set, you can check your criterion-by-criterion eligibility here.
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {items.map(({ drive, evaluation, appeal, review_requests }) => {
            const effStatus = evaluation?.effective_status;
            return (
              <div key={drive.id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-bold text-slate-900">
                        {drive.company_name} — {drive.role_title}
                      </h2>
                      <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600">
                        Rule v{drive.active_version}
                      </span>
                      {effStatus && (
                        <span
                          className={`px-2.5 py-0.5 rounded-full text-xs font-bold border ${
                            STATUS_BADGE[effStatus] || 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          {effStatus.replace(/_/g, ' ')}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      {drive.title}
                      {drive.application_deadline && (
                        <span className="inline-flex items-center gap-1 ml-3">
                          <Clock className="w-3 h-3" />
                          Deadline: {new Date(drive.application_deadline).toLocaleString()}
                        </span>
                      )}
                    </p>
                  </div>

                  <button
                    onClick={() => handleCheckEligibility(drive.id)}
                    disabled={busyId !== null}
                    className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold disabled:opacity-50"
                  >
                    {busyId === `eval-${drive.id}`
                      ? 'Evaluating...'
                      : evaluation
                      ? 'Re-evaluate Eligibility'
                      : 'Check My Eligibility'}
                  </button>
                </div>

                {evaluation && (
                  <div className="space-y-4 pt-2 border-t border-slate-100">
                    <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                      <p className="font-semibold text-slate-800">{evaluation.summary_explanation}</p>
                      {evaluation.has_admin_override && evaluation.override && (
                        <p className="text-indigo-700 font-semibold">
                          T&P Override Active: {evaluation.override.previous_status} → {evaluation.override.new_status} ({evaluation.override.reason})
                        </p>
                      )}
                    </div>

                    {/* Rule-by-rule Decision Table */}
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs text-left">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-2 pr-3">Criterion</th>
                            <th className="py-2 pr-3">Your Record</th>
                            <th className="py-2 pr-3">Drive Requirement</th>
                            <th className="py-2 pr-3">Result</th>
                            <th className="py-2">Explanation</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {evaluation.checklist.map((row) => {
                            const Icon =
                              row.result === 'PASS'
                                ? CheckCircle2
                                : row.result === 'FAIL'
                                ? XCircle
                                : row.result === 'INSUFFICIENT_DATA'
                                ? HelpCircle
                                : ShieldAlert;
                            const color =
                              row.result === 'PASS'
                                ? 'text-emerald-700'
                                : row.result === 'FAIL'
                                ? 'text-rose-700'
                                : row.result === 'INSUFFICIENT_DATA'
                                ? 'text-sky-700'
                                : 'text-amber-700';

                            return (
                              <tr key={row.rule_code}>
                                <td className="py-2 pr-3 font-semibold text-slate-800">{row.criterion}</td>
                                <td className="py-2 pr-3 text-slate-700">{row.student_value}</td>
                                <td className="py-2 pr-3 font-mono text-[11px] text-slate-600">{row.requirement}</td>
                                <td className={`py-2 pr-3 font-bold ${color}`}>
                                  <span className="inline-flex items-center gap-1">
                                    <Icon className="w-3.5 h-3.5" />
                                    {row.result}
                                  </span>
                                </td>
                                <td className="py-2 text-slate-600">{row.explanation}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    {/* Document Requests from T&P */}
                    {review_requests.length > 0 && (
                      <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 space-y-2 text-xs">
                        <p className="font-bold text-amber-900 flex items-center gap-1.5">
                          <FileCheck2 className="w-4 h-4" />
                          Requested Verification Documents
                        </p>
                        {review_requests.map((rq) => (
                          <div key={rq.id} className="bg-white p-3 rounded-lg border border-amber-200 space-y-2">
                            <p className="font-semibold text-slate-800">
                              Items: {rq.requested_items.join(', ')} ({rq.status})
                            </p>
                            <p className="text-slate-600">{rq.notes}</p>
                            {rq.status === 'OPEN' && (
                              <div className="flex flex-wrap gap-2">
                                <input
                                  value={docNameDraft[rq.id] ?? ''}
                                  onChange={(e) => setDocNameDraft((d) => ({ ...d, [rq.id]: e.target.value }))}
                                  placeholder="Document name (e.g. Official Transcript)"
                                  className="px-2.5 py-1.5 rounded-lg border border-slate-300"
                                />
                                <input
                                  value={docNoteDraft[rq.id] ?? ''}
                                  onChange={(e) => setDocNoteDraft((d) => ({ ...d, [rq.id]: e.target.value }))}
                                  placeholder="Clarification / document reference..."
                                  className="flex-1 px-2.5 py-1.5 rounded-lg border border-slate-300"
                                />
                                <button
                                  onClick={() => handleRespondDocument(rq.id)}
                                  className="px-3 py-1.5 rounded-lg bg-amber-600 text-white font-semibold"
                                >
                                  Submit Response
                                </button>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Appeal Status or Submit Appeal */}
                    {appeal ? (
                      <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-xs">
                        <strong>Appeal Status ({appeal.status}):</strong> {appeal.reason}
                        {appeal.decision_reason && <span className="ml-2 text-slate-700">— T&P Note: {appeal.decision_reason}</span>}
                      </div>
                    ) : (
                      evaluation.effective_status !== 'ELIGIBLE' &&
                      evaluation.effective_status !== 'APPLICATION_CLOSED' && (
                        <div className="flex flex-wrap gap-2 pt-2 border-t border-slate-100 text-xs">
                          <input
                            value={appealDraft[evaluation.evaluation_id] ?? ''}
                            onChange={(e) =>
                              setAppealDraft((d) => ({ ...d, [evaluation.evaluation_id]: e.target.value }))
                            }
                            placeholder="Dispute or request review with supporting context..."
                            className="flex-1 min-w-[220px] px-3 py-2 rounded-xl border border-slate-300"
                          />
                          <input
                            value={appealUrl[evaluation.evaluation_id] ?? ''}
                            onChange={(e) =>
                              setAppealUrl((d) => ({ ...d, [evaluation.evaluation_id]: e.target.value }))
                            }
                            placeholder="Optional evidence URL"
                            className="px-3 py-2 rounded-xl border border-slate-300"
                          />
                          <button
                            onClick={() => handleSubmitAppeal(evaluation.evaluation_id)}
                            disabled={busyId !== null}
                            className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-slate-900 text-white font-semibold hover:bg-slate-800"
                          >
                            <Send className="w-3.5 h-3.5" />
                            Submit Appeal
                          </button>
                        </div>
                      )
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
