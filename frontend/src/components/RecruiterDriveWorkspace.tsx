import { useEffect, useState } from 'react';
import { Award, Calendar, CheckCircle2, Download, Plus, RefreshCw, Send, XCircle } from 'lucide-react';
import { apiRequest } from '../api/client';
import type {
  CompanyItem,
  DriveApplicantRecord,
  InterviewScheduleItem,
  ManagedDriveItem,
  PlacementOfferItem,
} from '../types/placement';

export function RecruiterDriveWorkspace() {
  const [companies, setCompanies] = useState<CompanyItem[]>([]);
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [selectedDriveId, setSelectedDriveId] = useState<string>('');
  const [applicants, setApplicants] = useState<DriveApplicantRecord[]>([]);
  const [schedules, setSchedules] = useState<InterviewScheduleItem[]>([]);
  const [offers, setOffers] = useState<PlacementOfferItem[]>([]);

  const [driveForm, setDriveForm] = useState({
    company_id: '',
    title: '',
    role_title: '',
    job_location: 'Bengaluru',
    work_mode: 'HYBRID',
    compensation_range: '',
    min_cgpa: '7.0',
    raw_jd_text: '',
    submit_for_approval: true,
  });

  // Modals for Scheduling & Offer Release
  const [scheduleTarget, setScheduleTarget] = useState<DriveApplicantRecord | null>(null);
  const [scheduleForm, setScheduleForm] = useState({
    round_name: 'Technical Round 1',
    interview_type: 'TECHNICAL',
    start_datetime: '',
    end_datetime: '',
    interviewer_name: '',
    interviewer_email: '',
    location_or_link: '',
  });

  const [offerTarget, setOfferTarget] = useState<DriveApplicantRecord | null>(null);
  const [offerForm, setOfferForm] = useState({
    compensation_details: '',
    release_immediately: true,
  });

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadBase() {
    setError(null);
    try {
      const [cRes, dRes] = await Promise.all([
        apiRequest<{ companies: CompanyItem[] }>('/api/placement/companies'),
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/placement/drives'),
      ]);
      setCompanies(cRes.companies || []);
      setDrives(dRes.drives || []);
      if (!driveForm.company_id && cRes.companies?.length) {
        setDriveForm((prev) => ({ ...prev, company_id: cRes.companies[0].id }));
      }
      const targetId = selectedDriveId || dRes.drives?.[0]?.id || '';
      if (targetId) {
        setSelectedDriveId(targetId);
        await loadDriveData(targetId);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load recruiter placement workspace.');
    }
  }

  async function loadDriveData(driveId: string) {
    if (!driveId) return;
    try {
      const [appRes, schRes, offRes] = await Promise.all([
        apiRequest<{ applications: DriveApplicantRecord[] }>(`/api/placement/drives/${driveId}/applications`),
        apiRequest<{ schedules: InterviewScheduleItem[] }>(`/api/placement/schedules?drive_id=${driveId}`),
        apiRequest<{ offers: PlacementOfferItem[] }>(`/api/placement/offers?drive_id=${driveId}`),
      ]);
      setApplicants(appRes.applications || []);
      setSchedules(schRes.schedules || []);
      setOffers(offRes.offers || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load drive applicants.');
    }
  }

  useEffect(() => {
    loadBase();
  }, []);

  async function handleCreateDrive(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const cgpaNum = Number(driveForm.min_cgpa);
      const rules =
        !Number.isNaN(cgpaNum) && cgpaNum > 0
          ? [
              {
                rule_code: 'MIN_CGPA',
                category: 'ACADEMIC',
                criterion_label: `Minimum CGPA >= ${cgpaNum}`,
                field_key: 'cgpa',
                operator: 'GREATER_THAN_OR_EQUAL',
                target_value: cgpaNum,
                is_mandatory: true,
              },
            ]
          : [];
      const res = await apiRequest<{ drive: ManagedDriveItem }>('/api/placement/drives', {
        method: 'POST',
        body: JSON.stringify({
          company_id: driveForm.company_id,
          title: driveForm.title,
          role_title: driveForm.role_title,
          job_location: driveForm.job_location,
          work_mode: driveForm.work_mode,
          compensation_range: driveForm.compensation_range || null,
          raw_jd_text: driveForm.raw_jd_text || null,
          rules,
          submit_for_approval: driveForm.submit_for_approval,
        }),
      });
      setDriveForm((prev) => ({ ...prev, title: '', role_title: '', compensation_range: '', raw_jd_text: '' }));
      setNotice(`Drive created with status ${res.drive.drive_status}.`);
      setSelectedDriveId(res.drive.id);
      await loadBase();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create drive.');
    }
  }

  async function handleSubmitForApproval(driveId: string) {
    setError(null);
    try {
      await apiRequest(`/api/placement/drives/${driveId}/transition`, {
        method: 'POST',
        body: JSON.stringify({ target_status: 'PENDING_APPROVAL', notes: 'Submitted for T&P approval by recruiter' }),
      });
      setNotice('Drive submitted to T&P Administration for approval.');
      await loadBase();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit drive.');
    }
  }

  async function handleStageChange(applicationId: string, newStatus: string, rejectionReason?: string) {
    if (
      ['REJECTED', 'SELECTED'].includes(newStatus) &&
      !window.confirm(`Confirm moving candidate to ${newStatus}? This action is recorded in the audit trail.`)
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/placement/applications/${applicationId}/stage`, {
        method: 'PATCH',
        body: JSON.stringify({
          new_status: newStatus,
          stage_name: newStatus.replace('_', ' '),
          feedback: newStatus === 'SHORTLISTED' ? 'Shortlisted after reviewing skill evidence' : 'Updated by recruiter',
          rejection_reason: rejectionReason,
        }),
      });
      setNotice(`Candidate moved to ${newStatus}.`);
      await loadDriveData(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update stage.');
    }
  }

  async function handleScheduleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!scheduleTarget || !selectedDriveId) return;
    setError(null);
    try {
      await apiRequest(`/api/placement/drives/${selectedDriveId}/schedules`, {
        method: 'POST',
        body: JSON.stringify({
          application_id: scheduleTarget.id,
          round_name: scheduleForm.round_name,
          interview_type: scheduleForm.interview_type,
          start_datetime: new Date(scheduleForm.start_datetime).toISOString(),
          end_datetime: new Date(scheduleForm.end_datetime).toISOString(),
          interviewer_name: scheduleForm.interviewer_name || null,
          interviewer_email: scheduleForm.interviewer_email || null,
          location_or_link: scheduleForm.location_or_link || null,
        }),
      });
      setNotice(`Scheduled interview for ${scheduleTarget.student_name}.`);
      setScheduleTarget(null);
      await loadDriveData(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scheduling failed.');
    }
  }

  async function handleOfferSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!offerTarget || !selectedDriveId) return;
    setError(null);
    try {
      await apiRequest(`/api/placement/drives/${selectedDriveId}/offers`, {
        method: 'POST',
        body: JSON.stringify({
          application_id: offerTarget.id,
          compensation_details: offerForm.compensation_details || null,
          release_immediately: offerForm.release_immediately,
        }),
      });
      setNotice(`Offer released to ${offerTarget.student_name}.`);
      setOfferTarget(null);
      await loadDriveData(selectedDriveId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Offer creation failed.');
    }
  }

  const activeDrive = drives.find((d) => d.id === selectedDriveId);

  return (
    <div className="space-y-6">
      {notice && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800">
          {notice}
        </div>
      )}
      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-700">
          {error}
        </div>
      )}

      {/* Company Overview & Create Drive */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-bold text-slate-900 text-sm">Authorized Company & Drive Management</h2>
            <p className="text-xs text-slate-500">
              Assigned Companies: {companies.map((c) => c.name).join(', ') || 'None assigned by T&P Admin yet'}
            </p>
          </div>
          <button
            onClick={loadBase}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
        </div>

        {companies.length > 0 && (
          <form onSubmit={handleCreateDrive} className="grid sm:grid-cols-3 gap-2.5 text-xs pt-2 border-t border-slate-100">
            <select
              required
              value={driveForm.company_id}
              onChange={(e) => setDriveForm({ ...driveForm, company_id: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
            >
              {companies.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
            <input
              required
              placeholder="Drive Title *"
              value={driveForm.title}
              onChange={(e) => setDriveForm({ ...driveForm, title: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              required
              placeholder="Role Title *"
              value={driveForm.role_title}
              onChange={(e) => setDriveForm({ ...driveForm, role_title: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Location"
              value={driveForm.job_location}
              onChange={(e) => setDriveForm({ ...driveForm, job_location: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Compensation Range"
              value={driveForm.compensation_range}
              onChange={(e) => setDriveForm({ ...driveForm, compensation_range: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Min CGPA Rule (e.g. 7.0)"
              value={driveForm.min_cgpa}
              onChange={(e) => setDriveForm({ ...driveForm, min_cgpa: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <label className="inline-flex items-center gap-2 px-3 py-2 sm:col-span-3">
              <input
                type="checkbox"
                checked={driveForm.submit_for_approval}
                onChange={(e) => setDriveForm({ ...driveForm, submit_for_approval: e.target.checked })}
              />
              Submit for T&P Approval
            </label>
            <textarea
              rows={2}
              placeholder="Paste Job Description..."
              value={driveForm.raw_jd_text}
              onChange={(e) => setDriveForm({ ...driveForm, raw_jd_text: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-3"
            />
            <div>
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold"
              >
                <Plus className="w-3.5 h-3.5" /> Create Company Drive
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Drive Selector & Applicants Hiring Pipeline */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-bold text-slate-900 text-sm">Authorized Applicants & Selection Pipeline</h3>
            <select
              value={selectedDriveId}
              onChange={(e) => {
                setSelectedDriveId(e.target.value);
                loadDriveData(e.target.value);
              }}
              className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
            >
              <option value="">Select Drive</option>
              {drives.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.company_name} — {d.role_title} [{d.drive_status}]
                </option>
              ))}
            </select>
            {activeDrive?.drive_status === 'DRAFT' && (
              <button
                onClick={() => handleSubmitForApproval(activeDrive.id)}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-amber-600 text-white text-xs font-semibold"
              >
                <Send className="w-3.5 h-3.5" /> Submit for Approval
              </button>
            )}
          </div>
          {selectedDriveId && (
            <a
              href={`/api/placement/drives/${selectedDriveId}/applications/export`}
              className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 hover:underline"
            >
              <Download className="w-3.5 h-3.5" /> Export CSV
            </a>
          )}
        </div>

        {applicants.length === 0 ? (
          <p className="text-xs text-slate-500">No applications received for the selected drive yet.</p>
        ) : (
          <div className="space-y-3">
            {applicants.map((app) => (
              <div key={app.id} className="p-4 rounded-xl border border-slate-200 space-y-2.5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="font-bold text-slate-900 text-sm">{app.student_name}</p>
                    <p className="text-xs text-slate-500">
                      {app.department || 'N/A'} • Batch {app.graduation_year || 'N/A'} • CGPA {app.cgpa ?? 'N/A'} • Eligibility:{' '}
                      <strong>{app.eligibility_status}</strong>
                    </p>
                  </div>
                  <span className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 text-xs font-bold">
                    {app.status}
                  </span>
                </div>

                <div className="flex flex-wrap gap-1.5 text-[11px]">
                  {app.verified_skills.map((sk) => (
                    <span key={sk.skill} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                      {sk.skill} ({sk.proficiency})
                    </span>
                  ))}
                  {app.showcased_profiles.map((p) => (
                    <span key={p.url} className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold">
                      {p.platform}: {p.verification_score ?? 'Verified'}
                    </span>
                  ))}
                </div>

                <div className="flex flex-wrap gap-2 pt-1">
                  {!['SHORTLISTED', 'SELECTED', 'OFFER_RELEASED', 'OFFER_ACCEPTED'].includes(app.status) && (
                    <button
                      onClick={() => handleStageChange(app.id, 'SHORTLISTED')}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" /> Shortlist
                    </button>
                  )}
                  <button
                    onClick={() => setScheduleTarget(app)}
                    className="inline-flex items-center gap-1 px-3 py-1 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold"
                  >
                    <Calendar className="w-3.5 h-3.5" /> Schedule Interview
                  </button>
                  {app.status !== 'SELECTED' && app.status !== 'OFFER_RELEASED' && app.status !== 'OFFER_ACCEPTED' && (
                    <button
                      onClick={() => handleStageChange(app.id, 'SELECTED')}
                      className="px-3 py-1 rounded-lg bg-emerald-600 text-white text-xs font-semibold"
                    >
                      Mark Selected
                    </button>
                  )}
                  {app.status === 'SELECTED' && (
                    <button
                      onClick={() => {
                        setOfferTarget(app);
                        setOfferForm({
                          compensation_details: activeDrive?.compensation_range || '',
                          release_immediately: true,
                        });
                      }}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-emerald-700 text-white text-xs font-semibold"
                    >
                      <Award className="w-3.5 h-3.5" /> Release Offer
                    </button>
                  )}
                  {!['REJECTED', 'WITHDRAWN', 'OFFER_ACCEPTED'].includes(app.status) && (
                    <button
                      onClick={() => handleStageChange(app.id, 'REJECTED', 'Did not meet round criteria')}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-lg border border-rose-200 text-rose-600 text-xs font-semibold"
                    >
                      <XCircle className="w-3.5 h-3.5" /> Reject
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Scheduled Interviews & Offers Summary */}
      <div className="grid lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
          <h3 className="font-bold text-slate-900 text-sm">Drive Interview Schedules ({schedules.length})</h3>
          {schedules.map((s) => (
            <div key={s.id} className="p-2.5 rounded-xl bg-slate-50 text-xs flex justify-between">
              <div>
                <p className="font-semibold text-slate-900">{s.student_name} — {s.round_name}</p>
                <p className="text-slate-500">{s.start_datetime ? new Date(s.start_datetime).toLocaleString() : ''}</p>
              </div>
              <span className="font-semibold text-indigo-700">{s.schedule_status}</span>
            </div>
          ))}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
          <h3 className="font-bold text-slate-900 text-sm">Drive Offers ({offers.length})</h3>
          {offers.map((o) => (
            <div key={o.id} className="p-2.5 rounded-xl bg-slate-50 text-xs flex justify-between">
              <div>
                <p className="font-semibold text-slate-900">{o.student_name}</p>
                <p className="text-slate-500">{o.compensation_details || 'Standard offer'}</p>
              </div>
              <span className="font-semibold text-emerald-700">{o.offer_status}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Schedule Modal */}
      {scheduleTarget && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form onSubmit={handleScheduleSubmit} className="bg-white rounded-2xl max-w-md w-full p-6 space-y-3 shadow-xl text-xs">
            <h3 className="font-bold text-slate-900 text-sm">Schedule Interview: {scheduleTarget.student_name}</h3>
            <input
              required
              placeholder="Round Name"
              value={scheduleForm.round_name}
              onChange={(e) => setScheduleForm({ ...scheduleForm, round_name: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
            <select
              value={scheduleForm.interview_type}
              onChange={(e) => setScheduleForm({ ...scheduleForm, interview_type: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
            >
              <option value="TECHNICAL">TECHNICAL</option>
              <option value="HR">HR</option>
              <option value="CODING">CODING</option>
              <option value="APTITUDE">APTITUDE</option>
              <option value="GROUP_DISCUSSION">GROUP_DISCUSSION</option>
            </select>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] font-semibold mb-1">Start *</label>
                <input
                  required
                  type="datetime-local"
                  value={scheduleForm.start_datetime}
                  onChange={(e) => setScheduleForm({ ...scheduleForm, start_datetime: e.target.value })}
                  className="w-full px-2.5 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold mb-1">End *</label>
                <input
                  required
                  type="datetime-local"
                  value={scheduleForm.end_datetime}
                  onChange={(e) => setScheduleForm({ ...scheduleForm, end_datetime: e.target.value })}
                  className="w-full px-2.5 py-2 rounded-xl border border-slate-300"
                />
              </div>
            </div>
            <input
              placeholder="Interviewer Name"
              value={scheduleForm.interviewer_name}
              onChange={(e) => setScheduleForm({ ...scheduleForm, interviewer_name: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              type="email"
              placeholder="Interviewer Email (for conflict checking)"
              value={scheduleForm.interviewer_email}
              onChange={(e) => setScheduleForm({ ...scheduleForm, interviewer_email: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Location / Meeting URL"
              value={scheduleForm.location_or_link}
              onChange={(e) => setScheduleForm({ ...scheduleForm, location_or_link: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setScheduleTarget(null)} className="px-3 py-2 font-semibold text-slate-600">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">
                Save Schedule
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Offer Modal */}
      {offerTarget && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form onSubmit={handleOfferSubmit} className="bg-white rounded-2xl max-w-md w-full p-6 space-y-3 shadow-xl text-xs">
            <h3 className="font-bold text-slate-900 text-sm">Release Offer: {offerTarget.student_name}</h3>
            <input
              required
              placeholder="Compensation Details (e.g. 16 LPA)"
              value={offerForm.compensation_details}
              onChange={(e) => setOfferForm({ ...offerForm, compensation_details: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setOfferTarget(null)} className="px-3 py-2 font-semibold text-slate-600">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-semibold">
                Confirm & Release Offer
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
