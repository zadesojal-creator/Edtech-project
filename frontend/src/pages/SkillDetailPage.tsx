import { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Check,
  Edit3,
  ExternalLink,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type { StudentSkillItem } from '../types/skills';

interface SkillDetailPageProps {
  skillId: string;
  onBack: () => void;
  onRefreshParent: () => Promise<void>;
}

export function SkillDetailPage({
  skillId,
  onBack,
  onRefreshParent,
}: SkillDetailPageProps) {
  const [skill, setSkill] = useState<StudentSkillItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [editMode, setEditMode] = useState(false);
  const [profOverride, setProfOverride] = useState('INTERMEDIATE');
  const [note, setNote] = useState('');
  const [evidenceUrl, setEvidenceUrl] = useState('');

  async function loadDetail() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<StudentSkillItem>(`/api/skills/${skillId}/evidence`);
      setSkill(res);
      setProfOverride(res.proficiency_level);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load skill evidence.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDetail();
  }, [skillId]);

  async function handleConfirm(withEdit: boolean) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/skills/${skillId}/confirm`, {
        method: 'POST',
        body: JSON.stringify({
          proficiency_override: withEdit ? profOverride : null,
          student_note: note || null,
          supporting_evidence_url: evidenceUrl || null,
          supporting_evidence_description: note || null,
        }),
      });
      setEditMode(false);
      setNote('');
      setEvidenceUrl('');
      await loadDetail();
      await onRefreshParent();
      setNotice(withEdit ? 'Skill proficiency correction saved.' : 'Skill confirmed by student.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update skill.');
    } finally {
      setBusy(false);
    }
  }

  async function handleReject() {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/api/skills/${skillId}/reject`, {
        method: 'POST',
        body: JSON.stringify({ reason: note || 'Rejected by student as inaccurate.' }),
      });
      await onRefreshParent();
      onBack();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reject skill.');
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="p-8 text-sm text-slate-500">Loading skill evidence details...</div>;
  }

  if (!skill) {
    return (
      <div className="p-6 bg-white rounded-2xl border border-rose-200 text-rose-700 text-sm">
        {error || 'Skill details not found.'}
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
          Back to Skill Overview
        </button>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => handleConfirm(false)}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
          >
            <Check className="w-3.5 h-3.5" />
            Confirm Skill
          </button>
          <button
            onClick={() => setEditMode(!editMode)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <Edit3 className="w-3.5 h-3.5" />
            Edit / Add Evidence
          </button>
          <button
            onClick={handleReject}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-xs font-semibold text-rose-700"
          >
            <XCircle className="w-3.5 h-3.5" />
            Reject
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>}

      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              {skill.category}
            </p>
            <h1 className="text-2xl font-bold text-slate-900 mt-0.5">{skill.name}</h1>
            <p className="text-xs text-slate-500 mt-1">
              Confirmation Status: <strong>{skill.confirmation_status}</strong> • Evidence Status:{' '}
              <strong>{skill.evidence_status}</strong>
            </p>
          </div>

          <div className="flex items-center gap-6 bg-slate-50 rounded-xl px-5 py-3 border border-slate-200">
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Proficiency</p>
              <p className="text-lg font-bold text-slate-900">{skill.proficiency_level}</p>
            </div>
            <div className="h-8 w-px bg-slate-200" />
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Evidence Confidence</p>
              <p className="text-lg font-bold text-indigo-600">
                {Math.round(skill.evidence_confidence * 100)}%
              </p>
            </div>
            <div className="h-8 w-px bg-slate-200" />
            <div>
              <p className="text-[11px] font-semibold uppercase text-slate-500">Evidence Items</p>
              <p className="text-lg font-bold text-slate-900">{skill.evidence_count}</p>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-700">
          <span className="font-semibold text-slate-900">Proficiency Explanation: </span>
          {skill.proficiency_explanation}
        </div>
      </div>

      {editMode && (
        <div className="bg-white rounded-2xl border border-indigo-200 p-5 shadow-xs space-y-3">
          <h3 className="font-bold text-sm text-slate-900">
            Correct Proficiency or Attach Supporting Evidence
          </h3>
          <p className="text-xs text-slate-500">
            Original system-detected evidence records remain preserved; student corrections are recorded separately.
          </p>
          <div className="grid sm:grid-cols-2 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Adjusted Proficiency</label>
              <select
                value={profOverride}
                onChange={(e) => setProfOverride(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="BEGINNER">BEGINNER</option>
                <option value="INTERMEDIATE">INTERMEDIATE</option>
                <option value="ADVANCED">ADVANCED</option>
                <option value="EXPERT">EXPERT</option>
                <option value="INSUFFICIENT_EVIDENCE">INSUFFICIENT_EVIDENCE</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Supporting Evidence URL (Optional)</label>
              <input
                type="url"
                value={evidenceUrl}
                onChange={(e) => setEvidenceUrl(e.target.value)}
                placeholder="https://github.com/username/project"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
          </div>
          <textarea
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Reason or context for adjustment..."
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
          />
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setEditMode(false)}
              className="px-3 py-1.5 text-xs font-semibold text-slate-600"
            >
              Cancel
            </button>
            <button
              onClick={() => handleConfirm(true)}
              disabled={busy}
              className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
            >
              Save Correction
            </button>
          </div>
        </div>
      )}

      {/* Supporting Evidence List */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
        <h2 className="font-bold text-sm text-slate-900">
          Supporting Evidence Trail ({skill.evidence.length})
        </h2>
        <div className="space-y-2.5">
          {skill.evidence.map((ev) => (
            <div
              key={ev.id}
              className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-bold uppercase text-indigo-700">{ev.evidence_source}</span>
                  <span className="px-2 py-0.5 rounded bg-white border border-slate-200 font-medium text-slate-700">
                    {ev.verification_status}
                  </span>
                  <span className="text-slate-500">Reliability: {ev.source_reliability}</span>
                  {ev.is_system_original && (
                    <span className="inline-flex items-center gap-1 text-emerald-700">
                      <ShieldCheck className="w-3 h-3" /> System Record
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-700">{ev.evidence_description}</p>
              </div>
              {ev.evidence_reference && ev.evidence_reference.startsWith('http') && (
                <a
                  href={ev.evidence_reference}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:underline shrink-0"
                >
                  Source <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* History */}
      {skill.proficiency_history && skill.proficiency_history.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-2">
          <h3 className="font-bold text-sm text-slate-900">Proficiency Change History</h3>
          {skill.proficiency_history.map((h, i) => (
            <div key={i} className="text-xs text-slate-600 border-l-2 border-indigo-300 pl-3 py-1">
              <span className="font-semibold text-slate-800">
                {h.previous_proficiency || 'NONE'} → {h.new_proficiency}
              </span>{' '}
              ({h.trigger}) • {h.explanation}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
