import { useState } from 'react';
import {
  Edit3,
  ExternalLink,
  FolderGit2,
  GitBranch,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type { StudentProjectItem, StudentSkillProfileData } from '../types/skills';

interface ProjectsAndGitHubPageProps {
  data: StudentSkillProfileData | null;
  onRefresh: () => Promise<void>;
}

export function ProjectsAndGitHubPage({ data, onRefresh }: ProjectsAndGitHubPageProps) {
  const [ghInput, setGhInput] = useState('');
  const [analyzingGh, setAnalyzingGh] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [savingProj, setSavingProj] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Project fields
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [repoUrl, setRepoUrl] = useState('');
  const [liveUrl, setLiveUrl] = useState('');
  const [technologies, setTechnologies] = useState('');
  const [contribution, setContribution] = useState('');
  const [category, setCategory] = useState('Web Development');
  const [hasDocs, setHasDocs] = useState(true);
  const [hasTests, setHasTests] = useState(false);

  function startEdit(p: StudentProjectItem) {
    setEditingId(p.id);
    setTitle(p.title);
    setDescription(p.description || '');
    setRepoUrl(p.repository_url || '');
    setLiveUrl(p.live_deployment_url || '');
    setTechnologies(p.technologies.map((t) => t.name).join(', '));
    setContribution(p.student_contribution || '');
    setCategory(p.project_category || 'Web Development');
    setHasDocs(p.has_documentation);
    setHasTests(p.has_tests);
    setShowForm(true);
  }

  function resetForm() {
    setEditingId(null);
    setTitle('');
    setDescription('');
    setRepoUrl('');
    setLiveUrl('');
    setTechnologies('');
    setContribution('');
    setCategory('Web Development');
    setHasDocs(true);
    setHasTests(false);
    setShowForm(false);
  }

  async function handleSaveProject(e: React.FormEvent) {
    e.preventDefault();
    setSavingProj(true);
    setError(null);
    setNotice(null);
    try {
      const body = {
        title,
        description: description || null,
        repository_url: repoUrl || null,
        live_deployment_url: liveUrl || null,
        technologies: technologies
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
        student_contribution: contribution || null,
        project_category: category,
        has_documentation: hasDocs,
        has_tests: hasTests,
      };
      if (editingId) {
        await apiRequest(`/api/skills/projects/${editingId}`, {
          method: 'PUT',
          body: JSON.stringify(body),
        });
      } else {
        await apiRequest('/api/skills/projects', {
          method: 'POST',
          body: JSON.stringify(body),
        });
      }
      await apiRequest('/api/skills/extract', { method: 'POST', body: JSON.stringify({}) });
      resetForm();
      await onRefresh();
      setNotice('Project saved and project-to-skill mapping updated.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save project.');
    } finally {
      setSavingProj(false);
    }
  }

  async function handleDeleteProject(projectId: string) {
    setError(null);
    try {
      await apiRequest(`/api/skills/projects/${projectId}`, { method: 'DELETE' });
      await apiRequest('/api/skills/extract', { method: 'POST', body: JSON.stringify({}) });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete project.');
    }
  }

  async function handleAnalyzeGitHub(e: React.FormEvent) {
    e.preventDefault();
    setAnalyzingGh(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ repositories_analyzed: number; github_username: string }>(
        '/api/skills/github/analyze',
        {
          method: 'POST',
          body: JSON.stringify({
            github_url_or_username: ghInput.trim() || null,
            run_extraction: true,
          }),
        }
      );
      await onRefresh();
      setNotice(
        `Analyzed ${res.repositories_analyzed} public repositories for @${res.github_username} and refreshed skills.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'GitHub analysis failed.');
    } finally {
      setAnalyzingGh(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Projects & GitHub Repository Analysis
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Add projects with your contribution or analyze permitted public GitHub repositories for language, framework, and classification evidence.
          </p>
        </div>
        <button
          onClick={() => {
            resetForm();
            setShowForm(true);
          }}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-xs"
        >
          <Plus className="w-4 h-4" />
          Add Project
        </button>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>}

      {/* GitHub Analyzer Trigger */}
      <form
        onSubmit={handleAnalyzeGitHub}
        className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-col sm:flex-row gap-3 items-end"
      >
        <div className="flex-1 w-full">
          <label className="block text-xs font-semibold text-slate-700 mb-1">
            GitHub Profile URL or Username (reuses verified GitHub integration)
          </label>
          <input
            type="text"
            value={ghInput}
            onChange={(e) => setGhInput(e.target.value)}
            placeholder="https://github.com/username (or leave blank to use linked GitHub profile)"
            className="w-full px-3.5 py-2 rounded-xl border border-slate-300 text-sm"
          />
        </div>
        <button
          type="submit"
          disabled={analyzingGh}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold shrink-0 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${analyzingGh ? 'animate-spin' : ''}`} />
          {analyzingGh ? 'Analyzing Repos...' : 'Analyze GitHub Repositories'}
        </button>
      </form>

      {/* Add/Edit Project Form */}
      {showForm && (
        <form
          onSubmit={handleSaveProject}
          className="bg-white rounded-2xl border border-indigo-200 p-6 shadow-xs space-y-4"
        >
          <h3 className="font-bold text-sm text-slate-900">
            {editingId ? 'Edit Project' : 'Add New Project'}
          </h3>
          <div className="grid sm:grid-cols-2 gap-4 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Project Name</label>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Stock Trading Simulation"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                {[
                  'Web Development',
                  'Backend Development',
                  'Machine Learning',
                  'Artificial Intelligence',
                  'Data Science',
                  'Database Applications',
                  'Mobile Development',
                  'Competitive Programming',
                  'Systems Programming',
                ].map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Repository URL</label>
              <input
                type="url"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                placeholder="https://github.com/username/project"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Live Deployment URL</label>
              <input
                type="url"
                value={liveUrl}
                onChange={(e) => setLiveUrl(e.target.value)}
                placeholder="https://my-project.pages.dev"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
          </div>
          <div className="text-xs">
            <label className="block font-semibold text-slate-700 mb-1">
              Technologies Used (comma-separated)
            </label>
            <input
              type="text"
              value={technologies}
              onChange={(e) => setTechnologies(e.target.value)}
              placeholder="React, Python, Flask, MySQL, SQLAlchemy"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div className="text-xs">
            <label className="block font-semibold text-slate-700 mb-1">Description</label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div className="text-xs">
            <label className="block font-semibold text-slate-700 mb-1">Your Personal Contribution</label>
            <input
              type="text"
              value={contribution}
              onChange={(e) => setContribution(e.target.value)}
              placeholder="Implemented backend REST endpoints and MySQL schema"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div className="flex flex-wrap gap-4 text-xs">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={hasDocs} onChange={(e) => setHasDocs(e.target.checked)} />
              Includes README / Documentation
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={hasTests} onChange={(e) => setHasTests(e.target.checked)} />
              Includes Automated Tests
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={resetForm} className="px-3 py-1.5 text-xs font-semibold text-slate-600">
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingProj}
              className="px-4 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
            >
              {savingProj ? 'Saving...' : 'Save Project & Extract Skills'}
            </button>
          </div>
        </form>
      )}

      {/* Student Projects Grid */}
      <div className="space-y-3">
        <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
          <FolderGit2 className="w-4 h-4 text-indigo-600" />
          Student Projects ({data?.projects.length || 0})
        </h2>
        <div className="grid md:grid-cols-2 gap-4">
          {(data?.projects || []).map((p) => (
            <div key={p.id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="text-[11px] font-semibold uppercase text-indigo-600">
                    {p.project_category || 'Project'}
                  </span>
                  <h3 className="font-bold text-slate-900">{p.title}</h3>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => startEdit(p)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-indigo-50"
                  >
                    <Edit3 className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => handleDeleteProject(p.id)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
              {p.description && <p className="text-xs text-slate-600">{p.description}</p>}
              {p.student_contribution && (
                <p className="text-xs text-slate-700 bg-slate-50 p-2.5 rounded-xl border border-slate-100">
                  <strong>Contribution:</strong> {p.student_contribution}
                </p>
              )}
              <div className="flex flex-wrap gap-1.5">
                {p.technologies.map((t) => (
                  <span
                    key={t.name}
                    className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 text-[11px] font-semibold"
                  >
                    {t.name}
                  </span>
                ))}
              </div>
              <div className="flex items-center gap-3 text-xs pt-1">
                {p.repository_url && (
                  <a href={p.repository_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline inline-flex items-center gap-1">
                    Repository <ExternalLink className="w-3 h-3" />
                  </a>
                )}
                {p.live_deployment_url && (
                  <a href={p.live_deployment_url} target="_blank" rel="noreferrer" className="text-emerald-700 hover:underline inline-flex items-center gap-1">
                    Live Demo <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Analyzed GitHub Repositories */}
      <div className="space-y-3">
        <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-slate-800" />
          Analyzed GitHub Repositories ({data?.github_repositories.length || 0})
        </h2>
        <div className="grid md:grid-cols-2 gap-4">
          {(data?.github_repositories || []).map((repo) => (
            <div key={repo.id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <span className="text-[11px] font-semibold uppercase text-emerald-700">
                    {repo.project_category}
                  </span>
                  <h3 className="font-bold text-slate-900 text-sm">{repo.repo_name}</h3>
                </div>
                <a href={repo.repo_url} target="_blank" rel="noreferrer" className="text-xs font-semibold text-indigo-600 hover:underline inline-flex items-center gap-1">
                  GitHub <ExternalLink className="w-3 h-3" />
                </a>
              </div>
              {repo.description && <p className="text-xs text-slate-600">{repo.description}</p>}
              <div className="flex flex-wrap gap-1.5">
                {repo.detected_technologies.map((tech) => (
                  <span key={tech} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">
                    {tech}
                  </span>
                ))}
              </div>
              {repo.classification_evidence.length > 0 && (
                <p className="text-[11px] text-slate-500">
                  Evidence: {repo.classification_evidence.join('; ')}
                </p>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
