import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Building2, CheckCircle2, Plus, RefreshCw, ShieldAlert, UserPlus } from 'lucide-react';
import { apiRequest } from '../api/client';
import type {
  CompanyItem,
  ManagedDriveItem,
  PlacementOfferItem,
  PlacementStatisticsData,
} from '../types/placement';

export function PlacementDriveManagementAdminPanel() {
  const [companies, setCompanies] = useState<CompanyItem[]>([]);
  const [drives, setDrives] = useState<ManagedDriveItem[]>([]);
  const [offers, setOffers] = useState<PlacementOfferItem[]>([]);
  const [stats, setStats] = useState<PlacementStatisticsData | null>(null);

  const [companyForm, setCompanyForm] = useState({
    name: '',
    industry: '',
    website_url: '',
    location: '',
    contact_email: '',
    description: '',
  });
  const [recruiterForm, setRecruiterForm] = useState({
    full_name: '',
    email: '',
    password: '',
    company_id: '',
    title: 'University Recruiter',
  });
  const [driveForm, setDriveForm] = useState({
    company_id: '',
    title: '',
    role_title: '',
    job_location: 'Bengaluru',
    work_mode: 'HYBRID',
    compensation_range: '',
    raw_jd_text: '',
    min_cgpa: '7.0',
    submit_for_approval: false,
  });

  // Filters for statistics
  const [filterCompanyId, setFilterCompanyId] = useState('');
  const [filterDriveId, setFilterDriveId] = useState('');
  const [filterYear, setFilterYear] = useState('');
  const [filterBranch, setFilterBranch] = useState('');

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadAll() {
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filterCompanyId) qs.set('company_id', filterCompanyId);
      if (filterDriveId) qs.set('drive_id', filterDriveId);
      if (filterYear.trim()) qs.set('graduation_year', filterYear.trim());
      if (filterBranch.trim()) qs.set('branch', filterBranch.trim());

      const [cRes, dRes, oRes, sRes] = await Promise.all([
        apiRequest<{ companies: CompanyItem[] }>('/api/placement/companies'),
        apiRequest<{ drives: ManagedDriveItem[] }>('/api/placement/drives'),
        apiRequest<{ offers: PlacementOfferItem[] }>('/api/placement/offers'),
        apiRequest<PlacementStatisticsData>(`/api/placement/stats?${qs.toString()}`),
      ]);
      setCompanies(cRes.companies || []);
      setDrives(dRes.drives || []);
      setOffers(oRes.offers || []);
      setStats(sRes);
      if (!recruiterForm.company_id && cRes.companies?.length) {
        setRecruiterForm((prev) => ({ ...prev, company_id: cRes.companies[0].id }));
        setDriveForm((prev) => ({ ...prev, company_id: cRes.companies[0].id }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load placement drive management records.');
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleCreateCompany(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await apiRequest('/api/placement/companies', {
        method: 'POST',
        body: JSON.stringify({
          name: companyForm.name,
          industry: companyForm.industry || null,
          website_url: companyForm.website_url || null,
          location: companyForm.location || null,
          contact_email: companyForm.contact_email || null,
          description: companyForm.description || null,
        }),
      });
      setCompanyForm({ name: '', industry: '', website_url: '', location: '', contact_email: '', description: '' });
      setNotice('Company registered.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create company.');
    }
  }

  async function handleVerifyCompany(companyId: string, verification_status?: string, is_active?: boolean) {
    setError(null);
    try {
      await apiRequest(`/api/placement/companies/${companyId}/verify`, {
        method: 'PATCH',
        body: JSON.stringify({ verification_status, is_active }),
      });
      setNotice('Company verification/status updated.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update company.');
    }
  }

  async function handleInviteRecruiter(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await apiRequest('/api/placement/recruiters/invite', {
        method: 'POST',
        body: JSON.stringify(recruiterForm),
      });
      setRecruiterForm((prev) => ({ ...prev, full_name: '', email: '', password: '' }));
      setNotice('Recruiter invited and assigned to company.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to invite recruiter.');
    }
  }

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
      await apiRequest('/api/placement/drives', {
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
      setNotice('Placement drive created.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create drive.');
    }
  }

  async function handleTransitionDrive(driveId: string, target_status: string) {
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/placement/drives/${driveId}/transition`, {
        method: 'POST',
        body: JSON.stringify({ target_status, notes: `Transitioned to ${target_status} by T&P Admin` }),
      });
      setNotice(`Drive transitioned to ${target_status}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Transition failed.');
    }
  }

  const chartData = stats
    ? Object.entries(stats.application_status_breakdown).map(([name, count]) => ({ name, count }))
    : [];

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

      {/* Placement Funnel KPIs & Filters */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-bold text-slate-900">Placement Statistics & Funnel (Persisted DB)</h2>
            <p className="text-xs text-slate-500">Filter across companies, drives, graduation years, and branches.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <select
              value={filterCompanyId}
              onChange={(e) => setFilterCompanyId(e.target.value)}
              className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
            >
              <option value="">All Companies</option>
              {companies.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
            <select
              value={filterDriveId}
              onChange={(e) => setFilterDriveId(e.target.value)}
              className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
            >
              <option value="">All Drives</option>
              {drives.map((d) => (
                <option key={d.id} value={d.id}>{d.company_name} — {d.role_title}</option>
              ))}
            </select>
            <input
              type="text"
              placeholder="Year (e.g. 2026)"
              value={filterYear}
              onChange={(e) => setFilterYear(e.target.value)}
              className="w-28 px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs"
            />
            <input
              type="text"
              placeholder="Branch"
              value={filterBranch}
              onChange={(e) => setFilterBranch(e.target.value)}
              className="w-28 px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs"
            />
            <button
              onClick={loadAll}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Apply Filter
            </button>
          </div>
        </div>

        {stats && (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-6 gap-3">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Drives</p>
                <p className="text-lg font-bold text-slate-900">{stats.drives_count}</p>
              </div>
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Applications</p>
                <p className="text-lg font-bold text-indigo-700">{stats.total_applications}</p>
              </div>
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Shortlisted+</p>
                <p className="text-lg font-bold text-amber-700">{stats.shortlisted_count}</p>
              </div>
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Interviews</p>
                <p className="text-lg font-bold text-slate-900">{stats.scheduled_interviews_count}</p>
              </div>
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Offers Released</p>
                <p className="text-lg font-bold text-indigo-700">{stats.offers_released_count}</p>
              </div>
              <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200">
                <p className="text-[11px] text-emerald-700">Placed (Accepted)</p>
                <p className="text-lg font-bold text-emerald-800">{stats.unique_placed_students}</p>
              </div>
            </div>

            {chartData.length > 0 && (
              <div className="h-52 w-full pt-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="count" fill="#4f46e5" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </>
        )}
      </div>

      {/* Company & Recruiter Onboarding */}
      <div className="grid lg:grid-cols-2 gap-6">
        <form onSubmit={handleCreateCompany} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
          <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
            <Building2 className="w-4 h-4 text-indigo-600" /> Register Company
          </h3>
          <div className="grid sm:grid-cols-2 gap-2.5 text-xs">
            <input
              required
              placeholder="Company Name *"
              value={companyForm.name}
              onChange={(e) => setCompanyForm({ ...companyForm, name: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Industry (e.g. Cloud Software)"
              value={companyForm.industry}
              onChange={(e) => setCompanyForm({ ...companyForm, industry: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Website URL (https://...)"
              value={companyForm.website_url}
              onChange={(e) => setCompanyForm({ ...companyForm, website_url: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Location"
              value={companyForm.location}
              onChange={(e) => setCompanyForm({ ...companyForm, location: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              type="email"
              placeholder="HR Contact Email"
              value={companyForm.contact_email}
              onChange={(e) => setCompanyForm({ ...companyForm, contact_email: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-2"
            />
            <textarea
              rows={2}
              placeholder="Company Description"
              value={companyForm.description}
              onChange={(e) => setCompanyForm({ ...companyForm, description: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-2"
            />
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold"
          >
            <Plus className="w-3.5 h-3.5" /> Add Company
          </button>
        </form>

        <form onSubmit={handleInviteRecruiter} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
          <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
            <UserPlus className="w-4 h-4 text-indigo-600" /> Invite Recruiter Account
          </h3>
          <div className="grid sm:grid-cols-2 gap-2.5 text-xs">
            <select
              required
              value={recruiterForm.company_id}
              onChange={(e) => setRecruiterForm({ ...recruiterForm, company_id: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300 bg-white sm:col-span-2"
            >
              <option value="">Select Company *</option>
              {companies.map((c) => (
                <option key={c.id} value={c.id}>{c.name} ({c.verification_status})</option>
              ))}
            </select>
            <input
              required
              placeholder="Recruiter Full Name *"
              value={recruiterForm.full_name}
              onChange={(e) => setRecruiterForm({ ...recruiterForm, full_name: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              required
              type="email"
              placeholder="Recruiter Email *"
              value={recruiterForm.email}
              onChange={(e) => setRecruiterForm({ ...recruiterForm, email: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              required
              type="password"
              minLength={8}
              placeholder="Initial Password (min 8) *"
              value={recruiterForm.password}
              onChange={(e) => setRecruiterForm({ ...recruiterForm, password: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
            <input
              placeholder="Designation"
              value={recruiterForm.title}
              onChange={(e) => setRecruiterForm({ ...recruiterForm, title: e.target.value })}
              className="px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
          <button
            type="submit"
            disabled={!recruiterForm.company_id}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold disabled:opacity-50"
          >
            <UserPlus className="w-3.5 h-3.5" /> Invite Recruiter
          </button>
        </form>
      </div>

      {/* Registered Companies List */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm">Registered Companies ({companies.length})</h3>
        <div className="space-y-2">
          {companies.map((c) => (
            <div key={c.id} className="p-3 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div>
                <p className="font-bold text-slate-900">{c.name}</p>
                <p className="text-slate-500">
                  {c.industry || 'General'} • {c.location || 'Remote/TBD'} • Drives: {c.drives_count} • Recruiters: {c.recruiters.length}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className={`px-2 py-0.5 rounded font-semibold ${
                  c.verification_status === 'VERIFIED' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
                }`}>
                  {c.verification_status}
                </span>
                {c.verification_status !== 'VERIFIED' && (
                  <button
                    onClick={() => handleVerifyCompany(c.id, 'VERIFIED', undefined)}
                    className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-semibold"
                  >
                    Verify
                  </button>
                )}
                <button
                  onClick={() => handleVerifyCompany(c.id, undefined, !c.is_active)}
                  className="px-2.5 py-1 rounded-lg border border-slate-300 text-slate-700 font-semibold"
                >
                  {c.is_active ? 'Deactivate' : 'Activate'}
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Create Drive Form */}
      <form onSubmit={handleCreateDrive} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm">Create Placement Drive</h3>
        <div className="grid sm:grid-cols-3 gap-2.5 text-xs">
          <select
            required
            value={driveForm.company_id}
            onChange={(e) => setDriveForm({ ...driveForm, company_id: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          >
            <option value="">Select Company *</option>
            {companies.filter((c) => c.is_active).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <input
            required
            placeholder="Drive Title (e.g. Campus 2026 Hiring) *"
            value={driveForm.title}
            onChange={(e) => setDriveForm({ ...driveForm, title: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300"
          />
          <input
            required
            placeholder="Role Title (e.g. Backend Engineer) *"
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
            placeholder="Compensation (e.g. 14-18 LPA)"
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
          <textarea
            rows={2}
            placeholder="Job Description Text (skills will be extracted via Gap Agent)"
            value={driveForm.raw_jd_text}
            onChange={(e) => setDriveForm({ ...driveForm, raw_jd_text: e.target.value })}
            className="px-3 py-2 rounded-xl border border-slate-300 sm:col-span-3"
          />
        </div>
        <button
          type="submit"
          disabled={!driveForm.company_id}
          className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold disabled:opacity-50"
        >
          Create Managed Drive
        </button>
      </form>

      {/* Drive Approval & State Governance */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
        <h3 className="font-bold text-slate-900 text-sm">Placement Drives Approval & State Machine ({drives.length})</h3>
        <div className="space-y-2">
          {drives.map((d) => (
            <div key={d.id} className="p-3 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div>
                <p className="font-bold text-slate-900">
                  {d.company_name} — {d.role_title} ({d.title})
                </p>
                <p className="text-slate-500">
                  Status: <strong className="text-slate-800">{d.drive_status}</strong> • Applications: {d.applications_count} •
                  Skills: {d.required_skills.join(', ') || 'None specified'}
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {['DRAFT', 'PENDING_APPROVAL'].includes(d.drive_status) && (
                  <button
                    onClick={() => handleTransitionDrive(d.id, 'APPROVED')}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-semibold"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" /> Approve
                  </button>
                )}
                {d.drive_status === 'APPROVED' && (
                  <button
                    onClick={() => handleTransitionDrive(d.id, 'PUBLISHED')}
                    className="px-2.5 py-1 rounded-lg bg-indigo-600 text-white font-semibold"
                  >
                    Publish & Notify Cohort
                  </button>
                )}
                {['PUBLISHED', 'APPLICATION_OPEN', 'OPEN'].includes(d.drive_status) && (
                  <button
                    onClick={() => handleTransitionDrive(d.id, 'APPLICATION_CLOSED')}
                    className="px-2.5 py-1 rounded-lg border border-slate-300 text-slate-700 font-semibold"
                  >
                    Close Applications
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Offers & Audit Trail */}
      <div className="grid lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
          <h3 className="font-bold text-slate-900 text-sm">Placement Offers Overview ({offers.length})</h3>
          {offers.length === 0 ? (
            <p className="text-xs text-slate-500">No offers created yet.</p>
          ) : (
            offers.slice(0, 12).map((o) => (
              <div key={o.id} className="p-2.5 rounded-xl bg-slate-50 flex items-center justify-between text-xs">
                <div>
                  <p className="font-semibold text-slate-900">{o.student_name}</p>
                  <p className="text-slate-500">{o.company_name} — {o.role_title}</p>
                </div>
                <span className="px-2 py-0.5 rounded bg-white border border-slate-200 font-semibold">{o.offer_status}</span>
              </div>
            ))
          )}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
          <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
            <ShieldAlert className="w-4 h-4 text-slate-500" /> Placement Audit Trail
          </h3>
          {(stats?.recent_audit_logs || []).slice(0, 10).map((log) => (
            <div key={log.id} className="p-2 rounded-xl bg-slate-50 text-[11px] flex items-center justify-between">
              <div>
                <span className="font-bold text-slate-800">{log.action}</span>{' '}
                <span className="text-slate-500">({log.entity_type})</span>
              </div>
              <span className="text-slate-400">{log.actor_role}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
