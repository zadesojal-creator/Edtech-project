import { useEffect, useState } from 'react';
import { Bell, Building2, Save, UserCheck } from 'lucide-react';
import { apiRequest } from '../../api/client';
import type { CompanyItem, PlacementNotificationItem } from '../../types/placement';

export function RecruiterCompaniesTab() {
  const [companies, setCompanies] = useState<Array<CompanyItem & { my_permissions?: Record<string, unknown> }>>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<CompanyItem | null>(null);
  const [desc, setDesc] = useState('');
  const [loc, setLoc] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    try {
      const res = await apiRequest<{ companies: Array<CompanyItem & { my_permissions?: Record<string, unknown> }> }>('/api/recruiter/companies');
      setCompanies(res.companies || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load companies.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function saveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editing) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/recruiter/companies/${editing.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ description: desc, location: loc }),
      });
      setNotice('Authorized company profile updated.');
      setEditing(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Update denied.');
    }
  }

  return (
    <div className="space-y-4 text-xs">
      {notice && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">{notice}</div>}
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 font-semibold text-rose-700">{error}</div>}
      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500">
          Loading authorized companies...
        </div>
      ) : companies.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500">
          No company memberships assigned to your recruiter account yet. Contact your T&P Administrator.
        </div>
      ) : (
        companies.map((c) => (
          <div key={c.id} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-indigo-600" /> {c.name}
                </h3>
                <p className="text-slate-500">
                  {c.industry || 'Industry TBD'} • {c.location || 'Location TBD'} • Status: <strong>{c.verification_status}</strong>
                </p>
              </div>
              <button
                onClick={() => {
                  setEditing(c);
                  setDesc(c.description || '');
                  setLoc(c.location || '');
                }}
                className="px-3 py-1.5 rounded-xl border border-slate-300 font-semibold"
              >
                Edit Permitted Details
              </button>
            </div>
            {c.description && <p className="text-slate-600">{c.description}</p>}
            <p className="text-slate-500">
              Contacts: {c.contacts.map((ct) => `${ct.name} (${ct.email})`).join(', ') || c.contact_email || 'None'}
            </p>
          </div>
        ))
      )}

      {editing && (
        <form onSubmit={saveEdit} className="bg-white rounded-2xl border border-indigo-200 p-5 space-y-3">
          <h4 className="font-bold text-slate-900">Edit {editing.name}</h4>
          <input value={loc} onChange={(e) => setLoc(e.target.value)} placeholder="Location" className="w-full px-3 py-2 rounded-xl border border-slate-300" />
          <textarea rows={2} value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Company Description" className="w-full px-3 py-2 rounded-xl border border-slate-300" />
          <div className="flex gap-2">
            <button type="submit" className="inline-flex items-center gap-1 px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">
              <Save className="w-3.5 h-3.5" /> Save Changes
            </button>
            <button type="button" onClick={() => setEditing(null)} className="px-3 py-2 text-slate-600 font-semibold">Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}

export function RecruiterNotificationsTab() {
  const [notifs, setNotifs] = useState<PlacementNotificationItem[]>([]);
  const [unread, setUnread] = useState(0);

  async function load() {
    try {
      const res = await apiRequest<{ unread_count: number; notifications: PlacementNotificationItem[] }>('/api/recruiter/notifications');
      setNotifs(res.notifications || []);
      setUnread(res.unread_count || 0);
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function markRead(id: string) {
    await apiRequest(`/api/recruiter/notifications/${id}/read`, { method: 'PATCH' });
    await load();
  }

  return (
    <div className="space-y-3 text-xs">
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex items-center justify-between">
        <span className="font-bold text-slate-900 flex items-center gap-2">
          <Bell className="w-4 h-4 text-indigo-600" /> Recruiter Alerts ({unread} unread)
        </span>
      </div>
      {notifs.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500">
          No recruiter notifications yet.
        </div>
      ) : (
        notifs.map((n) => (
          <div key={n.id} className={`p-4 rounded-2xl border flex justify-between gap-2 ${n.is_read ? 'bg-white border-slate-200' : 'bg-indigo-50/40 border-indigo-200'}`}>
            <div>
              <p className="font-bold text-slate-900">{n.title}</p>
              <p className="text-slate-600 mt-0.5">{n.message}</p>
            </div>
            {!n.is_read && (
              <button onClick={() => markRead(n.id)} className="px-3 py-1 h-fit rounded-lg border border-slate-300 bg-white font-semibold">
                Mark Read
              </button>
            )}
          </div>
        ))
      )}
    </div>
  );
}

export function RecruiterAccountTab() {
  const [account, setAccount] = useState<{ full_name: string; email: string; title: string | null; phone: string | null } | null>(null);
  const [logs, setLogs] = useState<Array<{ id: string; action: string; entity_type: string; created_at: string | null }>>([]);
  const [title, setTitle] = useState('');
  const [phone, setPhone] = useState('');
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    const res = await apiRequest<{ account: { full_name: string; email: string; title: string | null; phone: string | null }; activity_logs: Array<{ id: string; action: string; entity_type: string; created_at: string | null }> }>('/api/recruiter/account');
    setAccount(res.account);
    setTitle(res.account.title || '');
    setPhone(res.account.phone || '');
    setLogs(res.activity_logs || []);
  }

  useEffect(() => {
    load();
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    await apiRequest('/api/recruiter/account', {
      method: 'PATCH',
      body: JSON.stringify({ title, phone }),
    });
    setNotice('Recruiter account settings updated.');
    await load();
  }

  return (
    <div className="grid lg:grid-cols-2 gap-5 text-xs">
      <form onSubmit={save} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
          <UserCheck className="w-4 h-4 text-indigo-600" /> Recruiter Account Profile
        </h3>
        {notice && <p className="text-emerald-700 font-semibold">{notice}</p>}
        <p className="text-slate-600">{account?.full_name} ({account?.email})</p>
        <input placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <input placeholder="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-slate-300" />
        <button type="submit" className="px-4 py-2 rounded-xl bg-indigo-600 text-white font-semibold">Save Settings</button>
      </form>

      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
        <h3 className="font-bold text-slate-900 text-sm">Recruiter Activity Audit Log</h3>
        {logs.length === 0 ? (
          <p className="text-slate-500">No recruiter audit entries yet.</p>
        ) : (
          logs.map((l) => (
            <div key={l.id} className="p-2 rounded-xl bg-slate-50 flex justify-between">
              <span className="font-semibold text-slate-800">{l.action} ({l.entity_type})</span>
              <span className="text-slate-400">{l.created_at ? new Date(l.created_at).toLocaleString() : ''}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
