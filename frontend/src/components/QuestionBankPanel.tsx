import { useCallback, useEffect, useState } from 'react';
import { Database, Plus, RefreshCw } from 'lucide-react';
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

export function QuestionBankPanel() {
  const [questions, setQuestions] = useState<QuestionBankRow[]>([]);
  const [cohort, setCohort] = useState<CohortAssessmentData | null>(null);
  const [typeFilter, setTypeFilter] = useState('');
  const [showAdd, setShowAdd] = useState(false);

  const [qText, setQText] = useState('');
  const [qType, setQType] = useState('SKILL_MCQ');
  const [section, setSection] = useState('Backend & Python');
  const [topic, setTopic] = useState('');
  const [difficulty, setDifficulty] = useState('MEDIUM');
  const [optsRaw, setOptsRaw] = useState('');
  const [correctIdx, setCorrectIdx] = useState(0);
  const [explanation, setExplanation] = useState('');
  const [skillsRaw, setSkillsRaw] = useState('');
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

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const options = optsRaw
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean);
      await apiRequest('/api/assessments/question-bank', {
        method: 'POST',
        body: JSON.stringify({
          question_text: qText,
          question_type: qType,
          section_name: section,
          topic: topic || 'General',
          difficulty,
          options,
          correct_option_index: Number(correctIdx),
          explanation,
          skill_names: skillsRaw
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      setNotice('Validated and added question to bank.');
      setShowAdd(false);
      setQText('');
      setOptsRaw('');
      setExplanation('');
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
            Question Bank & Cohort Assessment Integrity
          </h2>
          <p className="text-xs text-slate-500">
            Manage validated MCQs, inspect C++ runner capability, and monitor cohort assessment trends.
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
            <p className="text-xs text-slate-500">C++ Runner Mode</p>
            <p className="text-xs font-bold text-slate-900 mt-1.5">{cohort.coding_execution_capability.mode}</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Bank Items Loaded</p>
            <p className="text-2xl font-bold text-emerald-600 mt-1">{questions.length}</p>
          </div>
        </div>
      )}

      {showAdd && (
        <form onSubmit={handleCreate} className="bg-white rounded-2xl border border-indigo-200 p-4 space-y-3 text-xs">
          <div className="grid sm:grid-cols-4 gap-3">
            <select value={qType} onChange={(e) => setQType(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-300">
              <option value="SKILL_MCQ">SKILL_MCQ</option>
              <option value="APTITUDE_MCQ">APTITUDE_MCQ</option>
            </select>
            <input value={section} onChange={(e) => setSection(e.target.value)} placeholder="Section name" className="px-3 py-2 rounded-xl border border-slate-300" />
            <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="Topic (e.g. FastAPI)" className="px-3 py-2 rounded-xl border border-slate-300" />
            <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-300">
              <option value="EASY">EASY</option>
              <option value="MEDIUM">MEDIUM</option>
              <option value="HARD">HARD</option>
            </select>
          </div>
          <textarea
            value={qText}
            onChange={(e) => setQText(e.target.value)}
            placeholder="Question text (min 10 characters)"
            className="w-full p-2.5 rounded-xl border border-slate-300"
            rows={2}
            required
          />
          <div className="grid sm:grid-cols-2 gap-3">
            <textarea
              value={optsRaw}
              onChange={(e) => setOptsRaw(e.target.value)}
              placeholder="One option per line (min 2 distinct options)"
              className="w-full p-2.5 rounded-xl border border-slate-300"
              rows={4}
              required
            />
            <div className="space-y-2">
              <input
                type="number"
                min={0}
                value={correctIdx}
                onChange={(e) => setCorrectIdx(Number(e.target.value))}
                placeholder="Correct option 0-based index"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
              <input
                value={skillsRaw}
                onChange={(e) => setSkillsRaw(e.target.value)}
                placeholder="Mapped skills (comma separated, e.g. FastAPI, Python)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
              <input
                value={explanation}
                onChange={(e) => setExplanation(e.target.value)}
                placeholder="Answer explanation (required)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
                required
              />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowAdd(false)} className="px-3 py-1.5 rounded-xl border border-slate-300">
              Cancel
            </button>
            <button type="submit" className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold">
              Validate & Save Question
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
