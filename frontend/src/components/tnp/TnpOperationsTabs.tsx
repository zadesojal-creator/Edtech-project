import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Bell,
  Calendar,
  Download,
  FileBarChart2,
  FlaskConical,
  Plus,
  Send,
  Settings,
} from 'lucide-react';
import { apiRequest, getAuthToken } from '../../api/client';
import type {
  MockDriveItem,
  TnpAnnouncementItem,
  TnpCalendarEvent,
  TnpReportItem,
} from '../../types/tnp';

export function TnpMockDrivesTab() {
  const [campaigns, setCampaigns] = useState<MockDriveItem[]>([]);
  const [form, setForm] = useState({
    title: '',
    target_role: '',
    company_simulation_label: 'Practice Campus Drive',
    required_skills: 'Python, SQL, DSA',
    include_aptitude: true,
    include_coding: true,
    include_interview: true,
    scheduled_at: '',
  });
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const res = await apiRequest<{ mock_drives: MockDriveItem[] }>('/api/tnp/mock-drives');
      setCampaigns(res.mock_drives || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load mock drives.');
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ mock_drive: { assigned_participants: number; title: string } }>(
        '/api/tnp/mock-drives',
        {
          method: 'POST',
          body: JSON.stringify({
            title: form.title,
            target_role: form.target_role,
            company_simulation_label: form.company_simulation_label,
            required_skills: form.required_skills.split(',').map((s) => s.trim()).filter(Boolean),
            include_aptitude: form.include_aptitude,
            include_coding: form.include_coding,
            include_interview: form.include_interview,
            scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null,
          }),
        }
      );
      setForm((prev) => ({ ...prev, title: '', target_role: '' }));
      setNotice(`Mock drive '${res.mock_drive.title}' created for ${res.mock_drive.assigned_participants} cohort students (isolated from official placement stats).`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create mock drive.');
    }
  }

  return (
    <div className="space-y-5 text-xs">
      <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 font-medium">
        Mock Placement Campaigns are strictly isolated from official company placement drives, offers, and institutional placement statistics.
      </div>
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>}
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}

      <form onSubmit={handleCreate} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
          <FlaskConical className="w-4 h-4 text-indigo-600" /> Create Mock Placement Campaign
        </h3>
        <div className="grid sm:grid-cols-3 gap-2.5">
          <input required placeholder="Campaign Title *" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-300" />
          <input required placeholder="Target Role (e.g. SDE) *" value={form.target_role} onChange={(e) => setForm({ ...form, target_role: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-300" />
          <input placeholder="Simulated Company Label" value={form.company_simulation_label} onChange={(e) => setForm({ ...form, company_simulation_label: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-300" />
          <input placeholder="Skills (comma separated)" value={form.required_skills} onChange={(e) => setForm({ ...form, required_skills: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-2" />
          <input type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-300" />
        </div>
        <div className="flex flex-wrap gap-4">
          <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={form.include_aptitude} onChange={(e) => setForm({ ...form, include_aptitude: e.target.checked })} /> Aptitude Test</label>
          <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={form.include_coding} onChange={(e) => setForm({ ...form, include_coding: e.target.checked })} /> Coding Test</label>
          <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={form.include_interview} onChange={(e) => setForm({ ...form, include_interview: e.target.checked })} /> Mock Interview</label>
        </div>
        <button type="submit" className="inline-flex items-center gap-1 px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">
          <Plus className="w-3.5 h-3.5" /> Launch Mock Campaign
        </button>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
        <h3 className="font-bold text-slate-900 text-sm">Mock Campaigns ({campaigns.length})</h3>
        {campaigns.length === 0 ? (
          <p className="text-slate-500">No mock drives scheduled yet.</p>
        ) : (
          campaigns.map((c) => (
            <div key={c.id} className="p-3 rounded-xl bg-slate-50 flex flex-wrap justify-between gap-2">
              <div>
                <p className="font-bold text-slate-900">[MOCK] {c.title} — {c.target_role}</p>
                <p className="text-slate-500">{c.company_simulation_label} • Participants: {c.participants_count} • Completed: {c.completed_count}</p>
              </div>
              <span className="px-2 py-0.5 h-fit rounded bg-amber-100 text-amber-800 font-semibold">{c.status}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export function TnpCalendarTab() {
  const [events, setEvents] = useState<TnpCalendarEvent[]>([]);
  const [eventFilter, setEventFilter] = useState('');

  async function load(type = eventFilter) {
    const qs = type ? `?event_type=${type}` : '';
    const res = await apiRequest<{ events: TnpCalendarEvent[] }>(`/api/tnp/calendar${qs}`);
    setEvents(res.events || []);
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="space-y-4 text-xs">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
          <Calendar className="w-4 h-4 text-indigo-600" /> Centralized Placement Calendar ({events.length} events)
        </h2>
        <select
          value={eventFilter}
          onChange={(e) => {
            setEventFilter(e.target.value);
            load(e.target.value);
          }}
          className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white"
        >
          <option value="">All Event Types</option>
          <option value="DEADLINE">Deadlines</option>
          <option value="INTERVIEW">Interviews</option>
          <option value="MOCK">Mock Drives</option>
        </select>
      </div>

      <div className="space-y-2">
        {events.length === 0 ? (
          <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500">
            No scheduled placement events persisted yet.
          </div>
        ) : (
          events.map((ev) => (
            <div key={ev.id} className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 font-bold text-[10px]">{ev.event_type}</span>
                  <span className="font-bold text-slate-900">{ev.title}</span>
                </div>
                {ev.conflict_warning && (
                  <p className="text-rose-600 font-semibold mt-1 flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5" /> {ev.conflict_warning}
                  </p>
                )}
              </div>
              <div className="text-right text-slate-600">
                <p>{ev.start_datetime ? new Date(ev.start_datetime).toLocaleString() : 'TBD'}</p>
                <p className="text-[10px] text-slate-400">Timezone: {ev.timezone}</p>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export function TnpAnnouncementsTab() {
  const [announcements, setAnnouncements] = useState<TnpAnnouncementItem[]>([]);
  const [title, setTitle] = useState('');
  const [message, setMessage] = useState('');
  const [targetType, setTargetType] = useState('ALL_STUDENTS');
  const [batch, setBatch] = useState(() => String(new Date().getFullYear()));
  const [branch, setBranch] = useState('CSE');
  const [previewCount, setPreviewCount] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    const res = await apiRequest<{ announcements: TnpAnnouncementItem[] }>('/api/tnp/announcements');
    setAnnouncements(res.announcements || []);
  }

  useEffect(() => {
    load();
  }, []);

  function buildCriteria() {
    if (targetType === 'BATCH') return { graduation_year: Number(batch) };
    if (targetType === 'BRANCH') return { branch };
    return {};
  }

  async function handlePreview() {
    setError(null);
    try {
      const res = await apiRequest<{ recipient_count: number }>('/api/tnp/announcements/preview', {
        method: 'POST',
        body: JSON.stringify({ target_type: targetType, target_criteria: buildCriteria() }),
      });
      setPreviewCount(res.recipient_count);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Preview failed.');
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!window.confirm(`Confirm sending announcement to target group '${targetType}'?`)) return;
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<{ announcement: TnpAnnouncementItem }>('/api/tnp/announcements', {
        method: 'POST',
        body: JSON.stringify({
          title,
          message,
          target_type: targetType,
          target_criteria: buildCriteria(),
          confirmed: true,
        }),
      });
      setTitle('');
      setMessage('');
      setPreviewCount(null);
      setNotice(`Dispatched to ${res.announcement.delivered_in_app_count}/${res.announcement.recipient_count} students in-app (Email: ${res.announcement.email_status_summary}).`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send announcement.');
    }
  }

  return (
    <div className="space-y-5 text-xs">
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>}
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}

      <form onSubmit={handleSend} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
          <Bell className="w-4 h-4 text-indigo-600" /> Targeted Bulk Announcement
        </h3>
        <div className="grid sm:grid-cols-3 gap-2.5">
          <select value={targetType} onChange={(e) => setTargetType(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-300 bg-white">
            <option value="ALL_STUDENTS">All Students</option>
            <option value="BATCH">Specific Graduation Batch</option>
            <option value="BRANCH">Specific Branch</option>
            <option value="INCOMPLETE_PROFILE">Incomplete Profiles (&lt;70%)</option>
            <option value="PENDING_ASSESSMENT">Pending Assessments</option>
            <option value="INTERVIEW_SELECTED">Interview / Selected Candidates</option>
          </select>
          {targetType === 'BATCH' && <input value={batch} onChange={(e) => setBatch(e.target.value)} placeholder="Graduation Year" className="px-3 py-2 rounded-xl border border-slate-300" />}
          {targetType === 'BRANCH' && <input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="Branch" className="px-3 py-2 rounded-xl border border-slate-300" />}
          <button type="button" onClick={handlePreview} className="px-3 py-2 rounded-xl border border-slate-300 font-semibold">
            Preview Recipient Count {previewCount !== null ? `(${previewCount})` : ''}
          </button>
        </div>
        <input required placeholder="Announcement Title *" value={title} onChange={(e) => setTitle(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <textarea required rows={3} placeholder="Announcement Message *" value={message} onChange={(e) => setMessage(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <button type="submit" className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">
          <Send className="w-3.5 h-3.5" /> Confirm & Broadcast In-App
        </button>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
        <h3 className="font-bold text-slate-900 text-sm">Sent Announcements ({announcements.length})</h3>
        {announcements.map((a) => (
          <div key={a.id} className="p-3 rounded-xl bg-slate-50 flex justify-between gap-2">
            <div>
              <p className="font-bold text-slate-900">{a.title} [{a.target_type}]</p>
              <p className="text-slate-600">{a.message}</p>
            </div>
            <div className="text-right text-slate-500 shrink-0">
              <p>In-App: {a.delivered_in_app_count}/{a.recipient_count}</p>
              <p className="text-[10px]">Email: {a.email_status_summary}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function TnpReportsTab() {
  const [reports, setReports] = useState<TnpReportItem[]>([]);
  const [reportType, setReportType] = useState('PLACEMENT_SUMMARY');
  const [batch, setBatch] = useState('');
  const [branch, setBranch] = useState('');
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    const res = await apiRequest<{ reports: TnpReportItem[] }>('/api/tnp/reports');
    setReports(res.reports || []);
  }

  useEffect(() => {
    load();
  }, []);

  async function handleGenerate(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    await apiRequest('/api/tnp/reports/generate', {
      method: 'POST',
      body: JSON.stringify({
        report_type: reportType,
        graduation_year: batch.trim() ? Number(batch) : null,
        branch: branch.trim() || null,
      }),
    });
    setNotice('Institutional report generated and persisted.');
    await load();
  }

  function downloadExport(reportId: string, format: 'csv' | 'pdf') {
    const token = getAuthToken();
    fetch(`/api/tnp/reports/${reportId}/export?format=${format}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => r.blob())
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `tnp_report_${reportId}.${format}`;
        a.click();
        URL.revokeObjectURL(url);
      });
  }

  return (
    <div className="space-y-5 text-xs">
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>}
      <form onSubmit={handleGenerate} className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center gap-2.5">
        <FileBarChart2 className="w-4 h-4 text-indigo-600" />
        <select value={reportType} onChange={(e) => setReportType(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-300 bg-white">
          <option value="PLACEMENT_SUMMARY">Official Placement Summary</option>
          <option value="READINESS_SUMMARY">Student Readiness Summary</option>
          <option value="SKILL_GAP_SUMMARY">Cohort Industry Skill Gap Report</option>
          <option value="COMPANY_PARTICIPATION">Company Participation Report</option>
        </select>
        <input placeholder="Batch (optional)" value={batch} onChange={(e) => setBatch(e.target.value)} className="w-28 px-3 py-2 rounded-xl border border-slate-300" />
        <input placeholder="Branch (optional)" value={branch} onChange={(e) => setBranch(e.target.value)} className="w-32 px-3 py-2 rounded-xl border border-slate-300" />
        <button type="submit" className="px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">Generate Report</button>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
        <h3 className="font-bold text-slate-900 text-sm">Generated Reports ({reports.length})</h3>
        {reports.map((r) => (
          <div key={r.id} className="p-3 rounded-xl bg-slate-50 flex flex-wrap justify-between items-center gap-2">
            <div>
              <p className="font-bold text-slate-900">{r.title}</p>
              <p className="text-slate-500">{r.report_type} • {r.created_at ? new Date(r.created_at).toLocaleString() : ''}</p>
            </div>
            <div className="flex gap-2">
              <button onClick={() => downloadExport(r.id, 'csv')} className="inline-flex items-center gap-1 px-3 py-1 rounded-lg border border-slate-300 bg-white font-semibold">
                <Download className="w-3.5 h-3.5" /> CSV
              </button>
              <button onClick={() => downloadExport(r.id, 'pdf')} className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-slate-900 text-white font-semibold">
                <Download className="w-3.5 h-3.5" /> PDF
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function TnpSettingsAndAuditTab() {
  const [designation, setDesignation] = useState('');
  const [department, setDepartment] = useState('');
  const [phone, setPhone] = useState('');
  const [logs, setLogs] = useState<Array<{ id: string; action: string; entity_type: string; reason: string | null; created_at: string | null }>>([]);
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    const [setRes, logRes] = await Promise.all([
      apiRequest<{ profile: { designation: string | null; department: string | null; phone: string | null } }>('/api/tnp/settings'),
      apiRequest<{ audit_logs: Array<{ id: string; action: string; entity_type: string; reason: string | null; created_at: string | null }> }>('/api/tnp/audit-logs'),
    ]);
    setDesignation(setRes.profile.designation || '');
    setDepartment(setRes.profile.department || '');
    setPhone(setRes.profile.phone || '');
    setLogs(logRes.audit_logs || []);
  }

  useEffect(() => {
    load();
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    await apiRequest('/api/tnp/settings', {
      method: 'PATCH',
      body: JSON.stringify({ designation, department, phone }),
    });
    setNotice('T&P officer settings updated.');
    await load();
  }

  return (
    <div className="grid lg:grid-cols-2 gap-5 text-xs">
      <form onSubmit={save} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
          <Settings className="w-4 h-4 text-indigo-600" /> T&P Officer Profile & Permissions
        </h3>
        {notice && <p className="text-emerald-700 font-semibold">{notice}</p>}
        <input placeholder="Designation" value={designation} onChange={(e) => setDesignation(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <input placeholder="Department" value={department} onChange={(e) => setDepartment(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <input placeholder="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <button type="submit" className="px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">Save Settings</button>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
        <h3 className="font-bold text-slate-900 text-sm">T&P Administration Activity Log ({logs.length})</h3>
        {logs.length === 0 ? (
          <p className="text-slate-500">No T&P activity logged yet.</p>
        ) : (
          logs.slice(0, 15).map((l) => (
            <div key={l.id} className="p-2.5 rounded-xl bg-slate-50 flex justify-between gap-2">
              <div>
                <p className="font-bold text-slate-800">{l.action} ({l.entity_type})</p>
                {l.reason && <p className="text-slate-500">{l.reason}</p>}
              </div>
              <span className="text-slate-400 shrink-0">{l.created_at ? new Date(l.created_at).toLocaleString() : ''}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
