import { useEffect, useState } from 'react';
import { Eye, MessageSquarePlus, Search, X } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { TnpStudentDossier, TnpStudentRow } from '../../types/tnp';

export function TnpStudentDirectoryTab() {
  const [students, setStudents] = useState<TnpStudentRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);

  const [q, setQ] = useState('');
  const [batch, setBatch] = useState('');
  const [branch, setBranch] = useState('');
  const [minCgpa, setMinCgpa] = useState('');
  const [dossier, setDossier] = useState<TnpStudentDossier | null>(null);
  const [remarkContent, setRemarkContent] = useState('');
  const [remarkType, setRemarkType] = useState('ADMIN_REMARK');
  const [remarkVis, setRemarkVis] = useState('TNP_ONLY');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(targetPage = 1) {
    setError(null);
    try {
      const qs = new URLSearchParams();
      qs.set('page', String(targetPage));
      qs.set('page_size', '12');
      if (q.trim()) qs.set('q', q.trim());
      if (batch.trim()) qs.set('batch', batch.trim());
      if (branch.trim()) qs.set('branch', branch.trim());
      if (minCgpa.trim()) qs.set('min_cgpa', minCgpa.trim());
      const res = await apiRequest<{
        students: TnpStudentRow[];
        total: number;
        page: number;
        total_pages: number;
      }>(`/api/tnp/students?${qs.toString()}`);
      setStudents(res.students || []);
      setTotal(res.total || 0);
      setPage(res.page || 1);
      setTotalPages(res.total_pages || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load students.');
    }
  }

  useEffect(() => {
    load(1);
  }, []);

  async function openDossier(studentId: string) {
    setError(null);
    try {
      const res = await apiRequest<TnpStudentDossier>(`/api/tnp/students/${studentId}`);
      setDossier(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load student dossier.');
    }
  }

  async function handleAddRemark(e: React.FormEvent) {
    e.preventDefault();
    if (!dossier || !remarkContent.trim()) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/tnp/students/${dossier.basic.student_id}/remarks`, {
        method: 'POST',
        body: JSON.stringify({ remark_type: remarkType, visibility: remarkVis, content: remarkContent }),
      });
      setRemarkContent('');
      setNotice('T&P administrative remark saved.');
      await openDossier(dossier.basic.student_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save remark.');
    }
  }

  return (
    <div className="space-y-5 text-xs">
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>}
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}

      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <input placeholder="Search name/email/roll..." value={q} onChange={(e) => setQ(e.target.value)} className="px-3 py-1.5 rounded-xl border border-slate-300" />
          <input placeholder="Batch (e.g. 2026)" value={batch} onChange={(e) => setBatch(e.target.value)} className="w-28 px-3 py-1.5 rounded-xl border border-slate-300" />
          <input placeholder="Branch" value={branch} onChange={(e) => setBranch(e.target.value)} className="w-32 px-3 py-1.5 rounded-xl border border-slate-300" />
          <input placeholder="Min CGPA" value={minCgpa} onChange={(e) => setMinCgpa(e.target.value)} className="w-24 px-3 py-1.5 rounded-xl border border-slate-300" />
        </div>
        <button onClick={() => load(1)} className="inline-flex items-center gap-1 px-4 py-1.5 rounded-xl bg-indigo-600 text-white font-semibold">
          <Search className="w-3.5 h-3.5" /> Search ({total})
        </button>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <th className="p-3">Student</th>
              <th className="p-3">Branch / Batch</th>
              <th className="p-3">CGPA</th>
              <th className="p-3">Completeness</th>
              <th className="p-3">Verified Profiles</th>
              <th className="p-3">Assessments</th>
              <th className="p-3">Eligible Drives</th>
              <th className="p-3">Action</th>
            </tr>
          </thead>
          <tbody>
            {students.length === 0 ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">No students match filters.</td></tr>
            ) : (
              students.map((s) => (
                <tr key={s.student_id} className="border-b border-slate-100 hover:bg-slate-50">
                  <td className="p-3">
                    <p className="font-bold text-slate-900">{s.full_name}</p>
                    <p className="text-slate-500">{s.email}</p>
                  </td>
                  <td className="p-3">{s.department || 'N/A'} • {s.graduation_year || 'N/A'}</td>
                  <td className="p-3 font-semibold">{s.cgpa ?? 'INSUFFICIENT_DATA'}</td>
                  <td className="p-3">{s.readiness.profile_completeness_pct !== null ? `${s.readiness.profile_completeness_pct}%` : 'INSUFFICIENT_DATA'}</td>
                  <td className="p-3">{s.readiness.verified_profiles_count} / {s.readiness.total_profiles_count}</td>
                  <td className="p-3">{s.readiness.assessments_completed} ({s.readiness.avg_assessment_pct !== null ? `${s.readiness.avg_assessment_pct}%` : 'N/A'})</td>
                  <td className="p-3">{s.readiness.eligible_drives_count} {s.is_placed ? '• PLACED' : ''}</td>
                  <td className="p-3">
                    <button onClick={() => openDossier(s.student_id)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-900 text-white font-semibold">
                      <Eye className="w-3 h-3" /> Dossier
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex justify-center gap-2">
          <button disabled={page <= 1} onClick={() => load(page - 1)} className="px-3 py-1 rounded-lg border border-slate-300 disabled:opacity-40">Prev</button>
          <span className="px-3 py-1">Page {page} of {totalPages}</span>
          <button disabled={page >= totalPages} onClick={() => load(page + 1)} className="px-3 py-1 rounded-lg border border-slate-300 disabled:opacity-40">Next</button>
        </div>
      )}

      {dossier && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full p-6 space-y-4 shadow-2xl max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-start border-b border-slate-200 pb-3">
              <div>
                <h3 className="font-bold text-slate-900 text-base">{dossier.basic.full_name}</h3>
                <p className="text-slate-500">{dossier.basic.email} • {dossier.basic.department} • Batch {dossier.basic.graduation_year}</p>
              </div>
              <button onClick={() => setDossier(null)}><X className="w-5 h-5 text-slate-400" /></button>
            </div>

            <div className="grid sm:grid-cols-3 gap-3">
              <div className="p-3 rounded-xl bg-slate-50">CGPA: <strong>{dossier.academics?.cgpa ?? 'Missing'}</strong></div>
              <div className="p-3 rounded-xl bg-slate-50">Completeness: <strong>{dossier.basic.completeness_percentage ?? 0}%</strong></div>
              <div className="p-3 rounded-xl bg-slate-50">Skills: <strong>{dossier.skills.length}</strong> • Projects: <strong>{dossier.projects.length}</strong></div>
            </div>

            <div className="space-y-1.5">
              <h4 className="font-bold text-slate-800">Applications & Offers</h4>
              {dossier.applications.length === 0 ? <p className="text-slate-500">No applications.</p> : dossier.applications.map((a) => (
                <div key={a.id} className="p-2 rounded-lg bg-slate-50 flex justify-between">
                  <span>{a.company_name} — {a.role_title}</span>
                  <span className="font-semibold text-indigo-700">{a.status}</span>
                </div>
              ))}
            </div>

            <form onSubmit={handleAddRemark} className="p-4 rounded-xl border border-slate-200 space-y-2">
              <h4 className="font-bold text-slate-900 flex items-center gap-1.5"><MessageSquarePlus className="w-4 h-4 text-indigo-600" /> Add T&P Remark / Missing-Info Request</h4>
              <div className="grid grid-cols-2 gap-2">
                <select value={remarkType} onChange={(e) => setRemarkType(e.target.value)} className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white">
                  <option value="ADMIN_REMARK">ADMIN_REMARK</option>
                  <option value="MISSING_INFO_REQUEST">MISSING_INFO_REQUEST</option>
                  <option value="VERIFICATION_REQUEST">VERIFICATION_REQUEST</option>
                </select>
                <select value={remarkVis} onChange={(e) => setRemarkVis(e.target.value)} className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white">
                  <option value="TNP_ONLY">TNP_ONLY (Private)</option>
                  <option value="STUDENT_VISIBLE">STUDENT_VISIBLE</option>
                </select>
              </div>
              <textarea required rows={2} value={remarkContent} onChange={(e) => setRemarkContent(e.target.value)} placeholder="Record official remark or missing verification request..." className="w-full px-3 py-2 rounded-lg border border-slate-300" />
              <button type="submit" className="px-3.5 py-1.5 rounded-lg bg-indigo-600 text-white font-semibold">Save Remark</button>
            </form>

            {dossier.admin_remarks.length > 0 && (
              <div className="space-y-1.5">
                <h4 className="font-bold text-slate-800">Recorded T&P Remarks</h4>
                {dossier.admin_remarks.map((r) => (
                  <div key={r.id} className="p-2.5 rounded-lg bg-amber-50 border border-amber-200">
                    <span className="font-bold">{r.remark_type} ({r.visibility}):</span> {r.content}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
