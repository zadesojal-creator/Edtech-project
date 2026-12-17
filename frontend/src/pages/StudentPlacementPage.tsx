import { useEffect, useState } from 'react';
import {
  Award,
  Bell,
  Briefcase,
  Calendar,
  CheckCircle2,
  Clock,
  RefreshCw,
  Send,
  XCircle,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type {
  InterviewScheduleItem,
  ManagedDriveItem,
  PlacementNotificationItem,
  PlacementOfferItem,
  StudentApplicationRecord,
} from '../types/placement';

type HubTab = 'drives' | 'applications' | 'interviews' | 'offers' | 'notifications';

export function StudentPlacementPage() {
  const [tab, setTab] = useState<HubTab>('drives');
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [applications, setApplications] = useState<StudentApplicationRecord[]>([]);
  const [schedules, setSchedules] = useState<InterviewScheduleItem[]>([]);
  const [offers, setOffers] = useState<PlacementOfferItem[]>([]);
  const [notifications, setNotifications] = useState<PlacementNotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);

  const [applyingDrive, setApplyingDrive] = useState<ManagedDriveItem | null>(null);
  const [coverNote, setCoverNote] = useState('');
  const [docUrl, setDocUrl] = useState('');
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setLoading(true);
    setError(null);
    try {
      const [drvRes, appRes, schRes, offRes, notRes] = await Promise.all([
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/placement/drives'),
        apiRequest<{ applications: StudentApplicationRecord[] }>('/api/placement/student/applications'),
        apiRequest<{ schedules: InterviewScheduleItem[] }>('/api/placement/schedules'),
        apiRequest<{ offers: PlacementOfferItem[] }>('/api/placement/offers'),
        apiRequest<{ unread_count: number; notifications: PlacementNotificationItem[] }>('/api/placement/notifications'),
      ]);
      setDrives(drvRes.drives || []);
      setApplications(appRes.applications || []);
      setSchedules(schRes.schedules || []);
      setOffers(offRes.offers || []);
      setNotifications(notRes.notifications || []);
      setUnreadCount(notRes.unread_count || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load placement data.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleApplySubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!applyingDrive) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/placement/drives/${applyingDrive.id}/apply`, {
        method: 'POST',
        body: JSON.stringify({
          cover_note: coverNote.trim() || null,
          document_url: docUrl.trim() || null,
          document_name: docUrl.trim() ? 'Resume / Supporting Link' : null,
        }),
      });
      setNotice(`Application submitted for ${applyingDrive.company_name} — ${applyingDrive.role_title}.`);
      setApplyingDrive(null);
      setCoverNote('');
      setDocUrl('');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Application blocked.');
    }
  }

  async function handleWithdraw(applicationId: string) {
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/placement/applications/${applicationId}/withdraw`, {
        method: 'POST',
        body: JSON.stringify({ reason: 'Withdrawn by student' }),
      });
      setNotice('Application withdrawn.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cannot withdraw application.');
    }
  }

  async function handleRespondOffer(offerId: string, decision: 'ACCEPT' | 'REJECT') {
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/placement/offers/${offerId}/respond`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          note: decision === 'ACCEPT' ? 'Accepted by student via Placement Hub' : 'Declined by student',
        }),
      });
      setNotice(decision === 'ACCEPT' ? 'Congratulations! Offer accepted and recorded.' : 'Offer declined.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit offer response.');
    }
  }

  async function handleMarkRead(notificationId: string) {
    try {
      await apiRequest(`/api/placement/notifications/${notificationId}/read`, { method: 'PATCH' });
      await loadAll();
    } catch {
      // ignore
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            Placement Drives, Interviews & Offers
          </h1>
          <p className="text-sm text-slate-500">
            Apply to published placement drives validated against your official eligibility rules, track interview schedules, and respond to offers.
          </p>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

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

      {/* Summary metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="bg-white rounded-2xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Visible Drives</p>
          <p className="text-xl font-bold text-slate-900">{drives.length}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Applications</p>
          <p className="text-xl font-bold text-indigo-700">{applications.length}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Interviews</p>
          <p className="text-xl font-bold text-amber-700">{schedules.length}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Offers</p>
          <p className="text-xl font-bold text-emerald-700">{offers.length}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Unread Alerts</p>
          <p className="text-xl font-bold text-rose-700">{unreadCount}</p>
        </div>
      </div>

      {/* Navigation tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { id: 'drives', label: `Available Drives (${drives.length})`, icon: <Briefcase className="w-4 h-4" /> },
          { id: 'applications', label: `My Applications (${applications.length})`, icon: <Send className="w-4 h-4" /> },
          { id: 'interviews', label: `Interviews (${schedules.length})`, icon: <Calendar className="w-4 h-4" /> },
          { id: 'offers', label: `Offers (${offers.length})`, icon: <Award className="w-4 h-4" /> },
          { id: 'notifications', label: `Notifications (${unreadCount} unread)`, icon: <Bell className="w-4 h-4" /> },
        ].map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id as HubTab)}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
              tab === item.id
                ? 'bg-indigo-600 text-white'
                : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
          Loading placement records...
        </div>
      ) : null}

      {/* Tab 1: Published Drives */}
      {!loading && tab === 'drives' && (
        <div className="space-y-4">
          {drives.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No published placement drives exist in your college yet.
            </div>
          ) : (
            drives.map((d) => {
              const eligStatus = d.my_eligibility?.effective_status || 'NOT_EVALUATED';
              const isOpen = ['PUBLISHED', 'APPLICATION_OPEN', 'OPEN'].includes(d.drive_status);
              const myApp = d.my_application;
              const alreadyApplied = myApp && myApp.status !== 'WITHDRAWN';
              return (
                <div key={d.id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-bold text-slate-900 text-base">
                          {d.company_name} — {d.role_title}
                        </h3>
                        <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-semibold">
                          {d.drive_status}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                            eligStatus === 'ELIGIBLE'
                              ? 'bg-emerald-50 text-emerald-700'
                              : eligStatus === 'NOT_ELIGIBLE'
                              ? 'bg-rose-50 text-rose-700'
                              : 'bg-amber-50 text-amber-700'
                          }`}
                        >
                          Eligibility: {eligStatus}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 mt-1">
                        {d.title} • {d.job_location || 'Location TBD'} • {d.work_mode || 'Mode TBD'} •{' '}
                        {d.compensation_range || 'Compensation unlisted'}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      {alreadyApplied ? (
                        <span className="px-3 py-1.5 rounded-xl bg-indigo-50 text-indigo-700 text-xs font-semibold">
                          Applied ({myApp.status})
                        </span>
                      ) : isOpen ? (
                        <button
                          onClick={() => setApplyingDrive(d)}
                          className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
                        >
                          Apply Now
                        </button>
                      ) : (
                        <span className="px-3 py-1.5 rounded-xl bg-slate-100 text-slate-500 text-xs font-semibold">
                          Applications Closed
                        </span>
                      )}
                    </div>
                  </div>
                  {d.description && <p className="text-xs text-slate-600 whitespace-pre-line">{d.description}</p>}
                  {d.required_skills.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {d.required_skills.map((s) => (
                        <span key={s} className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[11px] font-medium">
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                  {d.my_eligibility?.summary_explanation && (
                    <p className="text-[11px] text-slate-500 bg-slate-50 px-3 py-2 rounded-xl">
                      {d.my_eligibility.summary_explanation}
                    </p>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {/* Tab 2: My Applications */}
      {!loading && tab === 'applications' && (
        <div className="space-y-4">
          {applications.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              You have not applied to any placement drives yet.
            </div>
          ) : (
            applications.map((a) => (
              <div key={a.id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-bold text-slate-900">
                      {a.company_name} — {a.role_title}
                    </h3>
                    <p className="text-xs text-slate-500">
                      Stage: {a.current_stage || 'Submitted'} • Applied:{' '}
                      {a.applied_at ? new Date(a.applied_at).toLocaleString() : 'N/A'}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-1 rounded-lg bg-indigo-50 text-indigo-700 text-xs font-bold">
                      {a.status}
                    </span>
                    {!['WITHDRAWN', 'REJECTED', 'OFFER_ACCEPTED'].includes(a.status) && (
                      <button
                        onClick={() => handleWithdraw(a.id)}
                        className="px-3 py-1 rounded-lg border border-rose-200 text-rose-600 hover:bg-rose-50 text-xs font-semibold"
                      >
                        Withdraw
                      </button>
                    )}
                  </div>
                </div>
                {a.recruiter_feedback && (
                  <p className="text-xs text-slate-700 bg-slate-50 p-2.5 rounded-xl">
                    <strong>Feedback:</strong> {a.recruiter_feedback}
                  </p>
                )}
                {a.rejection_reason && (
                  <p className="text-xs text-rose-700 bg-rose-50 p-2.5 rounded-xl">
                    <strong>Reason:</strong> {a.rejection_reason}
                  </p>
                )}
                <div className="flex flex-wrap gap-2 text-[11px] text-slate-500">
                  {a.history.map((h, i) => (
                    <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100">
                      <Clock className="w-3 h-3" /> {h.new_status}
                    </span>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* Tab 3: Scheduled Interviews */}
      {!loading && tab === 'interviews' && (
        <div className="space-y-3">
          {schedules.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No interviews or assessments scheduled for you yet.
            </div>
          ) : (
            schedules.map((sc) => (
              <div key={sc.id} className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="font-bold text-slate-900">
                      {sc.company_name} — {sc.round_name}
                    </h3>
                    <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 text-[11px] font-semibold">
                      {sc.interview_type}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-semibold">
                      {sc.schedule_status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 mt-1">
                    {sc.start_datetime ? new Date(sc.start_datetime).toLocaleString() : 'TBD'} ({sc.timezone_name})
                    {sc.interviewer_name ? ` • Interviewer: ${sc.interviewer_name}` : ''}
                  </p>
                  {sc.location_or_link && (
                    <p className="text-xs text-indigo-700 mt-0.5">Location / Link: {sc.location_or_link}</p>
                  )}
                  {sc.instructions && <p className="text-xs text-slate-500 mt-1">{sc.instructions}</p>}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* Tab 4: Placement Offers */}
      {!loading && tab === 'offers' && (
        <div className="space-y-4">
          {offers.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No offers released yet.
            </div>
          ) : (
            offers.map((off) => (
              <div key={off.id} className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="font-bold text-slate-900 text-base">
                      {off.company_name} — {off.role_title}
                    </h3>
                    <span
                      className={`px-2.5 py-0.5 rounded text-xs font-bold ${
                        off.offer_status === 'ACCEPTED'
                          ? 'bg-emerald-50 text-emerald-700'
                          : off.offer_status === 'REJECTED'
                          ? 'bg-rose-50 text-rose-700'
                          : 'bg-indigo-50 text-indigo-700'
                      }`}
                    >
                      {off.offer_status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 mt-1">
                    Compensation: {off.compensation_details || 'Per company offer letter'} • Expires:{' '}
                    {off.expiration_date ? new Date(off.expiration_date).toLocaleDateString() : 'Not specified'}
                  </p>
                </div>
                {off.offer_status === 'RELEASED' && (
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleRespondOffer(off.id, 'ACCEPT')}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                    >
                      <CheckCircle2 className="w-4 h-4" /> Accept Offer
                    </button>
                    <button
                      onClick={() => handleRespondOffer(off.id, 'REJECT')}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-rose-200 text-rose-600 hover:bg-rose-50 text-xs font-semibold"
                    >
                      <XCircle className="w-4 h-4" /> Decline
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* Tab 5: Notifications */}
      {!loading && tab === 'notifications' && (
        <div className="space-y-3">
          {notifications.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No placement notifications yet.
            </div>
          ) : (
            notifications.map((n) => (
              <div
                key={n.id}
                className={`rounded-2xl border p-4 flex items-start justify-between gap-3 ${
                  n.is_read ? 'bg-white border-slate-200' : 'bg-indigo-50/40 border-indigo-200'
                }`}
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-slate-900">{n.title}</span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-[10px] font-semibold text-slate-600">
                      {n.event_type}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 mt-1">{n.message}</p>
                  <div className="flex flex-wrap gap-2 mt-1.5 text-[10px] text-slate-400">
                    {n.delivery_logs.map((dl, idx) => (
                      <span key={idx}>
                        {dl.channel}: {dl.status}
                      </span>
                    ))}
                  </div>
                </div>
                {!n.is_read && (
                  <button
                    onClick={() => handleMarkRead(n.id)}
                    className="px-3 py-1 rounded-lg bg-white border border-slate-200 text-xs font-semibold text-indigo-700 hover:bg-slate-50"
                  >
                    Mark Read
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* Apply Modal */}
      {applyingDrive && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form onSubmit={handleApplySubmit} className="bg-white rounded-2xl max-w-lg w-full p-6 space-y-4 shadow-xl">
            <h3 className="font-bold text-slate-900">
              Apply: {applyingDrive.company_name} — {applyingDrive.role_title}
            </h3>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Cover Note (Optional)</label>
              <textarea
                rows={3}
                value={coverNote}
                onChange={(e) => setCoverNote(e.target.value)}
                placeholder="Briefly state relevant projects or interest..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Resume / Supporting Document URL (Optional)
              </label>
              <input
                type="url"
                value={docUrl}
                onChange={(e) => setDocUrl(e.target.value)}
                placeholder="https://..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setApplyingDrive(null)}
                className="px-4 py-2 text-xs font-semibold text-slate-600"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
              >
                Submit Application
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
