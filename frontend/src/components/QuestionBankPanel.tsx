import { useCallback, useEffect, useState } from 'react';
import { Database, Plus, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import { apiRequest } from '../api/client';

interface QuestionBankRow {
  id: string;
  question_text: string;
  question_type: string;
  section_name: string;
  topic: string;
  difficulty: string;
  options: string[];
  correct_option_index: number | null;
  explanation: string;
  skills: string[];
  source: string;
  validation_status: string;
  is_active: boolean;
  current_version: number;
}

interface CohortAssessmentData {
  total_assessments_completed: number;
  audit_events_logged: number;
  averages_by_type: Record<string, number>;
  top_weak_topics: Array<{ topic: string; count: number }>;
  coding_execution_capability: { operational: boolean; mode: string; detail: string };
  recent_attempts: Array<{
    attempt_id: string;
    student_name: string;
    assessment_type: string;
    score: number;
    max_score: number;
    percentage: number;
  }>;
}

interface AiQuestionDraft {
  question_text: string;
  question_type: string;
  section_name: string;
  topic: string;
  difficulty: string;
  level: string;
  options: string[];
  correct_option_index: number | null;
  explanation: string;
  skill_names: string[];
  model: string;
}

export function QuestionBankPanel() {
  const [questions, setQuestions] = useState<QuestionBankRow[]>([]);
  const [cohort, setCohort] = useState<CohortAssessmentData | null>(null);
  const [typeFilter, setTypeFilter] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [creatorMode, setCreatorMode] = useState<'manual' | 'ai'>('manual');

  const [qText, setQText] = useState('');
  const [qType, setQType] = useState('SKILL_MCQ');
  const [section, setSection] = useState('Backend & Python');
  const [topic, setTopic] = useState('');
  const [difficulty, setDifficulty] = useState('MEDIUM');
  const [level, setLevel] = useState('Campus Placement');
  const [aiContext, setAiContext] = useState('');
  const [options, setOptions] = useState<string[]>(['', '', '', '']);
  const [correctIdx, setCorrectIdx] = useState(0);
  const [explanation, setExplanation] = useState('');
  const [skillsRaw, setSkillsRaw] = useState('');
  const [aiModelUsed, setAiModelUsed] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const qs = typeFilter ? `?question_type=${encodeURIComponent(typeFilter)}` : '';
      const [qb, coh] = await Promise.all([
        apiRequest<{ questions: QuestionBankRow[] }>(`/api/assessments/question-bank${qs}`),
        apiRequest<CohortAssessmentData>('/api/assessments/analytics/cohort'),
      ]);
      setQuestions(qb.questions || []);
      setCohort(coh);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load question bank');
    }
  }, [typeFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleGenerateAi() {
    setError(null);
    setNotice(null);
    if (!topic.trim()) {
      setError('Please enter a topic before generating a question with AI.');
      return;
    }
    setGenerating(true);
    try {
      const res = await apiRequest<{ draft: AiQuestionDraft }>(
        '/api/assessments/question-bank/generate-ai',
        {
          method: 'POST',
          body: JSON.stringify({
            question_type: qType,
            section_name: section.trim() || 'Technical Assessment',
            topic: topic.trim(),
            difficulty,
            level,
            skill_names: skillsRaw
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean),
            additional_context: aiContext.trim() || null,
          }),
        }
      );
      const d = res.draft;
      setQText(d.question_text);
      setQType(d.question_type);
      setSection(d.section_name);
      setTopic(d.topic);
      setDifficulty(d.difficulty);
      setOptions(d.options.length > 0 ? d.options : ['', '', '', '']);
      setCorrectIdx(d.correct_option_index ?? 0);
      setExplanation(d.explanation);
      setSkillsRaw((d.skill_names || []).join(', '));
      setAiModelUsed(d.model);
      setNotice(
        `AI draft generated via ${d.model}. Review and edit the question, options, or correct answer below, then click "Validate & Save Question".`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'AI question generation failed');
    } finally {
      setGenerating(false);
    }
  }

  function updateOption(idx: number, val: string) {
    setOptions((prev) => prev.map((o, i) => (i === idx ? val : o)));
  }

  function addOption() {
    setOptions((prev) => [...prev, '']);
  }

  function removeOption(idx: number) {
    setOptions((prev) => {
      if (prev.length <= 2) return prev;
      const next = prev.filter((_, i) => i !== idx);
      if (correctIdx >= next.length) setCorrectIdx(next.length - 1);
      return next;
    });
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const cleanedOpts =
        qType === 'INTERVIEW_PROMPT' ? null : options.map((s) => s.trim()).filter(Boolean);
      await apiRequest('/api/assessments/question-bank', {
        method: 'POST',
        body: JSON.stringify({
          question_text: qText,
          question_type: qType,
          section_name: section,
          topic: topic || 'General',
          difficulty,
          options: cleanedOpts,
          correct_option_index: qType === 'INTERVIEW_PROMPT' ? null : Number(correctIdx),
          explanation,
          skill_names: skillsRaw
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      setNotice('Validated and saved question to bank.');
      setShowAdd(false);
      setQText('');
      setOptions(['', '', '', '']);
      setCorrectIdx(0);
      setExplanation('');
      setAiContext('');
      setAiModelUsed(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create question');
    }
  }

  async function handleToggleActive(row: QuestionBankRow) {
    try {
      await apiRequest(`/api/assessments/question-bank/${row.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          is_active: !row.is_active,
          change_reason: row.is_active ? 'Deactivated by T&P Admin' : 'Reactivated by T&P Admin',
        }),
      });
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to toggle question status');
    }
  }

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <Database className="w-4 h-4 text-indigo-600" />
            Question Bank &amp; Cohort Assessment Integrity
          </h2>
          <p className="text-xs text-slate-500">
            Create validated MCQs manually or generate editable drafts live with AI (Gemini).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">All Question Types</option>
            <option value="APTITUDE_MCQ">Aptitude MCQs</option>
            <option value="SKILL_MCQ">Skill-Specific MCQs</option>
            <option value="INTERVIEW_PROMPT">Interview Prompts</option>
          </select>
          <button
            onClick={() => setShowAdd((v) => !v)}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Question
          </button>
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs">{notice}</div>}

      {cohort && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Completed Assessments</p>
            <p className="text-2xl font-bold text-slate-900 mt-1">{cohort.total_assessments_completed}</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Audit Events Logged</p>
            <p className="text-2xl font-bold text-indigo-600 mt-1">{cohort.audit_events_logged}</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Code Runner Mode</p>
            <p className="text-xs font-bold text-slate-900 mt-1.5">{cohort.coding_execution_capability.mode}</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Bank Items Loaded</p>
            <p className="text-2xl font-bold text-emerald-600 mt-1">{questions.length}</p>
          </div>
        </div>
      )}

      {showAdd && (
        <form onSubmit={handleCreate} className="bg-white rounded-2xl border border-indigo-200 p-5 space-y-4 text-xs">
          {/* Mode Toggle: Manual vs AI */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <div className="inline-flex p-1 rounded-xl bg-slate-100 gap-1">
              <button
                type="button"
                onClick={() => setCreatorMode('manual')}
                className={`px-3 py-1.5 rounded-lg font-semibold transition ${
                  creatorMode === 'manual' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                }`}
              >
                Manual Entry
              </button>
              <button
                type="button"
                onClick={() => setCreatorMode('ai')}
                className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg font-semibold transition ${
                  creatorMode === 'ai' ? 'bg-indigo-600 text-white shadow-xs' : 'text-slate-600'
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" />
                Generate with AI
              </button>
            </div>
            {aiModelUsed && (
              <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-semibold border border-indigo-200">
                Draft from {aiModelUsed} — Editable before saving
              </span>
            )}
          </div>

          {/* Shared Controls: Type, Section, Topic, Difficulty, Level */}
          <div className="grid sm:grid-cols-5 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Question Type</label>
              <select value={qType} onChange={(e) => setQType(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white">
                <option value="SKILL_MCQ">Skill MCQ</option>
                <option value="APTITUDE_MCQ">Aptitude MCQ</option>
                <option value="INTERVIEW_PROMPT">Interview Prompt</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Section</label>
              <input value={section} onChange={(e) => setSection(e.target.value)} placeholder="e.g. Databases" className="w-full px-3 py-2 rounded-xl border border-slate-300" />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Topic *</label>
              <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. SQL Joins" className="w-full px-3 py-2 rounded-xl border border-slate-300" />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Difficulty</label>
              <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white">
                <option value="EASY">EASY</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HARD">HARD</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Level</label>
              <select value={level} onChange={(e) => setLevel(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white">
                <option value="Beginner">Beginner</option>
                <option value="Intermediate">Intermediate</option>
                <option value="Advanced">Advanced</option>
                <option value="Campus Placement">Campus Placement</option>
                <option value="Senior">Senior</option>
              </select>
            </div>
          </div>

          {/* AI Generation Bar */}
          {creatorMode === 'ai' && (
            <div className="p-3.5 rounded-xl bg-indigo-50/60 border border-indigo-200 flex flex-col sm:flex-row gap-3 items-stretch sm:items-end">
              <div className="flex-1">
                <label className="block text-[11px] font-semibold text-indigo-900 mb-1">
                  Optional AI Instructions (focus area, scenario, constraint)
                </label>
                <input
                  value={aiContext}
                  onChange={(e) => setAiContext(e.target.value)}
                  placeholder="e.g. Focus on LEFT JOIN vs INNER JOIN with NULL handling"
                  className="w-full px-3 py-2 rounded-xl border border-indigo-200 bg-white"
                />
              </div>
              <button
                type="button"
                disabled={generating}
                onClick={handleGenerateAi}
                className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold disabled:opacity-60"
              >
                <Sparkles className="w-3.5 h-3.5" />
                {generating ? 'Generating with AI...' : 'Generate Draft with AI'}
              </button>
            </div>
          )}

          {/* Editable Question Text */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">
              Question Text * {creatorMode === 'ai' && '(edit freely after generating)'}
            </label>
            <textarea
              value={qText}
              onChange={(e) => setQText(e.target.value)}
              placeholder="Question text (min 10 characters)"
              className="w-full p-2.5 rounded-xl border border-slate-300"
              rows={3}
              required
            />
          </div>

          {/* Individual Editable Options (with Radio Correct-Answer Selector) */}
          {qType !== 'INTERVIEW_PROMPT' && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-[11px] font-semibold text-slate-600">
                  Options (select radio button for the correct answer; edit any option manually)
                </label>
                <button
                  type="button"
                  onClick={addOption}
                  className="text-[11px] font-semibold text-indigo-600 hover:text-indigo-700"
                >
                  + Add Option
                </button>
              </div>
              <div className="space-y-2">
                {options.map((opt, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="correct-option"
                      checked={correctIdx === idx}
                      onChange={() => setCorrectIdx(idx)}
                      title="Mark as correct answer"
                      className="w-4 h-4 accent-emerald-600"
                    />
                    <span className="w-5 font-bold text-slate-500">
                      {String.fromCharCode(65 + idx)}.
                    </span>
                    <input
                      type="text"
                      value={opt}
                      onChange={(e) => updateOption(idx, e.target.value)}
                      placeholder={`Option ${String.fromCharCode(65 + idx)}`}
                      className={`flex-1 px-3 py-1.5 rounded-xl border ${
                        correctIdx === idx
                          ? 'border-emerald-400 bg-emerald-50/40'
                          : 'border-slate-300'
                      }`}
                      required
                    />
                    {options.length > 2 && (
                      <button
                        type="button"
                        onClick={() => removeOption(idx)}
                        className="p-1.5 text-slate-400 hover:text-rose-600"
                        title="Remove option"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Skills & Explanation */}
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Mapped Skills (comma separated)</label>
              <input
                value={skillsRaw}
                onChange={(e) => setSkillsRaw(e.target.value)}
                placeholder="e.g. SQL, PostgreSQL, Databases"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Answer Explanation *</label>
              <input
                value={explanation}
                onChange={(e) => setExplanation(e.target.value)}
                placeholder="Explanation / grading rationale (required)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
                required
              />
            </div>
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => {
                setShowAdd(false);
                setAiModelUsed(null);
              }}
              className="px-3 py-1.5 rounded-xl border border-slate-300"
            >
              Cancel
            </button>
            <button type="submit" className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold hover:bg-indigo-700">
              Validate &amp; Save Question
            </button>
          </div>
        </form>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4 overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead>
            <tr className="border-b border-slate-200 text-slate-500">
              <th className="py-2 pr-2">Section / Topic</th>
              <th className="py-2 pr-2">Question</th>
              <th className="py-2 pr-2">Diff</th>
              <th className="py-2 pr-2">Ver</th>
              <th className="py-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {questions.slice(0, 40).map((q) => (
              <tr key={q.id}>
                <td className="py-2 pr-2 font-semibold text-slate-700">
                  {q.section_name}
                  <div className="text-[11px] text-slate-400">{q.topic}</div>
                </td>
                <td className="py-2 pr-2 text-slate-700 max-w-md">{q.question_text}</td>
                <td className="py-2 pr-2">{q.difficulty}</td>
                <td className="py-2 pr-2">v{q.current_version}</td>
                <td className="py-2">
                  <button
                    onClick={() => handleToggleActive(q)}
                    className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                      q.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
                    }`}
                  >
                    {q.is_active ? 'Active' : 'Inactive'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
