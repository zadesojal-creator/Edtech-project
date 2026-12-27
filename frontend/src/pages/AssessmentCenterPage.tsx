import { useCallback, useEffect, useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertCircle,
  Award,
  CheckCircle2,
  Clock,
  Code2,
  Flag,
  MessageSquare,
  Play,
  RefreshCw,
  Send,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type {
  AssessmentAnalyticsData,
  AssessmentAttemptDetail,
  AssessmentCatalogItem,
  AssessmentHistoryItem,
  AssessmentResultsPayload,
  CodingSubmissionItem,
  ExecutionCapability,
} from '../types/assessment';

interface AssessmentCenterPageProps {
  onRefreshSkillProfile?: () => void;
}

export function AssessmentCenterPage({ onRefreshSkillProfile }: AssessmentCenterPageProps) {
  const [catalog, setCatalog] = useState<AssessmentCatalogItem[]>([]);
  const [capability, setCapability] = useState<ExecutionCapability | null>(null);
  const [activeAttempts, setActiveAttempts] = useState<AssessmentAttemptDetail[]>([]);
  const [history, setHistory] = useState<AssessmentHistoryItem[]>([]);
  const [analytics, setAnalytics] = useState<AssessmentAnalyticsData | null>(null);

  const [currentAttempt, setCurrentAttempt] = useState<AssessmentAttemptDetail | null>(null);
  const [resultsView, setResultsView] = useState<AssessmentResultsPayload | null>(null);
  const [currentQIdx, setCurrentQIdx] = useState(0);
  const [confirmSubmitOpen, setConfirmSubmitOpen] = useState(false);

  // Coding editor state
  const [activeProblemIdx, setActiveProblemIdx] = useState(0);
  const [codeLanguage, setCodeLanguage] = useState<string>('cpp');
  const [codeDrafts, setCodeDrafts] = useState<Record<string, string>>({});
  const [latestRun, setLatestRun] = useState<CodingSubmissionItem | null>(null);

  // Interview response drafts
  const [interviewDrafts, setInterviewDrafts] = useState<Record<string, string>>({});

  // Countdown state
  const [secondsLeft, setSecondsLeft] = useState<number>(0);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadHub = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [avail, hist, ana] = await Promise.all([
        apiRequest<{
          catalog: AssessmentCatalogItem[];
          coding_execution_capability: ExecutionCapability;
          active_attempts: AssessmentAttemptDetail[];
        }>('/api/assessments/available'),
        apiRequest<{ history: AssessmentHistoryItem[] }>('/api/assessments/history'),
        apiRequest<AssessmentAnalyticsData>('/api/assessments/analytics'),
      ]);
      setCatalog(avail.catalog);
      setCapability(avail.coding_execution_capability);
      setActiveAttempts(avail.active_attempts || []);
      setHistory(hist.history || []);
      setAnalytics(ana);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load assessment center');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadHub();
  }, [loadHub]);

  // Countdown timer synced to server-provided seconds_remaining
  useEffect(() => {
    if (!currentAttempt || currentAttempt.status !== 'IN_PROGRESS') return;
    setSecondsLeft(currentAttempt.seconds_remaining || 0);
    const id = window.setInterval(() => {
      setSecondsLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(id);
  }, [currentAttempt?.id, currentAttempt?.status]);

  function openAttemptRunner(attempt: AssessmentAttemptDetail) {
    setResultsView(null);
    setCurrentAttempt(attempt);
    setCurrentQIdx(0);
    setActiveProblemIdx(0);
    setLatestRun(null);

    if (attempt.coding_problems) {
      const drafts: Record<string, string> = {};
      attempt.coding_problems.forEach((p) => {
        drafts[`${p.problem_id}:cpp`] = p.starter_code?.cpp || '';
        drafts[`${p.problem_id}:python`] = p.starter_code?.python || '';
        drafts[`${p.problem_id}:javascript`] = p.starter_code?.javascript || '';
      });
      setCodeDrafts(drafts);
    }
    if (attempt.interview_session) {
      const idrafts: Record<string, string> = {};
      attempt.interview_session.questions.forEach((q) => {
        if (q.student_response) idrafts[q.question_id] = q.student_response;
      });
      setInterviewDrafts(idrafts);
    }
  }

  async function handleStartAssessment(assessmentType: string) {
    setBusy(`start-${assessmentType}`);
    setError(null);
    setNotice(null);
    try {
      const attempt = await apiRequest<AssessmentAttemptDetail>('/api/assessments/generate', {
        method: 'POST',
        body: JSON.stringify({ assessment_type: assessmentType }),
      });
      openAttemptRunner(attempt);
      setNotice(`Started ${attempt.title} (${attempt.difficulty_selected} adaptive mode).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start assessment');
    } finally {
      setBusy(null);
    }
  }

  async function handleSaveMcq(questionId: string, optionIdx: number | null, markReview?: boolean) {
    if (!currentAttempt) return;
    // Optimistic local state update
    setCurrentAttempt((prev) => {
      if (!prev || !prev.questions) return prev;
      return {
        ...prev,
        questions: prev.questions.map((q) =>
          q.question_id === questionId
            ? {
                ...q,
                selected_option_index: optionIdx !== null ? optionIdx : q.selected_option_index,
                is_marked_for_review: markReview !== undefined ? markReview : q.is_marked_for_review,
              }
            : q
        ),
      };
    });

    try {
      await apiRequest(`/api/assessments/attempts/${currentAttempt.id}/responses`, {
        method: 'PUT',
        body: JSON.stringify({
          question_id: questionId,
          selected_option_index: optionIdx,
          is_marked_for_review: markReview,
        }),
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Autosave failed');
    }
  }

  async function handleSubmitMcq() {
    if (!currentAttempt) return;
    setBusy('submit-mcq');
    setError(null);
    try {
      const res = await apiRequest<AssessmentResultsPayload>(
        `/api/assessments/attempts/${currentAttempt.id}/submit`,
        { method: 'POST' }
      );
      setConfirmSubmitOpen(false);
      setCurrentAttempt(null);
      setResultsView(res);
      onRefreshSkillProfile?.();
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Submission failed');
    } finally {
      setBusy(null);
    }
  }

  async function handleRunCoding(problemId: string, isSampleRun: boolean) {
    if (!currentAttempt) return;
    const draftKey = `${problemId}:${codeLanguage}`;
    const code = codeDrafts[draftKey] || codeDrafts[problemId] || '';
    if (!code.trim()) {
      setError('Source code cannot be empty.');
      return;
    }
    setBusy(isSampleRun ? 'sample-run' : 'code-submit');
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{
        submission: CodingSubmissionItem;
        attempt_status: string;
        attempt_total_score: number | null;
      }>(`/api/assessments/attempts/${currentAttempt.id}/coding/submit`, {
        method: 'POST',
        body: JSON.stringify({
          problem_id: problemId,
          language: codeLanguage,
          source_code: code,
          is_sample_run: isSampleRun,
        }),
      });
      setLatestRun(res.submission);
      // Refresh attempt state cleanly
      const updated = await apiRequest<AssessmentAttemptDetail>(
        `/api/assessments/attempts/${currentAttempt.id}`
      );
      setCurrentAttempt(updated);
      if (!isSampleRun) {
        onRefreshSkillProfile?.();
        setNotice(
          `Submitted solution: ${res.submission.status} (${res.submission.passed_count}/${res.submission.total_count} cases passed, ${res.submission.score}/${res.submission.max_score}).`
        );
        if (updated.status === 'SUBMITTED') {
          await loadHub();
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Code execution failed');
    } finally {
      setBusy(null);
    }
  }

  async function handleSubmitInterviewAnswer(questionId: string) {
    if (!currentAttempt) return;
    const text = (interviewDrafts[questionId] || '').trim();
    if (!text) {
      setError('Enter your technical response before evaluating.');
      return;
    }
    setBusy(`iv-${questionId}`);
    setError(null);
    try {
      await apiRequest(`/api/assessments/attempts/${currentAttempt.id}/interview/respond`, {
        method: 'POST',
        body: JSON.stringify({ question_id: questionId, student_response: text }),
      });
      const updated = await apiRequest<AssessmentAttemptDetail>(
        `/api/assessments/attempts/${currentAttempt.id}`
      );
      setCurrentAttempt(updated);
      setNotice('Response evaluated against 6-criterion technical rubric.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not evaluate response');
    } finally {
      setBusy(null);
    }
  }

  async function handleFinalizeInterview() {
    if (!currentAttempt) return;
    setBusy('iv-final');
    setError(null);
    try {
      const res = await apiRequest<AssessmentResultsPayload>(
        `/api/assessments/attempts/${currentAttempt.id}/interview/evaluate`,
        { method: 'POST' }
      );
      setCurrentAttempt(null);
      setResultsView(res);
      onRefreshSkillProfile?.();
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not finalize interview');
    } finally {
      setBusy(null);
    }
  }

  async function handleViewResult(attemptId: string) {
    setBusy(`res-${attemptId}`);
    setError(null);
    try {
      const res = await apiRequest<AssessmentResultsPayload>(
        `/api/assessments/attempts/${attemptId}/results`
      );
      setCurrentAttempt(null);
      setResultsView(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load results');
    } finally {
      setBusy(null);
    }
  }

  async function handleRequestReassessment(attemptId: string) {
    setBusy(`reassess-${attemptId}`);
    setError(null);
    try {
      const newAttempt = await apiRequest<AssessmentAttemptDetail>(
        `/api/assessments/attempts/${attemptId}/reassess`,
        { method: 'POST' }
      );
      openAttemptRunner(newAttempt);
      setNotice('Generated adaptive reassessment targeting prior weak topics.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not request reassessment');
    } finally {
      setBusy(null);
    }
  }

  function formatTimer(sec: number) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  // -----------------------------------------------------------------------
  // 1. Active Results View
  // -----------------------------------------------------------------------
  if (resultsView) {
    const { attempt, result, sections } = resultsView;
    return (
      <div className="space-y-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              {result.assessment_type.replace('_', ' ')} RESULTS
            </p>
            <h1 className="text-xl font-bold text-slate-900 mt-0.5">{attempt.title}</h1>
            <p className="text-xs text-slate-500 mt-1">{result.feedback_summary}</p>
          </div>
          <div className="flex items-center gap-2">
            {result.needs_reassessment && (
              <button
                onClick={() => handleRequestReassessment(attempt.id)}
                className="px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold"
              >
                Request Reassessment
              </button>
            )}
            <button
              onClick={() => setResultsView(null)}
              className="px-4 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Back to Assessment Hub
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Total Score</p>
            <p className="text-2xl font-bold text-indigo-600 mt-1">
              {result.score} / {result.max_score}
            </p>
            <p className="text-xs text-slate-500 mt-1">{result.percentage}% overall</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Accuracy / Mode</p>
            <p className="text-2xl font-bold text-slate-900 mt-1">
              {result.accuracy_pct !== null ? `${result.accuracy_pct}%` : 'N/A'}
            </p>
            <p className="text-xs text-slate-500 mt-1">Difficulty: {attempt.difficulty_selected}</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Time Taken</p>
            <p className="text-2xl font-bold text-slate-900 mt-1">{Math.round(result.time_taken_seconds / 60)}m {result.time_taken_seconds % 60}s</p>
            <p className="text-xs text-slate-500 mt-1">Limit: {attempt.time_limit_minutes}m</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Weak Areas</p>
            <p className="text-xs font-bold text-rose-600 mt-1.5">
              {result.weak_topics.length ? result.weak_topics.join(', ') : 'None flagged'}
            </p>
          </div>
        </div>

        {sections.length > 0 && (
          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Section-wise Breakdown</h2>
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {sections.map((s) => (
                <div key={s.section_name} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                  <div className="flex justify-between font-bold text-slate-800">
                    <span>{s.section_name}</span>
                    <span>
                      {s.score}/{s.max_score}
                    </span>
                  </div>
                  <p className="text-slate-500">
                    Correct: {s.correct_count} • Wrong: {s.incorrect_count} • Unanswered: {s.unanswered_count}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}

        {attempt.interview_session && (
          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
            <h2 className="text-sm font-bold text-slate-900">Interview Rubric Breakdown (/10)</h2>
            <div className="grid sm:grid-cols-3 gap-3 text-xs">
              {Object.entries(attempt.interview_session.rubric_breakdown || {}).map(([k, v]) => (
                <div key={k} className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex justify-between">
                  <span className="capitalize text-slate-700">{k.replace(/_/g, ' ')}</span>
                  <strong className="text-indigo-700">{v}/10</strong>
                </div>
              ))}
            </div>
            <div className="space-y-3">
              {attempt.interview_session.questions.map((q) => (
                <div key={q.question_id} className="p-4 rounded-xl border border-slate-200 space-y-2 text-xs">
                  <div className="flex justify-between font-bold text-slate-900">
                    <span>
                      Q{q.order} ({q.skill_name}): {q.question_text}
                    </span>
                    <span className="text-indigo-600">{q.evaluation ? `${q.evaluation.score_out_of_10}/10` : 'Unanswered'}</span>
                  </div>
                  {q.student_response && (
                    <p className="bg-slate-50 p-2.5 rounded-lg text-slate-700">Your answer: {q.student_response}</p>
                  )}
                  {q.evaluation && (
                    <div className="text-slate-600 space-y-1">
                      <p>
                        <strong>Evaluation:</strong> {q.evaluation.explanation}
                      </p>
                      <p>
                        <strong>Improvements:</strong> {q.evaluation.improvement_suggestions.join(' • ')}
                      </p>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {attempt.questions && (
          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Question-by-Question Review & Explanations</h2>
            <div className="space-y-3">
              {attempt.questions.map((q) => (
                <div key={q.question_id} className="p-3.5 rounded-xl border border-slate-200 text-xs space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900">
                      Q{q.order}. [{q.section_name} • {q.difficulty}] {q.question_text}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full font-semibold ${
                        q.is_correct ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {q.is_correct ? 'Correct' : q.selected_option_index === null ? 'Unanswered' : 'Incorrect'}
                    </span>
                  </div>
                  <p className="text-slate-600">
                    Correct Answer:{' '}
                    <strong>
                      {q.correct_option_index !== undefined
                        ? q.options.find((o) => o.index === q.correct_option_index)?.text
                        : 'N/A'}
                    </strong>
                  </p>
                  <p className="text-indigo-700 bg-indigo-50/70 p-2 rounded-lg">Explanation: {q.explanation}</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  // -----------------------------------------------------------------------
  // 2. Active Assessment Runner (MCQ / Coding / Technical Interview)
  // -----------------------------------------------------------------------
  if (currentAttempt) {
    return (
      <div className="space-y-5">
        {/* Top Attempt Header & Timer */}
        <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 text-[11px] font-bold">
                {currentAttempt.difficulty_selected}
              </span>
              <h1 className="text-lg font-bold text-slate-900">{currentAttempt.title}</h1>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">{currentAttempt.difficulty_rationale}</p>
          </div>
          <div className="flex items-center gap-3">
            <div className="px-3.5 py-2 rounded-xl bg-slate-900 text-white text-xs font-mono font-bold flex items-center gap-1.5">
              <Clock className="w-4 h-4 text-amber-400" />
              {formatTimer(secondsLeft)}
            </div>
            <button
              onClick={() => {
                setCurrentAttempt(null);
                loadHub();
              }}
              className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Exit to Hub (Saved)
            </button>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>
        )}
        {notice && (
          <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs">{notice}</div>
        )}

        {/* A. MCQ Runner (Aptitude 30Q / Skill-Specific / Learning Progress) */}
        {currentAttempt.questions && currentAttempt.questions.length > 0 && (() => {
          const qs = currentAttempt.questions!;
          const q = qs[currentQIdx] || qs[0];
          const answeredCount = qs.filter((x) => x.selected_option_index !== null).length;

          return (
            <div className="grid lg:grid-cols-4 gap-4">
              <div className="lg:col-span-3 bg-white rounded-2xl border border-slate-200 p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div className="text-xs font-semibold text-slate-500">
                    Question {q.order} of {qs.length} • <span className="text-indigo-700">{q.section_name}</span> •{' '}
                    {q.topic} ({q.difficulty})
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSaveMcq(q.question_id, null, !q.is_marked_for_review)}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold border ${
                      q.is_marked_for_review
                        ? 'bg-amber-50 text-amber-700 border-amber-300'
                        : 'bg-white text-slate-600 border-slate-200'
                    }`}
                  >
                    <Flag className="w-3.5 h-3.5" />
                    {q.is_marked_for_review ? 'Marked for Review' : 'Mark for Review'}
                  </button>
                </div>

                <p className="text-base font-semibold text-slate-900 leading-relaxed">{q.question_text}</p>

                <div className="space-y-2.5">
                  {q.options.map((opt) => {
                    const selected = q.selected_option_index === opt.index;
                    return (
                      <button
                        key={opt.index}
                        type="button"
                        onClick={() => handleSaveMcq(q.question_id, opt.index)}
                        className={`w-full text-left p-3.5 rounded-xl border text-sm transition flex items-center gap-3 ${
                          selected
                            ? 'bg-indigo-50 border-indigo-500 text-indigo-950 font-semibold'
                            : 'bg-white border-slate-200 hover:border-indigo-300 text-slate-700'
                        }`}
                      >
                        <span
                          className={`w-6 h-6 rounded-full border flex items-center justify-center text-xs font-bold shrink-0 ${
                            selected ? 'bg-indigo-600 text-white border-indigo-600' : 'border-slate-300 text-slate-500'
                          }`}
                        >
                          {String.fromCharCode(65 + opt.index)}
                        </span>
                        <span>{opt.text}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="flex items-center justify-between pt-3 border-t border-slate-100">
                  <button
                    type="button"
                    disabled={currentQIdx === 0}
                    onClick={() => setCurrentQIdx((i) => Math.max(0, i - 1))}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <div className="flex gap-2">
                    {currentQIdx < qs.length - 1 ? (
                      <button
                        type="button"
                        onClick={() => setCurrentQIdx((i) => Math.min(qs.length - 1, i + 1))}
                        className="px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold"
                      >
                        Next Question
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => setConfirmSubmitOpen(true)}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                    >
                      Submit Assessment ({answeredCount}/{qs.length})
                    </button>
                  </div>
                </div>
              </div>

              {/* Question Navigator Grid */}
              <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3 h-fit">
                <p className="text-xs font-bold text-slate-800">
                  Question Navigator ({answeredCount}/{qs.length} saved)
                </p>
                <div className="grid grid-cols-5 gap-1.5">
                  {qs.map((item, idx) => {
                    const isAns = item.selected_option_index !== null;
                    const isCur = idx === currentQIdx;
                    return (
                      <button
                        key={item.question_id}
                        type="button"
                        onClick={() => setCurrentQIdx(idx)}
                        className={`h-8 rounded-lg text-xs font-bold border transition ${
                          isCur
                            ? 'ring-2 ring-indigo-600 border-indigo-600 '
                            : ''
                        }${
                          item.is_marked_for_review
                            ? 'bg-amber-100 text-amber-800 border-amber-300'
                            : isAns
                            ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
                            : 'bg-slate-50 text-slate-600 border-slate-200'
                        }`}
                      >
                        {item.order}
                      </button>
                    );
                  })}
                </div>
                <p className="text-[11px] text-slate-500">
                  Responses autosave immediately to the server. Green = answered, Amber = review.
                </p>
              </div>
            </div>
          );
        })()}

        {/* B. Coding Assessment Runner (2 C++ Problems) */}
        {currentAttempt.coding_problems && currentAttempt.coding_problems.length > 0 && (() => {
          const probs = currentAttempt.coding_problems!;
          const prob = probs[activeProblemIdx] || probs[0];
          const latestForProb = latestRun?.problem_id === prob.problem_id ? latestRun : prob.submissions[0];

          return (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {probs.map((p, idx) => (
                  <button
                    key={p.problem_id}
                    type="button"
                    onClick={() => setActiveProblemIdx(idx)}
                    className={`px-4 py-2 rounded-xl text-xs font-bold border ${
                      activeProblemIdx === idx
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white text-slate-700 border-slate-200'
                    }`}
                  >
                    Problem {idx + 1}: {p.title} ({p.difficulty})
                  </button>
                ))}
              </div>

              {currentAttempt.execution_capability && !currentAttempt.execution_capability.operational && (
                <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs">
                  <strong>Runner Limitation:</strong> {currentAttempt.execution_capability.detail}
                </div>
              )}

              <div className="grid lg:grid-cols-2 gap-4">
                {/* Problem Statement */}
                <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3 text-xs">
                  <div className="flex justify-between items-center">
                    <h2 className="text-base font-bold text-slate-900">{prob.title}</h2>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                      {prob.time_limit_ms}ms • {prob.memory_limit_mb}MB • +{prob.hidden_test_cases_count} hidden tests
                    </span>
                  </div>
                  <p className="text-sm text-slate-700 leading-relaxed">{prob.problem_statement}</p>
                  <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
                    <p>
                      <strong>Input:</strong> {prob.input_format}
                    </p>
                    <p>
                      <strong>Output:</strong> {prob.output_format}
                    </p>
                    <p>
                      <strong>Constraints:</strong> {prob.constraints}
                    </p>
                  </div>
                  <div className="space-y-2">
                    <p className="font-bold text-slate-800">Sample Test Cases</p>
                    {prob.sample_test_cases.map((tc) => (
                      <div key={tc.id} className="grid grid-cols-2 gap-2 p-2.5 rounded-xl bg-slate-50 border border-slate-200 font-mono text-[11px]">
                        <div>
                          <span className="text-slate-400">Input:</span>
                          <pre className="whitespace-pre-wrap text-slate-800">{tc.input_data}</pre>
                        </div>
                        <div>
                          <span className="text-slate-400">Expected:</span>
                          <pre className="whitespace-pre-wrap text-emerald-700">{tc.expected_output}</pre>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Multi-Language Editor & Execution Panel */}
                <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3 flex flex-col">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-800 flex items-center gap-1.5">
                        <Terminal className="w-4 h-4 text-indigo-600" />
                        Code Editor ({currentAttempt.execution_capability?.mode})
                      </span>
                      <select
                        value={codeLanguage}
                        onChange={(e) => setCodeLanguage(e.target.value)}
                        className="px-2 py-1 rounded-lg border border-slate-300 bg-white text-slate-700 font-semibold text-xs"
                      >
                        {(currentAttempt.execution_capability?.languages || ['cpp', 'python', 'javascript']).map(
                          (lang) => (
                            <option key={lang} value={lang}>
                              {lang === 'cpp' ? 'C++17' : lang === 'python' ? 'Python 3' : 'JavaScript (Node)'}
                            </option>
                          )
                        )}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setCodeDrafts((d) => ({
                          ...d,
                          [`${prob.problem_id}:${codeLanguage}`]:
                            prob.starter_code?.[codeLanguage] ||
                            (codeLanguage === 'cpp' ? prob.starter_code?.cpp || '' : ''),
                        }))
                      }
                      className="text-slate-500 hover:text-slate-800 underline"
                    >
                      Reset Starter Code
                    </button>
                  </div>

                  <textarea
                    value={
                      codeDrafts[`${prob.problem_id}:${codeLanguage}`] ??
                      prob.starter_code?.[codeLanguage] ??
                      ''
                    }
                    onChange={(e) =>
                      setCodeDrafts((d) => ({
                        ...d,
                        [`${prob.problem_id}:${codeLanguage}`]: e.target.value,
                      }))
                    }
                    spellCheck={false}
                    className="w-full h-72 p-3 rounded-xl border border-slate-300 bg-slate-950 text-emerald-300 font-mono text-xs leading-relaxed"
                  />

                  <div className="flex flex-wrap gap-2 justify-end">
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => handleRunCoding(prob.problem_id, true)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Play className="w-3.5 h-3.5" />
                      {busy === 'sample-run' ? 'Running Samples...' : 'Run Sample Cases'}
                    </button>
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => handleRunCoding(prob.problem_id, false)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                    >
                      <Send className="w-3.5 h-3.5" />
                      {busy === 'code-submit'
                        ? 'Executing & Judging...'
                        : `Submit ${codeLanguage === 'cpp' ? 'C++' : codeLanguage === 'python' ? 'Python' : 'JS'} Solution`}
                    </button>
                  </div>

                  {latestForProb && (
                    <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-2">
                      <div className="flex items-center justify-between font-bold">
                        <span>
                          Status:{' '}
                          <span
                            className={
                              latestForProb.status === 'PASSED'
                                ? 'text-emerald-700'
                                : latestForProb.status === 'PARTIAL'
                                ? 'text-amber-700'
                                : 'text-rose-700'
                            }
                          >
                            {latestForProb.status}
                          </span>
                        </span>
                        <span>
                          {latestForProb.passed_count}/{latestForProb.total_count} passed
                          {!latestForProb.is_sample_run && ` • ${latestForProb.score}/${latestForProb.max_score} pts`}
                        </span>
                      </div>
                      {latestForProb.compile_output && (
                        <pre className="p-2 rounded bg-white border border-slate-200 text-[11px] whitespace-pre-wrap text-slate-700">
                          {latestForProb.compile_output}
                        </pre>
                      )}
                      {latestForProb.case_results.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {latestForProb.case_results.map((cr, idx) => (
                            <span
                              key={cr.id}
                              className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                                cr.verdict === 'PASSED'
                                  ? 'bg-emerald-100 text-emerald-800'
                                  : 'bg-rose-100 text-rose-800'
                              }`}
                            >
                              {cr.is_sample ? `Sample ${idx + 1}` : `Hidden ${idx + 1}`}: {cr.verdict}
                              {cr.runtime_ms !== null ? ` (${cr.runtime_ms}ms)` : ''}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })()}

        {/* C. Technical Mock Interview Runner (/10) */}
        {currentAttempt.interview_session && (
          <div className="space-y-4">
            <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-slate-600">
                Personalized prompts generated for <strong>{currentAttempt.interview_session.target_role}</strong> from your skills, gaps, and learning path.
              </div>
              <button
                type="button"
                disabled={busy !== null}
                onClick={handleFinalizeInterview}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
              >
                {busy === 'iv-final' ? 'Finalizing...' : 'Finalize & Generate /10 Report'}
              </button>
            </div>

            {currentAttempt.interview_session.questions.map((q) => (
              <div key={q.question_id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-indigo-700">
                    Question {q.order} • Skill: {q.skill_name} ({q.difficulty})
                  </span>
                  {q.evaluation && (
                    <span className="px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-800 border border-indigo-200 text-xs font-bold">
                      Evaluated: {q.evaluation.score_out_of_10}/10
                    </span>
                  )}
                </div>
                <p className="text-sm font-bold text-slate-900">{q.question_text}</p>
                <p className="text-[11px] text-slate-500">Selection basis: {q.rationale}</p>

                <textarea
                  rows={4}
                  value={interviewDrafts[q.question_id] ?? q.student_response ?? ''}
                  onChange={(e) => setInterviewDrafts((d) => ({ ...d, [q.question_id]: e.target.value }))}
                  placeholder="Write a detailed technical answer explaining core concepts, trade-offs, and a concrete practical example..."
                  className="w-full p-3 rounded-xl border border-slate-300 text-xs leading-relaxed"
                />

                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => handleSubmitInterviewAnswer(q.question_id)}
                    className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                  >
                    {busy === `iv-${q.question_id}` ? 'Evaluating...' : 'Submit & Evaluate Answer'}
                  </button>
                </div>

                {q.evaluation && (
                  <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-2">
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {Object.entries(q.evaluation.rubric_scores).map(([rk, rv]) => (
                        <div key={rk} className="p-2 rounded-lg bg-white border border-slate-200 flex justify-between">
                          <span className="capitalize text-slate-600">{rk.replace(/_/g, ' ')}</span>
                          <strong>{rv}/10</strong>
                        </div>
                      ))}
                    </div>
                    <p className="text-slate-700">{q.evaluation.explanation}</p>
                    <p className="text-amber-800">
                      <strong>Improvement Suggestions:</strong> {q.evaluation.improvement_suggestions.join(' • ')}
                    </p>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Confirmation Modal for MCQ Submit */}
        {confirmSubmitOpen && (
          <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-md w-full p-5 space-y-4 shadow-xl">
              <h3 className="font-bold text-slate-900 text-base">Confirm Assessment Submission?</h3>
              <p className="text-xs text-slate-600">
                Once submitted, your answers are locked and evaluated against validated answer keys.
              </p>
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => setConfirmSubmitOpen(false)}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700"
                >
                  Continue Reviewing
                </button>
                <button
                  onClick={handleSubmitMcq}
                  disabled={busy === 'submit-mcq'}
                  className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold"
                >
                  {busy === 'submit-mcq' ? 'Scoring...' : 'Confirm & Submit'}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  // -----------------------------------------------------------------------
  // 3. Hub Overview: Catalog + Active Attempts + Analytics + History
  // -----------------------------------------------------------------------
  return (
    <div className="space-y-6">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
            <Award className="w-5 h-5 text-indigo-600" />
            Assessment & Mock Interview Agent
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Personalized Aptitude (30Q), multi-language Coding (C++17 / Python 3 / JavaScript), Technical Mock Interview (/10), and Gap-targeted evaluations.
          </p>
        </div>
        <button
          onClick={loadHub}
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

      {capability && (
        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600 flex flex-wrap items-center justify-between gap-2">
          <span className="flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            <strong>Code Runner Status:</strong> {capability.detail}
          </span>
          <span className="text-[11px] text-slate-500">
            Integrity controls: server timer, rate limiting, hidden test cases (browser sessions are not cheat-proof).
          </span>
        </div>
      )}

      {/* Resume Active Attempts */}
      {activeAttempts.length > 0 && (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-4 space-y-2">
          <p className="text-xs font-bold text-amber-900">In-Progress Attempts (Autosaved)</p>
          <div className="flex flex-wrap gap-2">
            {activeAttempts.map((a) => (
              <button
                key={a.id}
                onClick={() => openAttemptRunner(a)}
                className="px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold"
              >
                Resume: {a.title} ({Math.ceil(a.seconds_remaining / 60)}m left)
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Launch Assessment Catalog */}
      <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
        {loading && catalog.length === 0 ? (
          <div className="col-span-full text-center text-xs text-slate-500 p-6">Loading assessments...</div>
        ) : (
          catalog.map((c) => {
            const Icon =
              c.assessment_type === 'CODING'
                ? Code2
                : c.assessment_type === 'TECHNICAL_INTERVIEW'
                ? MessageSquare
                : Award;
            return (
              <div key={c.assessment_type} className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="p-2 rounded-xl bg-indigo-50 text-indigo-600">
                      <Icon className="w-4 h-4" />
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700">
                      Adaptive: {c.recommended_difficulty}
                    </span>
                  </div>
                  <h2 className="font-bold text-slate-900 text-sm">{c.title}</h2>
                  <p className="text-xs text-slate-600">{c.description}</p>
                  <p className="text-[11px] text-indigo-700 bg-indigo-50/60 p-2 rounded-lg">
                    {c.difficulty_rationale}
                  </p>
                </div>

                <div className="flex items-center justify-between pt-2 border-t border-slate-100 text-xs">
                  <span className="text-slate-500">
                    {c.default_time_limit_minutes}m • {c.scoring_scale}
                  </span>
                  <button
                    onClick={() => handleStartAssessment(c.assessment_type)}
                    disabled={busy !== null}
                    className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold disabled:opacity-50"
                  >
                    {busy === `start-${c.assessment_type}` ? 'Starting...' : 'Start'}
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Separated Track Performance Cards & Real Trend Chart */}
      {analytics && analytics.total_completed > 0 && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Aptitude (/30)</p>
              <p className="text-xl font-bold text-slate-900 mt-1">
                {analytics.aptitude_summary
                  ? `${analytics.aptitude_summary.latest_score}/${analytics.aptitude_summary.latest_max}`
                  : 'Not Attempted'}
              </p>
              {analytics.aptitude_summary && (
                <p className="text-[11px] text-indigo-600 mt-1">Avg {analytics.aptitude_summary.average_pct}%</p>
              )}
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Coding (/100)</p>
              <p className="text-xl font-bold text-slate-900 mt-1">
                {analytics.coding_summary
                  ? `${analytics.coding_summary.latest_score}/100`
                  : 'Not Attempted'}
              </p>
              {analytics.coding_summary && (
                <p className="text-[11px] text-indigo-600 mt-1">Avg {analytics.coding_summary.average_pct}%</p>
              )}
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Technical Interview (/10)</p>
              <p className="text-xl font-bold text-slate-900 mt-1">
                {analytics.interview_summary
                  ? `${analytics.interview_summary.latest_score}/10`
                  : 'Not Attempted'}
              </p>
              {analytics.interview_summary && (
                <p className="text-[11px] text-indigo-600 mt-1">Avg {analytics.interview_summary.average_pct}%</p>
              )}
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500">Composite Readiness</p>
              <p className="text-xl font-bold text-emerald-600 mt-1">
                {analytics.combined_readiness_index !== null ? `${analytics.combined_readiness_index}%` : 'N/A'}
              </p>
              <p className="text-[10px] text-slate-400 mt-1">{analytics.combined_formula_explanation}</p>
            </div>
          </div>

          {analytics.trend.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
              <h3 className="text-sm font-bold text-slate-900">Persisted Performance Trend</h3>
              <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={analytics.trend}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Line type="monotone" dataKey="percentage" name="Score %" stroke="#4f46e5" strokeWidth={2.5} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Attempt History */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h2 className="text-sm font-bold text-slate-900">Assessment Attempt History</h2>
        {history.length === 0 ? (
          <p className="text-xs text-slate-500">No completed assessments yet. Start any track above.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3">Assessment</th>
                  <th className="py-2 pr-3">Mode</th>
                  <th className="py-2 pr-3">Difficulty</th>
                  <th className="py-2 pr-3">Score</th>
                  <th className="py-2 pr-3">Weak Topics</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {history.map((h) => (
                  <tr key={h.attempt_id}>
                    <td className="py-2.5 pr-3 font-semibold text-slate-800">{h.title}</td>
                    <td className="py-2.5 pr-3">{h.assessment_type}</td>
                    <td className="py-2.5 pr-3">{h.difficulty}</td>
                    <td className="py-2.5 pr-3 font-bold text-indigo-700">
                      {h.score}/{h.max_score} ({h.percentage}%)
                    </td>
                    <td className="py-2.5 pr-3 text-slate-500">{h.weak_topics.join(', ') || 'None'}</td>
                    <td className="py-2.5 flex gap-2">
                      <button
                        onClick={() => handleViewResult(h.attempt_id)}
                        className="px-2.5 py-1 rounded-lg border border-slate-300 font-semibold hover:bg-slate-50"
                      >
                        Results
                      </button>
                      <button
                        onClick={() => handleRequestReassessment(h.attempt_id)}
                        className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 font-semibold hover:bg-indigo-100"
                      >
                        Reassess
                      </button>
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
