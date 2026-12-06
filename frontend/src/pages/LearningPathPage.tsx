import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  ExternalLink,
  FolderGit2,
  History,
  Layers,
  Play,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type {
  LearningObjectiveItem,
  LearningPathData,
  LearningPathHistoryResponse,
  LearningPreference,
  LearningProjectRec,
} from '../types/learning';

interface GapAnalysisRef {
  id: string;
  target_role_title: string;
  role_match_score: number;
}

interface LearningPathPageProps {
  onRefreshSkillProfile?: () => void;
}

export function LearningPathPage({ onRefreshSkillProfile }: LearningPathPageProps) {
  const [paths, setPaths] = useState<LearningPathData[]>([]);
  const [activePath, setActivePath] = useState<LearningPathData | null>(null);
  const [preferences, setPreferences] = useState<LearningPreference | null>(null);
  const [gapAnalyses, setGapAnalyses] = useState<GapAnalysisRef[]>([]);
  const [selectedGapId, setSelectedGapId] = useState<string>('');
  const [historyData, setHistoryData] = useState<LearningPathHistoryResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showPrefs, setShowPrefs] = useState(false);

  // Preferences form
  const [weeklyHours, setWeeklyHours] = useState('');
  const [preferredFormat, setPreferredFormat] = useState('OFFICIAL_DOCS');
  const [preferredLanguages, setPreferredLanguages] = useState('English');
  const [targetDate, setTargetDate] = useState('');
  const [workload, setWorkload] = useState('MEDIUM');
  const [goals, setGoals] = useState('');

  // Active objective drawers
  const [activeObjId, setActiveObjId] = useState<string | null>(null);
  const [evidenceDraft, setEvidenceDraft] = useState<Record<string, string>>({});
  const [hoursDraft, setHoursDraft] = useState<Record<string, string>>({});
  const [assessScoreDraft, setAssessScoreDraft] = useState<Record<string, string>>({});

  // Project submission drafts
  const [repoDraft, setRepoDraft] = useState<Record<string, string>>({});
  const [liveDraft, setLiveDraft] = useState<Record<string, string>>({});

  const loadData = useCallback(async (preferredPathId?: string) => {
    setLoading(true);
    setError(null);
    try {
      const [pathRes, gapRes] = await Promise.all([
        apiRequest<{
          active_path: LearningPathData | null;
          paths: LearningPathData[];
          preferences: LearningPreference;
        }>('/api/learning/path'),
        apiRequest<{ analyses: GapAnalysisRef[] }>('/api/gap/latest').catch(() => ({ analyses: [] })),
      ]);

      setPaths(pathRes.paths || []);
      const chosen =
        (preferredPathId && (pathRes.paths || []).find((p) => p.id === preferredPathId)) ||
        pathRes.active_path ||
        null;
      setActivePath(chosen);
      setPreferences(pathRes.preferences);
      setGapAnalyses(gapRes.analyses || []);
      if (gapRes.analyses?.length && !selectedGapId) {
        setSelectedGapId(gapRes.analyses[0].id);
      }

      if (pathRes.preferences) {
        setWeeklyHours(
          pathRes.preferences.weekly_study_hours ? String(pathRes.preferences.weekly_study_hours) : ''
        );
        setPreferredFormat(pathRes.preferences.preferred_format || 'OFFICIAL_DOCS');
        setPreferredLanguages((pathRes.preferences.preferred_languages || ['English']).join(', '));
        setTargetDate(pathRes.preferences.target_completion_date || '');
        setWorkload(pathRes.preferences.academic_workload_level || 'MEDIUM');
        setGoals(pathRes.preferences.learning_goals || '');
      }

      if (chosen) {
        const hist = await apiRequest<LearningPathHistoryResponse>(
          `/api/learning/paths/${chosen.id}/history`
        ).catch(() => null);
        setHistoryData(hist);
      } else {
        setHistoryData(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load learning path');
    } finally {
      setLoading(false);
    }
  }, [selectedGapId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleGenerateFromGap() {
    setBusyAction('generate');
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<LearningPathData>('/api/learning/generate', {
        method: 'POST',
        body: JSON.stringify(selectedGapId ? { gap_analysis_id: selectedGapId } : {}),
      });
      setNotice(`Generated adaptive roadmap v${res.current_version} for ${res.target_role}.`);
      await loadData(res.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not generate learning path');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRegenerate() {
    if (!activePath) return;
    setBusyAction('regenerate');
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<LearningPathData>(`/api/learning/paths/${activePath.id}/regenerate`, {
        method: 'POST',
      });
      setNotice(`Roadmap adapted to v${res.current_version} with live resource verification.`);
      await loadData(res.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Regeneration failed');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSavePreferences(e: React.FormEvent) {
    e.preventDefault();
    setBusyAction('prefs');
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ preferences: LearningPreference; active_path: LearningPathData | null }>(
        '/api/learning/preferences',
        {
          method: 'PUT',
          body: JSON.stringify({
            weekly_study_hours: weeklyHours ? Number(weeklyHours) : null,
            preferred_format: preferredFormat || null,
            preferred_languages: preferredLanguages
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean),
            target_completion_date: targetDate || null,
            academic_workload_level: workload || null,
            learning_goals: goals || null,
          }),
        }
      );
      setPreferences(res.preferences);
      if (res.active_path) {
        setActivePath(res.active_path);
        const hist = await apiRequest<LearningPathHistoryResponse>(
          `/api/learning/paths/${res.active_path.id}/history`
        ).catch(() => null);
        setHistoryData(hist);
        setNotice('Saved preferences and adapted your weekly study schedule.');
      } else {
        setNotice('Saved learning preferences.');
      }
      setShowPrefs(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save preferences');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleStartObjective(objId: string) {
    setBusyAction(`start-${objId}`);
    setError(null);
    try {
      const updated = await apiRequest<LearningPathData>(`/api/learning/objectives/${objId}/start`, {
        method: 'POST',
      });
      setActivePath(updated);
      setActiveObjId(objId);
      setNotice('Objective marked In Progress.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start objective');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleResourceClick(objId: string, resourceId: string) {
    try {
      await apiRequest(`/api/learning/objectives/${objId}/resource-view`, {
        method: 'POST',
        body: JSON.stringify({ resource_id: resourceId }),
      });
    } catch {
      // non-blocking audit log
    }
  }

  async function handleToggleExercise(obj: LearningObjectiveItem, exerciseText: string) {
    setBusyAction(`ex-${obj.id}`);
    setError(null);
    try {
      const updated = await apiRequest<LearningPathData>(`/api/learning/objectives/${obj.id}/progress`, {
        method: 'PUT',
        body: JSON.stringify({
          completed_exercises: [exerciseText],
          actual_study_hours_delta: Number(hoursDraft[obj.id] || 0) || undefined,
          evidence_of_improvement: evidenceDraft[obj.id] || undefined,
        }),
      });
      setActivePath(updated);
      setHoursDraft((prev) => ({ ...prev, [obj.id]: '' }));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to log exercise progress');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleCompleteObjective(obj: LearningObjectiveItem) {
    setBusyAction(`complete-${obj.id}`);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiRequest<LearningPathData>(`/api/learning/objectives/${obj.id}/complete`, {
        method: 'POST',
        body: JSON.stringify({
          evidence_of_improvement: evidenceDraft[obj.id] || obj.progress.evidence_of_improvement || undefined,
          hours_spent: Number(hoursDraft[obj.id] || 0) || undefined,
          student_confirmed: true,
        }),
      });
      setActivePath(updated);
      setNotice(`Completed ${obj.skill_name} objective (${updated.overall_progress_pct}% overall).`);
      if (activePath) {
        const hist = await apiRequest<LearningPathHistoryResponse>(
          `/api/learning/paths/${activePath.id}/history`
        ).catch(() => null);
        setHistoryData(hist);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Completion criteria not yet satisfied');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSubmitAssessment(obj: LearningObjectiveItem) {
    const raw = assessScoreDraft[obj.id];
    const score = Number(raw);
    if (Number.isNaN(score) || score < 0 || score > 100) {
      setError('Enter a valid assessment score between 0 and 100.');
      return;
    }
    setBusyAction(`assess-${obj.id}`);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{
        assessment: { percentage: number; passed: boolean; status: string };
        learning_path: LearningPathData;
      }>(`/api/learning/objectives/${obj.id}/assess`, {
        method: 'POST',
        body: JSON.stringify({ score, max_score: 100 }),
      });
      setActivePath(res.learning_path);
      onRefreshSkillProfile?.();
      setNotice(
        `Assessment recorded (${res.assessment.percentage}% - ${res.assessment.status}). Roadmap adapted to v${res.learning_path.current_version}.`
      );
      const hist = await apiRequest<LearningPathHistoryResponse>(
        `/api/learning/paths/${res.learning_path.id}/history`
      ).catch(() => null);
      setHistoryData(hist);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record assessment');
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSubmitProject(rec: LearningProjectRec) {
    const repo = (repoDraft[rec.id] || '').trim();
    if (!repo) {
      setError('Enter a public GitHub repository URL for your project evidence.');
      return;
    }
    setBusyAction(`proj-${rec.id}`);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ submitted_project_id: string; learning_path: LearningPathData }>(
        `/api/learning/projects/${rec.id}/submit`,
        {
          method: 'POST',
          body: JSON.stringify({
            repository_url: repo,
            live_deployment_url: (liveDraft[rec.id] || '').trim() || null,
          }),
        }
      );
      setActivePath(res.learning_path);
      onRefreshSkillProfile?.();
      setNotice(
        `Project evidence verified! Skill Profile updated -> Gap Re-analyzed -> Learning Path adapted to v${res.learning_path.current_version}.`
      );
      const hist = await apiRequest<LearningPathHistoryResponse>(
        `/api/learning/paths/${res.learning_path.id}/history`
      ).catch(() => null);
      setHistoryData(hist);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit project evidence');
    } finally {
      setBusyAction(null);
    }
  }

  if (loading && !activePath) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
        Loading personalized learning roadmap...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header & Controls */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-indigo-600" />
            <h1 className="text-xl font-bold text-slate-900">Personalized Learning Path Agent</h1>
            {activePath && (
              <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                v{activePath.current_version}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Adaptive, prerequisite-ordered roadmap dynamically generated from your Skill Profile, Industry Gap Analysis, and live-verified learning resources.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {gapAnalyses.length > 0 && (
            <select
              value={selectedGapId}
              onChange={(e) => setSelectedGapId(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white text-slate-700"
            >
              {gapAnalyses.map((g) => (
                <option key={g.id} value={g.id}>
                  Gap: {g.target_role_title} ({g.role_match_score}%)
                </option>
              ))}
            </select>
          )}

          <button
            onClick={handleGenerateFromGap}
            disabled={busyAction !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold disabled:opacity-60"
          >
            <Target className="w-3.5 h-3.5" />
            {busyAction === 'generate' ? 'Generating...' : 'Generate From Gap Analysis'}
          </button>

          {activePath && (
            <button
              onClick={handleRegenerate}
              disabled={busyAction !== null}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 disabled:opacity-60"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Re-adapt
            </button>
          )}

          <button
            onClick={() => setShowPrefs((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <Settings className="w-3.5 h-3.5" />
            Study Preferences
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Multiple Active Role Paths Switcher */}
      {paths.length > 1 && (
        <div className="flex flex-wrap gap-2">
          {paths.map((p) => (
            <button
              key={p.id}
              onClick={() => loadData(p.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition ${
                activePath?.id === p.id
                  ? 'bg-slate-900 text-white border-slate-900'
                  : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
              }`}
            >
              {p.target_role} (v{p.current_version} • {p.overall_progress_pct}%)
            </button>
          ))}
        </div>
      )}

      {/* Study Preferences Drawer */}
      {showPrefs && (
        <form
          onSubmit={handleSavePreferences}
          className="bg-white rounded-2xl border border-indigo-200 p-5 space-y-4 shadow-sm"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-900">Student Learning Preferences & Schedule Pace</h2>
            <span className="text-xs text-slate-500">
              Status: {preferences?.status === 'CONFIGURED' ? 'Configured' : 'Unavailable (using default pace)'}
            </span>
          </div>
          <div className="grid sm:grid-cols-3 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Weekly Study Hours</label>
              <input
                type="number"
                min={1}
                max={80}
                step="0.5"
                value={weeklyHours}
                onChange={(e) => setWeeklyHours(e.target.value)}
                placeholder="e.g. 10"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Preferred Format</label>
              <select
                value={preferredFormat}
                onChange={(e) => setPreferredFormat(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="OFFICIAL_DOCS">Official Docs</option>
                <option value="INTERACTIVE_GUIDE">Interactive Guides</option>
                <option value="PRACTICE_PLATFORM">Practice Platforms</option>
                <option value="COURSE">Structured Courses</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Academic Workload</label>
              <select
                value={workload}
                onChange={(e) => setWorkload(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="LOW">Low</option>
                <option value="MEDIUM">Medium</option>
                <option value="HIGH">High</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Preferred Languages</label>
              <input
                type="text"
                value={preferredLanguages}
                onChange={(e) => setPreferredLanguages(e.target.value)}
                placeholder="English, Hindi"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Target Completion Date</label>
              <input
                type="date"
                value={targetDate}
                onChange={(e) => setTargetDate(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Learning Goal</label>
              <input
                type="text"
                value={goals}
                onChange={(e) => setGoals(e.target.value)}
                placeholder="e.g. Clear backend internship interviews"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowPrefs(false)}
              className="px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-600"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyAction === 'prefs'}
              className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
            >
              {busyAction === 'prefs' ? 'Saving...' : 'Save & Adapt Schedule'}
            </button>
          </div>
        </form>
      )}

      {/* Empty State */}
      {!activePath ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-3">
          <BookOpen className="w-10 h-10 text-indigo-400 mx-auto" />
          <h2 className="text-base font-bold text-slate-900">No Active Learning Path Yet</h2>
          <p className="text-sm text-slate-500 max-w-lg mx-auto">
            {gapAnalyses.length > 0
              ? 'Select one of your Skill Gap Analyses above and click "Generate From Gap Analysis" to build your personalized roadmap.'
              : 'Run a Skill Gap Analysis first against a target job role so your roadmap is built directly from real skill gaps.'}
          </p>
        </div>
      ) : (
        <>
          {/* KPI Summary Row */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500 font-medium">Target Role</p>
              <p className="text-sm font-bold text-slate-900 mt-1 line-clamp-2" title={activePath.target_role}>
                {activePath.target_role}
              </p>
              <p className="text-[11px] text-indigo-600 font-semibold mt-1">
                {activePath.summary.total_stages} Active Stages • {activePath.summary.total_objectives} Objectives
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500 font-medium">Overall Progress</p>
              <p className="text-2xl font-bold text-indigo-600 mt-1">{activePath.overall_progress_pct}%</p>
              <div className="w-full h-1.5 bg-slate-100 rounded-full mt-2 overflow-hidden">
                <div
                  className="h-full bg-indigo-600 rounded-full transition-all"
                  style={{ width: `${Math.min(100, activePath.overall_progress_pct)}%` }}
                />
              </div>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500 font-medium">Study Effort</p>
              <p className="text-lg font-bold text-slate-900 mt-1">
                {activePath.total_actual_hours}h <span className="text-xs font-normal text-slate-400">/ {activePath.total_estimated_hours}h est</span>
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {preferences?.weekly_study_hours
                  ? `${preferences.weekly_study_hours}h/week pace`
                  : 'Default pace (preferences unset)'}
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500 font-medium">High-Priority Gaps</p>
              <p className="text-2xl font-bold text-rose-600 mt-1">{activePath.summary.high_priority_count}</p>
              <p className="text-[11px] text-slate-500 mt-1">
                {activePath.summary.completed_objectives} completed • {activePath.summary.in_progress_objectives} active
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-xs text-slate-500 font-medium">Verified Resources</p>
              <p className="text-2xl font-bold text-emerald-600 mt-1">
                {activePath.summary.verified_resource_count}
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                {activePath.summary.unavailable_resource_count} marked unavailable
              </p>
            </div>
          </div>

          {/* Staged Learning Roadmap */}
          <div className="space-y-4">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Layers className="w-4 h-4 text-indigo-600" />
              Adaptive Staged Roadmap (Prerequisite & Priority Ordered)
            </h2>

            {activePath.stages.map((stage) => (
              <div key={stage.id} className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
                <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span className="w-6 h-6 rounded-full bg-indigo-600 text-white text-xs font-bold flex items-center justify-center">
                      {stage.stage_order}
                    </span>
                    <span className="font-bold text-slate-900 text-sm">{stage.stage_name}</span>
                    <span className="text-xs text-slate-500">({stage.objectives.length} objectives • {stage.estimated_hours}h)</span>
                  </div>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                      stage.status === 'COMPLETED'
                        ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                        : stage.status === 'IN_PROGRESS'
                        ? 'bg-amber-50 text-amber-700 border border-amber-200'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {stage.status.replace('_', ' ')}
                  </span>
                </div>

                {stage.objectives.length === 0 ? (
                  <div className="p-4 text-xs text-slate-500">
                    Complete the integrated capstone projects below under Project Development.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-100">
                    {stage.objectives.map((obj) => {
                      const isExpanded = activeObjId === obj.id;
                      const priColor =
                        obj.priority_label === 'HIGH'
                          ? 'bg-rose-50 text-rose-700 border-rose-200'
                          : obj.priority_label === 'MEDIUM'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-slate-100 text-slate-600 border-slate-200';

                      return (
                        <div key={obj.id} className="p-4 space-y-3">
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="space-y-1 flex-1 min-w-[240px]">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-sm font-bold text-slate-900">
                                  #{obj.order_index} {obj.skill_name}
                                </span>
                                <span className={`px-2 py-0.5 text-[11px] font-semibold rounded-full border ${priColor}`}>
                                  {obj.priority_label} ({obj.priority_score})
                                </span>
                                <span className="text-xs text-slate-500">
                                  {obj.current_proficiency} → <strong>{obj.target_proficiency}</strong>
                                </span>
                                <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                                  <Clock className="w-3 h-3" />
                                  {obj.estimated_hours}h est
                                </span>
                              </div>
                              <p className="text-xs text-slate-600">{obj.why_skill_matters}</p>
                              <p className="text-[11px] text-indigo-700 bg-indigo-50/60 px-2.5 py-1 rounded-lg inline-block">
                                Priority logic: {obj.priority_rationale}
                              </p>
                            </div>

                            <div className="flex items-center gap-2">
                              {obj.status === 'NOT_STARTED' && (
                                <button
                                  onClick={() => handleStartObjective(obj.id)}
                                  disabled={busyAction !== null}
                                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                                >
                                  <Play className="w-3 h-3" />
                                  Start Learning
                                </button>
                              )}
                              {obj.status === 'COMPLETED' && (
                                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-semibold">
                                  <CheckCircle2 className="w-3.5 h-3.5" />
                                  Completed
                                </span>
                              )}
                              <button
                                onClick={() => setActiveObjId(isExpanded ? null : obj.id)}
                                className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                              >
                                {isExpanded ? 'Hide Details' : 'Resources & Practice'}
                              </button>
                            </div>
                          </div>

                          {isExpanded && (
                            <div className="pt-3 border-t border-slate-100 grid md:grid-cols-2 gap-4 text-xs">
                              {/* Left: Verified Resources & Learning Outcomes */}
                              <div className="space-y-3">
                                <div>
                                  <p className="font-bold text-slate-800 mb-1.5">Verified Learning Resources</p>
                                  <div className="space-y-2">
                                    {obj.resources.map((res) => (
                                      <a
                                        key={res.id}
                                        href={res.url}
                                        target="_blank"
                                        rel="noreferrer"
                                        onClick={() => handleResourceClick(obj.id, res.id)}
                                        className="block p-2.5 rounded-xl border border-slate-200 hover:border-indigo-300 hover:bg-indigo-50/30 transition"
                                      >
                                        <div className="flex items-center justify-between gap-2">
                                          <span className="font-semibold text-indigo-700 flex items-center gap-1">
                                            {res.title}
                                            <ExternalLink className="w-3 h-3" />
                                          </span>
                                          {res.is_verified_accessible ? (
                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px] font-semibold">
                                              <ShieldCheck className="w-3 h-3" />
                                              Verified
                                            </span>
                                          ) : (
                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-50 text-amber-700 text-[10px] font-semibold">
                                              <ShieldAlert className="w-3 h-3" />
                                              Unavailable
                                            </span>
                                          )}
                                        </div>
                                        <p className="text-[11px] text-slate-500 mt-0.5">
                                          {res.provider} • {res.resource_type} • {res.cost_status} • {res.verification_note || 'Pending'}
                                        </p>
                                      </a>
                                    ))}
                                  </div>
                                </div>

                                <div>
                                  <p className="font-bold text-slate-800 mb-1">Completion Conditions</p>
                                  <ul className="list-disc pl-4 space-y-0.5 text-slate-600">
                                    {obj.completion_conditions.map((c, idx) => (
                                      <li key={idx}>{c}</li>
                                    ))}
                                  </ul>
                                </div>
                              </div>

                              {/* Right: Exercises, Progress, Completion, Assessment */}
                              <div className="space-y-3 bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                                <div>
                                  <p className="font-bold text-slate-800 mb-1.5">Practical Exercises Checklist</p>
                                  <div className="space-y-1.5">
                                    {obj.practical_exercises.map((ex, idx) => {
                                      const done = (obj.progress.completed_exercises || []).includes(ex);
                                      return (
                                        <button
                                          key={idx}
                                          type="button"
                                          disabled={done || busyAction !== null}
                                          onClick={() => handleToggleExercise(obj, ex)}
                                          className={`w-full text-left p-2 rounded-lg border flex items-start gap-2 transition ${
                                            done
                                              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                                              : 'bg-white border-slate-200 hover:border-indigo-300 text-slate-700'
                                          }`}
                                        >
                                          <CheckCircle2
                                            className={`w-4 h-4 shrink-0 mt-0.5 ${
                                              done ? 'text-emerald-600' : 'text-slate-300'
                                            }`}
                                          />
                                          <span>{ex}</span>
                                        </button>
                                      );
                                    })}
                                  </div>
                                </div>

                                <div className="grid grid-cols-2 gap-2">
                                  <div>
                                    <label className="block font-semibold text-slate-700 mb-1">Study Hours Logged</label>
                                    <input
                                      type="number"
                                      min={0}
                                      step="0.5"
                                      value={hoursDraft[obj.id] ?? ''}
                                      onChange={(e) => setHoursDraft((p) => ({ ...p, [obj.id]: e.target.value }))}
                                      placeholder={`Total so far: ${obj.progress.actual_study_hours ?? 0}h`}
                                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                                    />
                                  </div>
                                  <div>
                                    <label className="block font-semibold text-slate-700 mb-1">Readiness Assessment (/100)</label>
                                    <div className="flex gap-1">
                                      <input
                                        type="number"
                                        min={0}
                                        max={100}
                                        value={assessScoreDraft[obj.id] ?? ''}
                                        onChange={(e) => setAssessScoreDraft((p) => ({ ...p, [obj.id]: e.target.value }))}
                                        placeholder="e.g. 82"
                                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                                      />
                                      <button
                                        type="button"
                                        disabled={busyAction !== null}
                                        onClick={() => handleSubmitAssessment(obj)}
                                        className="px-2.5 py-1.5 rounded-lg bg-slate-800 text-white font-semibold hover:bg-slate-900"
                                      >
                                        Record
                                      </button>
                                    </div>
                                  </div>
                                </div>

                                <div>
                                  <label className="block font-semibold text-slate-700 mb-1">Evidence of Improvement Note</label>
                                  <input
                                    type="text"
                                    value={evidenceDraft[obj.id] ?? obj.progress.evidence_of_improvement ?? ''}
                                    onChange={(e) => setEvidenceDraft((p) => ({ ...p, [obj.id]: e.target.value }))}
                                    placeholder="Describe implemented code, commit, or test result..."
                                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                                  />
                                </div>

                                {obj.status !== 'COMPLETED' && (
                                  <button
                                    type="button"
                                    disabled={busyAction !== null}
                                    onClick={() => handleCompleteObjective(obj)}
                                    className="w-full py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                                  >
                                    Mark Objective Completed (Verifies Criteria)
                                  </button>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Personalized Capstone Project Recommendations */}
          {activePath.project_recommendations.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <FolderGit2 className="w-4 h-4 text-indigo-600" />
                Recommended Practice Projects (Closes Loop Back Into Skill & Gap Profiles)
              </h2>
              <div className="grid md:grid-cols-2 gap-4">
                {activePath.project_recommendations.map((rec) => (
                  <div key={rec.id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="font-bold text-slate-900 text-sm">{rec.title}</h3>
                        <p className="text-xs text-slate-500 mt-0.5">
                          {rec.difficulty} • {rec.estimated_hours}h est • Skills: {rec.required_skills.join(', ')}
                        </p>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                          rec.status === 'SUBMITTED'
                            ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                            : 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                        }`}
                      >
                        {rec.status}
                      </span>
                    </div>

                    <p className="text-xs text-slate-600">{rec.problem_statement}</p>

                    <div className="text-xs space-y-1">
                      <p className="font-semibold text-slate-700">Expected Deliverables:</p>
                      <ul className="list-disc pl-4 text-slate-600 space-y-0.5">
                        {rec.expected_deliverables.map((d, i) => (
                          <li key={i}>{d}</li>
                        ))}
                      </ul>
                    </div>

                    {rec.status === 'SUBMITTED' && rec.submitted_repo_url ? (
                      <a
                        href={rec.submitted_repo_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700 hover:underline"
                      >
                        Submitted Repository <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    ) : (
                      <div className="pt-2 border-t border-slate-100 space-y-2">
                        <input
                          type="url"
                          value={repoDraft[rec.id] ?? ''}
                          onChange={(e) => setRepoDraft((p) => ({ ...p, [rec.id]: e.target.value }))}
                          placeholder="https://github.com/username/capstone-project"
                          className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                        />
                        <div className="flex gap-2">
                          <input
                            type="url"
                            value={liveDraft[rec.id] ?? ''}
                            onChange={(e) => setLiveDraft((p) => ({ ...p, [rec.id]: e.target.value }))}
                            placeholder="Optional live deployment URL"
                            className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-xs"
                          />
                          <button
                            type="button"
                            disabled={busyAction !== null}
                            onClick={() => handleSubmitProject(rec)}
                            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                          >
                            {busyAction === `proj-${rec.id}` ? 'Re-evaluating...' : 'Submit Evidence'}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Weekly Schedule + Adaptation History */}
          <div className="grid lg:grid-cols-2 gap-4">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <Calendar className="w-4 h-4 text-indigo-600" />
                Weekly Study Schedule ({activePath.weekly_schedule.length} weeks)
              </h3>
              {activePath.weekly_schedule.length === 0 ? (
                <p className="text-xs text-slate-500">All target objectives are complete.</p>
              ) : (
                <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
                  {activePath.weekly_schedule.map((wk) => (
                    <div key={wk.week} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1.5">
                      <div className="flex items-center justify-between font-bold text-slate-800">
                        <span>Week {wk.week}</span>
                        <span>
                          {wk.allocated_hours}h / {wk.capacity_hours}h
                        </span>
                      </div>
                      {wk.deadline_warning && (
                        <p className="text-[11px] text-amber-700">{wk.deadline_warning}</p>
                      )}
                      <div className="flex flex-wrap gap-1.5">
                        {wk.items.map((it, idx) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 rounded-lg bg-white border border-slate-200 text-slate-700"
                          >
                            {it.skill_name} ({it.hours}h)
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <History className="w-4 h-4 text-indigo-600" />
                Adaptive Version History
              </h3>
              {!historyData?.history?.length ? (
                <p className="text-xs text-slate-500">No adaptation events logged yet.</p>
              ) : (
                <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                  {historyData.history.map((h) => (
                    <div key={h.id} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                      <div className="flex items-center justify-between font-semibold text-slate-800">
                        <span>
                          v{h.version_number} • {h.trigger_event}
                        </span>
                        <span className="text-indigo-600">
                          {h.previous_progress_pct}% → {h.new_progress_pct}%
                        </span>
                      </div>
                      <p className="text-slate-600 mt-1">{h.change_summary}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
