import { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardPaste,
  Play,
  Plus,
  Trash2,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import { PlatformBadge } from '../components/PlatformBadge';
import type { DetectedUrlResult } from '../types/verification';

interface AddProfilesPageProps {
  existingUrls: string[];
  onSubmitted: (runId?: string, profileIds?: string[]) => void;
}

export function AddProfilesPage({ existingUrls, onSubmitted }: AddProfilesPageProps) {
  const [rows, setRows] = useState<string[]>(['']);
  const [bulkText, setBulkText] = useState('');
  const [showBulk, setShowBulk] = useState(false);
  const [detections, setDetections] = useState<Record<number, DetectedUrlResult>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  function addRow() {
    setRows((prev) => [...prev, '']);
  }

  function removeRow(index: number) {
    setRows((prev) => (prev.length <= 1 ? [''] : prev.filter((_, i) => i !== index)));
    setDetections((prev) => {
      const next: Record<number, DetectedUrlResult> = {};
      Object.entries(prev).forEach(([k, v]) => {
        const idx = Number(k);
        if (idx < index) next[idx] = v;
        else if (idx > index) next[idx - 1] = v;
      });
      return next;
    });
  }

  function updateRow(index: number, value: string) {
    setRows((prev) => prev.map((r, i) => (i === index ? value : r)));
  }

  async function detectUrls(urlList: string[]) {
    const nonEmpty = urlList.map((u, idx) => ({ u: u.trim(), idx })).filter((x) => x.u.length > 0);
    if (nonEmpty.length === 0) return;
    try {
      const res = await apiRequest<{ results: DetectedUrlResult[] }>('/api/profiles/detect', {
        method: 'POST',
        body: JSON.stringify({ urls: nonEmpty.map((x) => x.u) }),
      });
      const mapped: Record<number, DetectedUrlResult> = {};
      res.results.forEach((r, i) => {
        mapped[nonEmpty[i].idx] = r;
      });
      setDetections(mapped);
    } catch {
      // Non-blocking preview
    }
  }

  function applyBulkPaste() {
    const parsed = bulkText
      .split(/[\n,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (parsed.length === 0) return;
    const merged = [...rows.filter((r) => r.trim().length > 0), ...parsed];
    setRows(merged);
    setBulkText('');
    setShowBulk(false);
    detectUrls(merged);
  }

  async function handleSubmitAll(runImmediately: boolean) {
    setError(null);
    setFeedback(null);
    const cleaned = rows.map((r) => r.trim()).filter(Boolean);
    if (cleaned.length === 0) {
      setError('Enter at least one external profile URL.');
      return;
    }

    setSubmitting(true);
    try {
      const submitRes = await apiRequest<{
        submitted: Array<{ id: string }>;
        skipped_duplicates: Array<{ url: string; reason: string }>;
        rejected: Array<{ url: string; reason: string }>;
      }>('/api/profiles/submit', {
        method: 'POST',
        body: JSON.stringify({ urls: cleaned, run_immediately: false }),
      });

      const submittedIds = submitRes.submitted.map((s) => s.id);
      if (submitRes.rejected.length > 0 && submittedIds.length === 0) {
        setError(submitRes.rejected.map((r) => `${r.url}: ${r.reason}`).join(' | '));
        setSubmitting(false);
        return;
      }

      if (runImmediately && submittedIds.length > 0) {
        const runRes = await apiRequest<{ run_id: string }>('/api/verification/run', {
          method: 'POST',
          body: JSON.stringify({ profile_ids: submittedIds, sync: false }),
        });
        onSubmitted(runRes.run_id, submittedIds);
      } else {
        setFeedback(
          `Submitted ${submittedIds.length} profile(s). Skipped duplicates: ${submitRes.skipped_duplicates.length}. Rejected: ${submitRes.rejected.length}.`
        );
        onSubmitted(undefined, submittedIds);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Submission failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Add External Profiles
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Submit any number of GitHub, Codeforces, LeetCode, Kaggle, CodeChef, HackerRank, LinkedIn, or portfolio URLs.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowBulk(!showBulk)}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
        >
          <ClipboardPaste className="w-4 h-4" />
          Bulk Paste URLs
        </button>
      </div>

      {showBulk && (
        <div className="bg-white rounded-2xl border border-indigo-200 p-4 space-y-3 shadow-xs">
          <label className="block text-xs font-semibold text-slate-700">
            Paste any number of URLs (one per line or comma-separated)
          </label>
          <textarea
            rows={4}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder={'https://github.com/username\nhttps://codeforces.com/profile/handle\nhttps://leetcode.com/u/username'}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono focus:ring-2 focus:ring-indigo-500 outline-none"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowBulk(false)}
              className="px-3 py-1.5 text-xs font-semibold text-slate-600"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={applyBulkPaste}
              className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
            >
              Add URLs to List
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {feedback && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm flex items-start gap-2">
          <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{feedback}</span>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
        {rows.map((val, idx) => {
          const det = detections[idx];
          const alreadyExists =
            det?.normalized_url && existingUrls.includes(det.normalized_url);

          return (
            <div key={idx} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50 space-y-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-slate-400 w-6 text-center">#{idx + 1}</span>
                <input
                  type="url"
                  value={val}
                  onChange={(e) => updateRow(idx, e.target.value)}
                  onBlur={() => detectUrls(rows)}
                  placeholder="https://github.com/username"
                  className="flex-1 px-3.5 py-2 rounded-lg border border-slate-300 bg-white text-sm focus:ring-2 focus:ring-indigo-500 outline-none"
                />
                <button
                  type="button"
                  onClick={() => removeRow(idx)}
                  title="Remove URL"
                  className="p-2 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>

              {det && (
                <div className="pl-8 flex flex-wrap items-center gap-3 text-xs">
                  {det.valid ? (
                    <>
                      <PlatformBadge platform={det.platform} />
                      {det.username && (
                        <span className="px-2 py-0.5 rounded bg-slate-200/70 text-slate-700 font-mono">
                          @{det.username}
                        </span>
                      )}
                      {!det.supported && (
                        <span className="px-2 py-0.5 rounded bg-purple-100 text-purple-700 font-medium">
                          Unsupported domain (Generic verifier)
                        </span>
                      )}
                      {(det.duplicate_in_batch || alreadyExists) && (
                        <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-medium">
                          Duplicate URL detected
                        </span>
                      )}
                    </>
                  ) : (
                    <span className="text-rose-600 font-medium">{det.reason}</span>
                  )}
                </div>
              )}
            </div>
          );
        })}

        <div className="pt-2 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={addRow}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-sm font-semibold text-slate-700"
            >
              <Plus className="w-4 h-4" />
              Add Another URL
            </button>
            <button
              type="button"
              onClick={() => detectUrls(rows)}
              className="px-3.5 py-2 rounded-xl text-sm font-semibold text-indigo-700 hover:bg-indigo-50"
            >
              Detect Platforms
            </button>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              disabled={submitting}
              onClick={() => handleSubmitAll(false)}
              className="px-4 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-sm font-semibold text-slate-700 disabled:opacity-50"
            >
              Save Pending
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => handleSubmitAll(true)}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold shadow-xs disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              {submitting ? 'Submitting...' : 'Submit & Verify All'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
