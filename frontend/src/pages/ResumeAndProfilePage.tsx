import { useState } from 'react';
import {
  CheckCircle2,
  FileText,
  Save,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { apiRequest, uploadMultipart } from '../api/client';
import type { ParsedResumeItem, StudentSkillProfileData } from '../types/skills';

interface ResumeAndProfilePageProps {
  data: StudentSkillProfileData | null;
  onRefresh: () => Promise<void>;
}

export function ResumeAndProfilePage({ data, onRefresh }: ResumeAndProfilePageProps) {
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [previewResume, setPreviewResume] = useState<ParsedResumeItem | null>(
    data?.resumes?.[0] || null
  );

  // Student info form state initialized from backend
  const [fullName, setFullName] = useState(data?.student.full_name || '');
  const [summary, setSummary] = useState(data?.profile.professional_summary || '');
  const [college, setCollege] = useState(data?.academic_details.college_name || '');
  const [department, setDepartment] = useState(data?.academic_details.department || '');
  const [academicYear, setAcademicYear] = useState<string>(
    data?.academic_details.current_academic_year ? String(data.academic_details.current_academic_year) : ''
  );
  const [gradYear, setGradYear] = useState<string>(
    data?.academic_details.graduation_year ? String(data.academic_details.graduation_year) : ''
  );
  const [cgpa, setCgpa] = useState<string>(
    data?.academic_details.cgpa !== null && data?.academic_details.cgpa !== undefined
      ? String(data.academic_details.cgpa)
      : ''
  );
  const [targetRoles, setTargetRoles] = useState(
    (data?.profile.target_roles || []).join(', ')
  );
  const [specializations, setSpecializations] = useState(
    (data?.profile.areas_of_specialization || []).join(', ')
  );
  const [languages, setLanguages] = useState(
    (data?.profile.manual_skills?.programming_languages || []).join(', ')
  );
  const [frameworks, setFrameworks] = useState(
    (data?.profile.manual_skills?.frameworks || []).join(', ')
  );
  const [databases, setDatabases] = useState(
    (data?.profile.manual_skills?.databases || []).join(', ')
  );
  const [tools, setTools] = useState(
    (data?.profile.manual_skills?.development_tools || []).join(', ')
  );
  const [csSubjects, setCsSubjects] = useState(
    (data?.profile.manual_skills?.core_cs_subjects || []).join(', ')
  );
  const [certificationsText, setCertificationsText] = useState(
    (data?.profile.certifications || [])
      .map((c) => (typeof c === 'string' ? c : String((c as Record<string, unknown>).name || '')))
      .filter(Boolean)
      .join(', ')
  );

  function splitCsv(val: string): string[] {
    return val
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  }

  async function handleFile(file: File) {
    setError(null);
    setNotice(null);
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.pdf') && !lower.endsWith('.docx')) {
      setError('Invalid file format. Please upload a PDF or DOCX resume.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('File exceeds 5 MB limit.');
      return;
    }

    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const res = await uploadMultipart<{
        resume_id: string;
        original_filename: string;
        parsing_status: string;
        parsed_payload: ParsedResumeItem['parsed_payload'];
      }>('/api/skills/resume/upload', form);

      setPreviewResume({
        id: res.resume_id,
        original_filename: res.original_filename,
        file_extension: lower.endsWith('.pdf') ? '.pdf' : '.docx',
        file_size_bytes: file.size,
        parsing_status: res.parsing_status,
        parsed_payload: res.parsed_payload,
        confirmed_payload: null,
        uploaded_at: new Date().toISOString(),
      });
      setNotice('Resume parsed successfully! Review extracted details below and click Confirm & Extract.');
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Resume upload failed.');
    } finally {
      setUploading(false);
    }
  }

  async function handleConfirmResume(resumeId: string) {
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/skills/resume/${resumeId}/confirm`, {
        method: 'POST',
        body: JSON.stringify({ run_extraction: true }),
      });
      setNotice('Resume confirmed and skills extracted into your Skill Profile.');
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to confirm resume.');
    }
  }

  async function handleDeleteResume(resumeId: string) {
    setError(null);
    try {
      await apiRequest(`/api/skills/resume/${resumeId}`, { method: 'DELETE' });
      if (previewResume?.id === resumeId) setPreviewResume(null);
      setNotice('Resume and associated resume-only evidence revoked.');
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to revoke resume.');
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    setSavingProfile(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest('/api/skills/profile', {
        method: 'POST',
        body: JSON.stringify({
          full_name: fullName || null,
          professional_summary: summary || null,
          target_roles: splitCsv(targetRoles),
          areas_of_specialization: splitCsv(specializations),
          manual_skills: {
            programming_languages: splitCsv(languages),
            frameworks: splitCsv(frameworks),
            databases: splitCsv(databases),
            development_tools: splitCsv(tools),
            core_cs_subjects: splitCsv(csSubjects),
          },
          certifications: splitCsv(certificationsText).map((name) => ({ name })),
          academic_details: {
            college_name: college || null,
            department: department || null,
            current_academic_year: academicYear ? Number(academicYear) : null,
            graduation_year: gradYear ? Number(gradYear) : null,
            cgpa: cgpa ? Number(cgpa) : null,
            cgpa_scale: 10.0,
          },
        }),
      });
      await apiRequest('/api/skills/extract', { method: 'POST', body: JSON.stringify({}) });
      await onRefresh();
      setNotice('Student profile saved and skill extraction updated.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save student profile.');
    } finally {
      setSavingProfile(false);
    }
  }

  const activeResume = previewResume || data?.resumes?.[0] || null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
          Student Information & Resume Parser
        </h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Upload a PDF or DOCX resume for structured extraction and maintain your academic & technical background.
        </p>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm">{notice}</div>}

      {/* Resume Drag-and-Drop Upload */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
        <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
          <FileText className="w-4 h-4 text-indigo-600" />
          Resume Upload (PDF / DOCX, max 5 MB)
        </h2>

        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) handleFile(f);
          }}
          className={`flex flex-col items-center justify-center border-2 border-dashed rounded-2xl p-8 cursor-pointer transition ${
            dragging
              ? 'border-indigo-500 bg-indigo-50/50'
              : 'border-slate-300 hover:border-indigo-400 bg-slate-50/40'
          }`}
        >
          <UploadCloud className="w-10 h-10 text-indigo-500 mb-2" />
          <p className="text-sm font-semibold text-slate-800">
            {uploading ? 'Uploading & Parsing Resume...' : 'Drag & drop PDF or DOCX here, or click to browse'}
          </p>
          <p className="text-xs text-slate-500 mt-1">
            Stored privately. Resume skills are tagged STUDENT_PROVIDED and never marked VERIFIED without corroborating evidence.
          </p>
          <input
            type="file"
            accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleFile(f);
            }}
          />
        </label>

        {activeResume && (
          <div className="p-4 rounded-xl border border-slate-200 bg-slate-50 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-sm font-bold text-slate-900">{activeResume.original_filename}</p>
                <p className="text-xs text-slate-500">
                  Status: <strong>{activeResume.parsing_status}</strong> •{' '}
                  {Math.round(activeResume.file_size_bytes / 1024)} KB
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleConfirmResume(activeResume.id)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-semibold"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Confirm & Extract Skills
                </button>
                <button
                  type="button"
                  onClick={() => handleDeleteResume(activeResume.id)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-rose-200 bg-white text-rose-600 text-xs font-semibold"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Revoke
                </button>
              </div>
            </div>

            {activeResume.parsed_payload.skills && (
              <div>
                <p className="text-xs font-semibold text-slate-700 mb-1.5">
                  Extracted Skills ({activeResume.parsed_payload.skills.length}) — Extraction Confidence Only:
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {activeResume.parsed_payload.skills.map((s) => (
                    <span
                      key={s.skill}
                      className="px-2.5 py-0.5 rounded-full bg-white border border-slate-200 text-xs font-medium text-slate-700"
                    >
                      {s.skill} ({Math.round(s.confidence * 100)}%)
                    </span>
                  ))}
                </div>
              </div>
            )}

            {activeResume.parsed_payload.projects && activeResume.parsed_payload.projects.length > 0 && (
              <div>
                <p className="text-xs font-semibold text-slate-700 mb-1">
                  Extracted Projects ({activeResume.parsed_payload.projects.length}):
                </p>
                <ul className="list-disc pl-5 text-xs text-slate-600 space-y-0.5">
                  {activeResume.parsed_payload.projects.map((p, idx) => (
                    <li key={idx}>
                      <strong>{p.title}</strong>
                      {p.technologies.length > 0 ? ` — ${p.technologies.join(', ')}` : ''}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Student & Academic Profile Form */}
      <form
        onSubmit={handleSaveProfile}
        className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-5"
      >
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-sm text-slate-900">Basic, Academic & Technical Information</h2>
          <button
            type="submit"
            disabled={savingProfile}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold disabled:opacity-50"
          >
            <Save className="w-3.5 h-3.5" />
            {savingProfile ? 'Saving...' : 'Save Profile & Re-Extract'}
          </button>
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Full Name</label>
            <input
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">College / Institution</label>
            <input
              type="text"
              value={college}
              onChange={(e) => setCollege(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Department / Branch</label>
            <input
              type="text"
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Current Academic Year</label>
            <input
              type="number"
              min={1}
              max={6}
              value={academicYear}
              onChange={(e) => setAcademicYear(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Graduation Year</label>
            <input
              type="number"
              min={2020}
              max={2035}
              value={gradYear}
              onChange={(e) => setGradYear(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">CGPA (Scale 10)</label>
            <input
              type="number"
              step="0.01"
              min={0}
              max={10}
              value={cgpa}
              onChange={(e) => setCgpa(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
        </div>

        <div className="text-xs">
          <label className="block font-semibold text-slate-700 mb-1">Professional Summary</label>
          <textarea
            rows={2}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="Summarize your technical focus and engineering background..."
            className="w-full px-3 py-2 rounded-xl border border-slate-300"
          />
        </div>

        <div className="grid sm:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Programming Languages (comma-separated)</label>
            <input
              type="text"
              value={languages}
              onChange={(e) => setLanguages(e.target.value)}
              placeholder="Python, C++, TypeScript, SQL"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Frameworks & Libraries</label>
            <input
              type="text"
              value={frameworks}
              onChange={(e) => setFrameworks(e.target.value)}
              placeholder="React, FastAPI, Flask"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Databases</label>
            <input
              type="text"
              value={databases}
              onChange={(e) => setDatabases(e.target.value)}
              placeholder="PostgreSQL, MySQL, MongoDB"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Development Tools</label>
            <input
              type="text"
              value={tools}
              onChange={(e) => setTools(e.target.value)}
              placeholder="Git, Docker, Pytest"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Core CS Subjects</label>
            <input
              type="text"
              value={csSubjects}
              onChange={(e) => setCsSubjects(e.target.value)}
              placeholder="Data Structures and Algorithms, DBMS, OS, CN"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Target Job Roles</label>
            <input
              type="text"
              value={targetRoles}
              onChange={(e) => setTargetRoles(e.target.value)}
              placeholder="Backend Engineer, Full-Stack Developer"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Areas of Specialization</label>
            <input
              type="text"
              value={specializations}
              onChange={(e) => setSpecializations(e.target.value)}
              placeholder="Distributed Systems, Applied ML"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Certifications</label>
            <input
              type="text"
              value={certificationsText}
              onChange={(e) => setCertificationsText(e.target.value)}
              placeholder="AWS Cloud Practitioner, TensorFlow Developer"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
        </div>
      </form>
    </div>
  );
}
