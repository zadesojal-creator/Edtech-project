import { useEffect, useState } from 'react';
import { CheckCircle2, Clock, Loader2, XCircle } from 'lucide-react';
import { apiRequest } from '../api/client';
import { PlatformBadge } from '../components/PlatformBadge';
import { StatusBadge } from '../components/StatusBadge';
import type { StudentPlatformProfile, VerificationRunStatus } from '../types/verification';

interface VerificationProgressPageProps {
  runId: string | null;
  profiles: StudentPlatformProfile[];
  onRefreshProfiles: () => void;
  onSelectProfile: (profileId: string) => void;
}

const STAGES = [
  { key: 'WAITING', label: 'Waiting' },
  { key: 'DETECTING_PLATFORM', label: 'Detecting Platform' },
  { key: 'COLLECTING_EVIDENCE', label: 'Collecting Evidence' },
  { key: 'ANALYZING', label: 'Analyzing' },
  { key: 'SCORING', label: 'Scoring' },
  { key: 'COMPLETED', label: 'Completed' },
];

export function VerificationProgressPage({
  runId,
  profiles,
  onRefreshProfiles,
  onSelectProfile,
}: VerificationProgressPageProps) {
  const [runStatus, setRunStatus] = useState<VerificationRunStatus | null>(null);

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    let timer: number | undefined;

    const poll = async () => {
      try {
        const res = await apiRequest<VerificationRunStatus>(`/api/verification/status/${runId}`);
        if (cancelled) return;
        setRunStatus(res);
        if (res.status === 'COMPLETED') {
          onRefreshProfiles();
        } else {
          timer = window.setTimeout(poll, 1200);
        }
      } catch {
        // ignore transient error
      }
    };

    poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [runId, onRefreshProfiles]);

  const profileMap = new Map(profiles.map((p) => [p.id, p]));
  const displayIds = runStatus
    ? Object.keys(runStatus.profile_progress)
    : profiles.map((p) => p.id);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Verification Progress
          </h1>
          <p className="text-sm text-slate-500">
            Real-time multi-stage verification pipeline with bounded concurrency.
          </p>
        </div>
        {runStatus && (
          <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-700 text-xs font-semibold">
            {runStatus.status !== 'COMPLETED' ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
            )}
            Run: {runStatus.completed_profiles}/{runStatus.total_profiles} completed
          </span>
        )}
      </div>

      <div className="space-y-4">
        {displayIds.map((pid) => {
          const p = profileMap.get(pid);
          const prog = runStatus?.profile_progress?.[pid];
          const stage = prog?.stage || p?.processing_stage || 'WAITING';
          const status = prog?.status || p?.verification_status || 'PENDING';
          const failed = stage === 'FAILED';
          const activeIndex = STAGES.findIndex((s) => s.key === stage);

          return (
            <div
              key={pid}
              className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <PlatformBadge platform={p?.platform} />
                  <div>
                    <p className="text-sm font-semibold text-slate-800">
                      {p?.username || p?.normalized_url || pid}
                    </p>
                    <p className="text-xs text-slate-500">{p?.normalized_url}</p>
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <StatusBadge status={status} />
                  {p && (
                    <button
                      onClick={() => onSelectProfile(p.id)}
                      className="text-xs font-semibold text-indigo-600 hover:underline"
                    >
                      Inspect Report
                    </button>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
                {STAGES.map((st, i) => {
                  const done = !failed && (stage === 'COMPLETED' || i < activeIndex);
                  const current = !failed && i === activeIndex && stage !== 'COMPLETED';
                  return (
                    <div
                      key={st.key}
                      className={`px-2.5 py-2 rounded-xl border text-xs flex items-center gap-1.5 ${
                        done
                          ? 'bg-emerald-50 border-emerald-200 text-emerald-800 font-semibold'
                          : current
                          ? 'bg-indigo-50 border-indigo-300 text-indigo-800 font-semibold'
                          : failed && i === STAGES.length - 1
                          ? 'bg-rose-50 border-rose-200 text-rose-700 font-semibold'
                          : 'bg-slate-50 border-slate-200 text-slate-400'
                      }`}
                    >
                      {done ? (
                        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                      ) : current ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                      ) : failed && i === STAGES.length - 1 ? (
                        <XCircle className="w-3.5 h-3.5 shrink-0" />
                      ) : (
                        <Clock className="w-3.5 h-3.5 shrink-0" />
                      )}
                      <span className="truncate">{st.label}</span>
                    </div>
                  );
                })}
              </div>

              {prog?.error && (
                <p className="text-xs text-rose-600 bg-rose-50 p-2 rounded-lg">{prog.error}</p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
