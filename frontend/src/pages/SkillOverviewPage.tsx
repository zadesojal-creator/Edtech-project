import { useState } from 'react';
import {
  Check,
  CheckCircle2,
  Cpu,
  Layers,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest } from '../api/client';
import type { StudentSkillItem, StudentSkillProfileData } from '../types/skills';

interface SkillOverviewPageProps {
  data: StudentSkillProfileData | null;
  loading: boolean;
  onRefresh: () => Promise<void>;
  onSelectSkill: (skillId: string) => void;
}

const PROF_COLORS: Record<string, string> = {
  EXPERT: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  ADVANCED: 'bg-indigo-100 text-indigo-800 border-indigo-200',
  INTERMEDIATE: 'bg-sky-100 text-sky-800 border-sky-200',
  BEGINNER: 'bg-amber-50 text-amber-700 border-amber-200',
  INSUFFICIENT_EVIDENCE: 'bg-slate-100 text-slate-600 border-slate-300',
};

const EV_COLORS: Record<string, string> = {
  VERIFIED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  PARTIALLY_SUPPORTED: 'bg-teal-50 text-teal-700 border-teal-200',
  SYSTEM_DETECTED: 'bg-blue-50 text-blue-700 border-blue-200',
  STUDENT_PROVIDED: 'bg-amber-50 text-amber-700 border-amber-200',
  NEEDS_REVIEW: 'bg-orange-50 text-orange-700 border-orange-200',
  UNVERIFIED: 'bg-slate-100 text-slate-600 border-slate-200',
};

export function SkillOverviewPage({
  data,
  loading,
  onRefresh,
  onSelectSkill,
}: SkillOverviewPageProps) {
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Add manual skill modal
  const [showAdd, setShowAdd] = useState(false);
  const [newSkillName, setNewSkillName] = useState('');
  const [newCategorySlug, setNewCategorySlug] = useState('');
  const [newProficiency, setNewProficiency] = useState('INTERMEDIATE');
  const [newNote, setNewNote] = useState('');

  if (loading && !data) {
    return <div className="p-8 text-sm text-slate-500">Loading Student Skill Profile...</div>;
  }

  if (!data) {
    return (
      <div className="p-6 bg-white rounded-2xl border border-rose-200 text-rose-700 text-sm">
        Unable to load skill profile.
      </div>
    );
  }

  const skills = data.skills || [];
  const verifiedSkills = skills.filter((s) => s.evidence_status === 'VERIFIED').length;
  const confirmedSkills = skills.filter((s) =>
    ['CONFIRMED', 'EDITED', 'STUDENT_ADDED'].includes(s.confirmation_status)
  ).length;
  const projectsAnalyzed = data.projects.length + data.github_repositories.length;
  const completeness = data.completeness;

  // Category distribution for Recharts
  const categoryCounts: Record<string, number> = {};
  skills.forEach((s) => {
    categoryCounts[s.category] = (categoryCounts[s.category] || 0) + 1;
  });
  const chartData = Object.entries(categoryCounts).map(([category, count]) => ({
    category: category.length > 18 ? `${category.slice(0, 16)}…` : category,
    count,
  }));

  const filteredSkills: StudentSkillItem[] =
    selectedCategory === 'ALL'
      ? skills
      : skills.filter((s) => s.category_slug === selectedCategory);

  async function handleRunExtraction() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ skills_detected_count: number; skills_updated_count: number }>(
        '/api/skills/extract',
        { method: 'POST', body: JSON.stringify({}) }
      );
      await onRefresh();
      setNotice(
        `Skill extraction completed (${res.skills_detected_count} new, ${res.skills_updated_count} refreshed).`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Skill extraction failed.');
    } finally {
      setBusy(false);
    }
  }

  async function handleQuickConfirm(skillId: string) {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/api/skills/${skillId}/confirm`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not confirm skill.');
    } finally {
      setBusy(false);
    }
  }

  async function handleQuickReject(skillId: string) {
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/api/skills/${skillId}/reject`, {
        method: 'POST',
        body: JSON.stringify({ reason: 'Removed by student during skill review.' }),
      });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reject skill.');
    } finally {
      setBusy(false);
    }
  }

  async function handleAddManualSkill(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await apiRequest('/api/skills/add', {
        method: 'POST',
        body: JSON.stringify({
          skill_name: newSkillName,
          category_slug: newCategorySlug || null,
          proficiency_claim: newProficiency,
          note: newNote || null,
        }),
      });
      setShowAdd(false);
      setNewSkillName('');
      setNewNote('');
      await onRefresh();
      setNotice('Skill added as STUDENT_PROVIDED.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to add skill.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Student Skill Profile Overview
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Evidence-backed technical skills extracted from your resume, GitHub repositories, projects, and verified external profiles.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            onClick={() => setShowAdd(!showAdd)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <Plus className="w-4 h-4" />
            Add Skill
          </button>
          <button
            onClick={handleRunExtraction}
            disabled={busy}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-xs disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy ? 'animate-spin' : ''}`} />
            Run Skill Extraction
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>
      )}
      {notice && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>
      )}

      {/* Add Manual Skill Modal */}
      {showAdd && (
        <form
          onSubmit={handleAddManualSkill}
          className="bg-white rounded-2xl border border-indigo-200 p-5 shadow-xs space-y-3"
        >
          <div className="flex items-center justify-between">
            <h3 className="font-bold text-sm text-slate-900">
              Add Missing Skill (Labeled STUDENT_PROVIDED)
            </h3>
            <button type="button" onClick={() => setShowAdd(false)}>
              <X className="w-4 h-4 text-slate-400" />
            </button>
          </div>
          <div className="grid sm:grid-cols-3 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Skill Name</label>
              <input
                type="text"
                required
                value={newSkillName}
                onChange={(e) => setNewSkillName(e.target.value)}
                placeholder="e.g., Docker, PostgreSQL, GraphQL"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Category (Optional)</label>
              <select
                value={newCategorySlug}
                onChange={(e) => setNewCategorySlug(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="">Auto-detect</option>
                {data.categories.map((c) => (
                  <option key={c.slug} value={c.slug}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Self-Assessed Level</label>
              <select
                value={newProficiency}
                onChange={(e) => setNewProficiency(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="BEGINNER">BEGINNER</option>
                <option value="INTERMEDIATE">INTERMEDIATE</option>
                <option value="ADVANCED">ADVANCED</option>
                <option value="INSUFFICIENT_EVIDENCE">INSUFFICIENT_EVIDENCE</option>
              </select>
            </div>
          </div>
          <input
            type="text"
            value={newNote}
            onChange={(e) => setNewNote(e.target.value)}
            placeholder="Brief note or project context..."
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
          />
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
            >
              Add to Skill Profile
            </button>
          </div>
        </form>
      )}

      {/* KPI Row (Strictly separates Completeness, Evidence, Proficiency) */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase text-slate-500">Identified Skills</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{skills.length}</p>
        </div>
        <div className="bg-white rounded-2xl border border-emerald-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase text-emerald-700">Verified Evidence</p>
          <p className="text-2xl font-bold text-emerald-700 mt-1">{verifiedSkills}</p>
        </div>
        <div className="bg-white rounded-2xl border border-indigo-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase text-indigo-700">Student Confirmed</p>
          <p className="text-2xl font-bold text-indigo-700 mt-1">{confirmedSkills}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase text-slate-500">Projects Analyzed</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{projectsAnalyzed}</p>
        </div>
        <div className="col-span-2 lg:col-span-1 bg-white rounded-2xl border border-amber-200 p-4 shadow-xs">
          <p className="text-xs font-semibold uppercase text-amber-700">Completeness</p>
          <p className="text-2xl font-bold text-amber-700 mt-1">
            {completeness.completeness_percentage}%
          </p>
          <div className="w-full bg-slate-100 rounded-full h-1.5 mt-2">
            <div
              className="bg-amber-500 h-1.5 rounded-full"
              style={{ width: `${completeness.completeness_percentage}%` }}
            />
          </div>
        </div>
      </div>

      {/* Category Chart + Completeness Card */}
      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Layers className="w-4 h-4 text-indigo-600" />
              Skills by Category
            </h2>
          </div>
          {chartData.length > 0 ? (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 16, left: 16, bottom: 32 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="category" tick={{ fontSize: 10, fill: '#475569' }} angle={-18} textAnchor="end" interval={0} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} />
                  <Tooltip />
                  <Bar dataKey="count" name="Skills" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-xs text-slate-500 py-8 text-center">
              Upload a resume, add a project, or run Skill Extraction to populate category distribution.
            </p>
          )}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-amber-500" />
            Profile Completeness ({completeness.completeness_percentage}%)
          </h2>
          <p className="text-xs text-slate-500">{completeness.note}</p>
          <div className="space-y-1.5 max-h-44 overflow-y-auto pr-1">
            {completeness.completed_sections.map((s) => (
              <div key={s.key} className="flex items-center gap-2 text-xs text-emerald-700">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                <span>{s.label}</span>
              </div>
            ))}
            {completeness.missing_sections.map((s) => (
              <div key={s.key} className="flex items-center gap-2 text-xs text-slate-500">
                <span className="w-3.5 h-3.5 rounded-full border border-slate-300 inline-block shrink-0" />
                <span>Missing: {s.label}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Category Filter Pills */}
      <div className="flex flex-wrap gap-2">
        <button
          onClick={() => setSelectedCategory('ALL')}
          className={`px-3 py-1.5 rounded-full text-xs font-semibold border transition ${
            selectedCategory === 'ALL'
              ? 'bg-slate-900 text-white border-slate-900'
              : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
          }`}
        >
          All Categories ({skills.length})
        </button>
        {data.categories
          .filter((c) => skills.some((s) => s.category_slug === c.slug))
          .map((c) => (
            <button
              key={c.slug}
              onClick={() => setSelectedCategory(c.slug)}
              className={`px-3 py-1.5 rounded-full text-xs font-semibold border transition ${
                selectedCategory === c.slug
                  ? 'bg-indigo-600 text-white border-indigo-600'
                  : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
              }`}
            >
              {c.name} ({skills.filter((s) => s.category_slug === c.slug).length})
            </button>
          ))}
      </div>

      {/* Skill Confirmation & Matrix Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-indigo-600" />
            Extracted Skills & Confirmation Queue
          </h2>
          <span className="text-xs text-slate-500">{filteredSkills.length} skill(s)</span>
        </div>

        {filteredSkills.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No skills detected yet. Upload a resume or analyze your GitHub profile, then click Run Skill Extraction.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="py-3 px-4">Skill & Category</th>
                  <th className="py-3 px-4">Proficiency</th>
                  <th className="py-3 px-4">Evidence Status</th>
                  <th className="py-3 px-4">Confidence & Sources</th>
                  <th className="py-3 px-4">Confirmation</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredSkills.map((sk) => (
                  <tr key={sk.id} className="hover:bg-slate-50/70 transition">
                    <td className="py-3.5 px-4">
                      <button
                        onClick={() => onSelectSkill(sk.id)}
                        className="font-bold text-indigo-700 hover:underline text-left"
                      >
                        {sk.name}
                      </button>
                      <p className="text-xs text-slate-500">{sk.category}</p>
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`inline-flex px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                          PROF_COLORS[sk.proficiency_level] || PROF_COLORS.INSUFFICIENT_EVIDENCE
                        }`}
                      >
                        {sk.proficiency_level}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium border ${
                          EV_COLORS[sk.evidence_status] || EV_COLORS.UNVERIFIED
                        }`}
                      >
                        {sk.evidence_status === 'VERIFIED' && <ShieldCheck className="w-3 h-3" />}
                        {sk.evidence_status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="text-xs font-semibold text-slate-800">
                        {Math.round(sk.evidence_confidence * 100)}% conf • {sk.evidence_count} ev.
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {(sk.sources || []).join(', ')}
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="text-xs font-semibold text-slate-700">
                        {sk.confirmation_status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {sk.confirmation_status === 'PENDING' && (
                          <button
                            onClick={() => handleQuickConfirm(sk.id)}
                            title="Confirm skill"
                            className="p-1.5 rounded-lg bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                        )}
                        <button
                          onClick={() => onSelectSkill(sk.id)}
                          className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold"
                        >
                          Details
                        </button>
                        <button
                          onClick={() => handleQuickReject(sk.id)}
                          title="Reject skill"
                          className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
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
