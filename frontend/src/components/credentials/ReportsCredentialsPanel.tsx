import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Award,
  CheckCircle2,
  Download,
  FileText,
  Lock,
  RefreshCw,
  Search,
  Shield,
} from 'lucide-react';
import { apiRequest, downloadFile } from '../../api/client';
import type {
  AccreditationPackItem,
  CredentialIssuerInfo,
  CredentialVerificationResult,
  EligibleCredentialSource,
  ReportExportItem,
  VerifiableCredentialItem,
} from '../../types/credentials';

interface StudentOption {
  student_id: string;
  full_name: string;
  department: string | null;
  graduation_year: number | null;
}

type PanelTab = 'reports' | 'accreditation' | 'credentials' | 'verifier';

interface Props {
  mode: 'admin' | 'student';
  studentId?: string;
}

function getDefaultAcademicYear(): string {
  const now = new Date();
  const y = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${y}-${String((y + 1) % 100).padStart(2, '0')}`;
}

export const ReportsCredentialsPanel: React.FC<Props> = ({ mode, studentId }) => {
  const isAdmin = mode === 'admin';
  const [subTab, setSubTab] = useState<PanelTab>(isAdmin ? 'accreditation' : 'credentials');
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [issuer, setIssuer] = useState<CredentialIssuerInfo | null>(null);
  const [reports, setReports] = useState<ReportExportItem[]>([]);
  const [packs, setPacks] = useState<AccreditationPackItem[]>([]);
  const [credentials, setCredentials] = useState<VerifiableCredentialItem[]>([]);

  // Admin selectors
  const [students, setStudents] = useState<StudentOption[]>([]);
  const [selectedStudentId, setSelectedStudentId] = useState<string>(studentId || '');
  const [eligibleSources, setEligibleSources] = useState<EligibleCredentialSource[]>([]);
  const [selectedSourceKey, setSelectedSourceKey] = useState<string>('');

  // Institutional report creation
  const [instReportCategory, setInstReportCategory] = useState<
    'INSTITUTIONAL_PLACEMENT' | 'DEPARTMENT_ANALYSIS'
  >('INSTITUTIONAL_PLACEMENT');
  const [instGradYear, setInstGradYear] = useState<string>('');
  const [instDepartment, setInstDepartment] = useState<string>('');

  // Accreditation pack creation
  const [framework, setFramework] = useState<'NAAC' | 'NBA' | 'NIRF' | 'AICTE'>('NAAC');
  const [academicYear, setAcademicYear] = useState<string>(getDefaultAcademicYear);
  const [includeSynthetic, setIncludeSynthetic] = useState<boolean>(false);

  // Revocation input
  const [revokeTargetId, setRevokeTargetId] = useState<string | null>(null);
  const [revokeReason, setRevokeReason] = useState<string>('');

  // Public verifier
  const [verifyIdInput, setVerifyIdInput] = useState<string>('');
  const [verifyPayloadInput, setVerifyPayloadInput] = useState<string>('');
  const [verifyResult, setVerifyResult] = useState<CredentialVerificationResult | null>(null);

  async function loadAll() {
    setLoading(true);
    setError(null);
    try {
      const reqs: Promise<unknown>[] = [
        apiRequest<CredentialIssuerInfo>('/api/credentials/issuer'),
        apiRequest<{ reports: ReportExportItem[] }>('/api/reports/catalog'),
        apiRequest<{ credentials: VerifiableCredentialItem[] }>('/api/credentials'),
      ];
      if (isAdmin) {
        reqs.push(apiRequest<{ packs: AccreditationPackItem[] }>('/api/accreditation/packs'));
        reqs.push(apiRequest<{ students: StudentOption[] }>('/api/tnp/students?page_size=100'));
      }
      const res = await Promise.all(reqs);
      setIssuer(res[0] as CredentialIssuerInfo);
      setReports((res[1] as { reports: ReportExportItem[] }).reports || []);
      const creds = (res[2] as { credentials: VerifiableCredentialItem[] }).credentials || [];
      setCredentials(creds);
      if (creds.length > 0 && !verifyIdInput) {
        setVerifyIdInput(creds[0].id);
      }
      if (isAdmin) {
        setPacks((res[3] as { packs: AccreditationPackItem[] }).packs || []);
        const stuList = (res[4] as { students: StudentOption[] }).students || [];
        setStudents(stuList);
        if (!selectedStudentId && stuList.length > 0) {
          setSelectedStudentId(stuList[0].student_id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load reports and credentials.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, [mode]);

  useEffect(() => {
    if (!isAdmin || !selectedStudentId) return;
    apiRequest<{ eligible_sources: EligibleCredentialSource[] }>(
      `/api/credentials/eligible-sources/${selectedStudentId}`
    )
      .then((res) => {
        const list = res.eligible_sources || [];
        setEligibleSources(list);
        if (list.length > 0) {
          setSelectedSourceKey(`${list[0].achievement_type}::${list[0].source_entity_id}`);
        } else {
          setSelectedSourceKey('');
        }
      })
      .catch(() => {
        setEligibleSources([]);
        setSelectedSourceKey('');
      });
  }, [isAdmin, selectedStudentId]);

  async function handleGenerateStudentReport() {
    const targetId = isAdmin ? selectedStudentId : studentId;
    if (!targetId) {
      setError('Please select a student first.');
      return;
    }
    setBusy('student-report');
    setError(null);
    setNotice(null);
    try {
      const created = await apiRequest<ReportExportItem>(`/api/reports/student/${targetId}`, {
        method: 'POST',
        body: JSON.stringify({ include_unverified_skills: true }),
      });
      setReports((prev) => [created, ...prev]);
      setNotice(`Generated student readiness report (SHA-256: ${created.checksum_sha256.slice(0, 12)}...).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate student report.');
    } finally {
      setBusy(null);
    }
  }

  async function handleGenerateInstitutionalReport() {
    setBusy('inst-report');
    setError(null);
    setNotice(null);
    try {
      const created = await apiRequest<ReportExportItem>('/api/reports/institutional', {
        method: 'POST',
        body: JSON.stringify({
          report_category: instReportCategory,
          graduation_year: instGradYear.trim() ? Number(instGradYear.trim()) : null,
          department: instDepartment.trim() || null,
          include_synthetic_demo: includeSynthetic,
        }),
      });
      setReports((prev) => [created, ...prev]);
      setNotice(`Generated ${created.title} (${created.checksum_sha256.slice(0, 12)}...).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate institutional report.');
    } finally {
      setBusy(null);
    }
  }

  async function handleCreatePack() {
    setBusy('create-pack');
    setError(null);
    setNotice(null);
    try {
      const created = await apiRequest<AccreditationPackItem>('/api/accreditation/packs', {
        method: 'POST',
        body: JSON.stringify({
          framework,
          academic_year: academicYear.trim() || getDefaultAcademicYear(),
          include_synthetic_demo: includeSynthetic,
        }),
      });
      setPacks((prev) => [created, ...prev]);
      setNotice(`Generated ${created.framework} evidence pack (${created.status}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate accreditation pack.');
    } finally {
      setBusy(null);
    }
  }

  async function handleApprovePack(packId: string) {
    setBusy(`approve-${packId}`);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiRequest<AccreditationPackItem>(
        `/api/accreditation/packs/${packId}/approve`,
        {
          method: 'POST',
          body: JSON.stringify({
            approval_note: 'Reviewed persisted criteria & data gap disclosures; approved for filing.',
          }),
        }
      );
      setPacks((prev) => prev.map((p) => (p.id === packId ? updated : p)));
      setNotice(`Accreditation pack ${updated.framework} approved for official filing.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to approve accreditation pack.');
    } finally {
      setBusy(null);
    }
  }

  async function handleIssueCredential() {
    if (!selectedStudentId || !selectedSourceKey) {
      setError('Select a student and an independently verified achievement source.');
      return;
    }
    const [achievement_type, source_entity_id] = selectedSourceKey.split('::');
    setBusy('issue-vc');
    setError(null);
    setNotice(null);
    try {
      const issued = await apiRequest<VerifiableCredentialItem>('/api/credentials/issue', {
        method: 'POST',
        body: JSON.stringify({
          student_id: selectedStudentId,
          achievement_type,
          source_entity_id,
          is_public_shareable: true,
        }),
      });
      setCredentials((prev) => [issued, ...prev.filter((c) => c.id !== issued.id)]);
      setVerifyIdInput(issued.id);
      setNotice(`Issued Open Badges 3.0 Ed25519 credential: ${issued.title}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to issue credential.');
    } finally {
      setBusy(null);
    }
  }

  async function handleRevokeCredential(credentialId: string) {
    if (revokeReason.trim().length < 5) {
      setError('Enter a revocation reason (minimum 5 characters).');
      return;
    }
    setBusy(`revoke-${credentialId}`);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiRequest<VerifiableCredentialItem>(
        `/api/credentials/${credentialId}/revoke`,
        {
          method: 'POST',
          body: JSON.stringify({ reason: revokeReason.trim() }),
        }
      );
      setCredentials((prev) => prev.map((c) => (c.id === credentialId ? updated : c)));
      setRevokeTargetId(null);
      setRevokeReason('');
      setNotice(`Credential ${credentialId.slice(0, 8)} revoked and logged in audit trail.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to revoke credential.');
    } finally {
      setBusy(null);
    }
  }

  async function handleToggleVisibility(cred: VerifiableCredentialItem) {
    setBusy(`vis-${cred.id}`);
    setError(null);
    try {
      const updated = await apiRequest<VerifiableCredentialItem>(
        `/api/credentials/${cred.id}/visibility`,
        {
          method: 'PATCH',
          body: JSON.stringify({ is_public_shareable: !cred.is_public_shareable }),
        }
      );
      setCredentials((prev) => prev.map((c) => (c.id === cred.id ? updated : c)));
      setNotice(
        `Credential is now ${updated.is_public_shareable ? 'visible to recruiters' : 'hidden from recruiter browse'}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update shareability.');
    } finally {
      setBusy(null);
    }
  }

  async function handleVerifyById() {
    if (!verifyIdInput.trim()) return;
    setBusy('verify-id');
    setError(null);
    try {
      const res = await apiRequest<CredentialVerificationResult>(
        `/api/credentials/verify/${verifyIdInput.trim()}`
      );
      setVerifyResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification request failed.');
    } finally {
      setBusy(null);
    }
  }

  async function handleVerifyPayload() {
    if (!verifyPayloadInput.trim()) return;
    setBusy('verify-payload');
    setError(null);
    try {
      const parsed = JSON.parse(verifyPayloadInput);
      const res = await apiRequest<CredentialVerificationResult>('/api/credentials/verify-payload', {
        method: 'POST',
        body: JSON.stringify({ credential_json: parsed }),
      });
      setVerifyResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid JSON-LD or verification failed.');
    } finally {
      setBusy(null);
    }
  }

  const tabs: Array<{ id: PanelTab; label: string }> = isAdmin
    ? [
        { id: 'accreditation', label: 'Accreditation Evidence (NAAC / NBA / NIRF / AICTE)' },
        { id: 'reports', label: 'Student & Institutional Reports' },
        { id: 'credentials', label: 'Open Badges 3.0 & W3C VC Issuance' },
        { id: 'verifier', label: 'Cryptographic Credential Verifier' },
      ]
    : [
        { id: 'credentials', label: 'My Verifiable Badges (Open Badges 3.0)' },
        { id: 'reports', label: 'My Readiness Reports & Exports' },
        { id: 'verifier', label: 'Verify Credential Signature' },
      ];

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-slate-900 text-white rounded-xl p-6 shadow-sm border border-slate-800 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-cyan-300 text-xs font-semibold uppercase tracking-wider mb-1">
            <Award className="w-4 h-4" />
            Reports, Accreditation & W3C Verifiable Credentials
          </div>
          <h2 className="text-xl font-bold">
            {isAdmin
              ? 'Institutional Accreditation, Exports & Cryptographic Credential Registry'
              : 'Evidence-Backed Readiness Reports & Portable Open Badges 3.0'}
          </h2>
          <p className="text-slate-300 text-sm mt-1">
            {issuer
              ? `Issuer DID: ${issuer.issuer_did.slice(0, 44)}... (${issuer.algorithm})`
              : 'Loading institutional cryptographic issuer...'}
          </p>
        </div>
        <button
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-sm font-medium text-white border border-slate-700"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh Registry
        </button>
      </div>

      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-800 px-4 py-3 rounded-lg text-sm flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-3 rounded-lg text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Sub-tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setSubTab(t.id)}
            className={`px-3.5 py-2 rounded-lg text-sm font-medium ${
              subTab === t.id
                ? 'bg-indigo-600 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* TAB 1: ACCREDITATION PACKS (Admin only) */}
      {isAdmin && subTab === 'accreditation' && (
        <div className="space-y-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
            <h3 className="text-base font-semibold text-slate-900">
              Generate Compliance & Accreditation Evidence Pack
            </h3>
            <p className="text-xs text-slate-600">
              Aggregates persisted Skill Profiling, Assessment, Placement Drive, Eligibility, and
              Governance Audit records. Unavailable figures (such as uncollected numeric CTC) are
              explicitly marked NOT_MEASURABLE.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Framework</label>
                <select
                  value={framework}
                  onChange={(e) =>
                    setFramework(e.target.value as 'NAAC' | 'NBA' | 'NIRF' | 'AICTE')
                  }
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
                >
                  <option value="NAAC">NAAC SSR</option>
                  <option value="NBA">NBA SAR</option>
                  <option value="NIRF">NIRF Placement & Graduation</option>
                  <option value="AICTE">AICTE Annual Disclosure</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  Academic Year
                </label>
                <input
                  value={academicYear}
                  onChange={(e) => setAcademicYear(e.target.value)}
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                  placeholder="2025-26"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-700 py-2">
                <input
                  type="checkbox"
                  checked={includeSynthetic}
                  onChange={(e) => setIncludeSynthetic(e.target.checked)}
                />
                Include synthetic demo cohorts (QA only)
              </label>
              <button
                onClick={handleCreatePack}
                disabled={busy === 'create-pack'}
                className="px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-medium rounded-lg disabled:opacity-50"
              >
                {busy === 'create-pack' ? 'Generating...' : 'Generate Evidence Pack'}
              </button>
            </div>
          </div>

          <div className="space-y-4">
            {packs.length === 0 ? (
              <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
                No accreditation evidence packs generated yet.
              </div>
            ) : (
              packs.map((pack) => (
                <div
                  key={pack.id}
                  className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded bg-slate-900 text-white text-xs font-semibold">
                          {pack.framework}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-xs font-semibold ${
                            pack.status === 'APPROVED_FOR_FILING'
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {pack.status}
                        </span>
                        <span className="text-xs text-slate-500">AY {pack.academic_year}</span>
                      </div>
                      <h4 className="text-base font-semibold text-slate-900 mt-1">{pack.title}</h4>
                      <p className="text-xs text-slate-500 font-mono">
                        SHA-256: {pack.checksum_sha256}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {pack.status !== 'APPROVED_FOR_FILING' && (
                        <button
                          onClick={() => handleApprovePack(pack.id)}
                          disabled={busy === `approve-${pack.id}`}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium rounded-lg"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Approve for Filing
                        </button>
                      )}
                      <button
                        onClick={() =>
                          downloadFile(
                            `/api/accreditation/packs/${pack.id}/export?format=pdf`,
                            `${pack.framework}_${pack.academic_year}.pdf`
                          )
                        }
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-slate-300 hover:bg-slate-50 text-slate-700 text-xs font-medium rounded-lg"
                      >
                        <Download className="w-3.5 h-3.5" />
                        PDF
                      </button>
                      <button
                        onClick={() =>
                          downloadFile(
                            `/api/accreditation/packs/${pack.id}/export?format=xlsx`,
                            `${pack.framework}_${pack.academic_year}.xlsx`
                          )
                        }
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-slate-300 hover:bg-slate-50 text-slate-700 text-xs font-medium rounded-lg"
                      >
                        <Download className="w-3.5 h-3.5" />
                        Excel (.xlsx)
                      </button>
                      <button
                        onClick={() =>
                          downloadFile(
                            `/api/accreditation/packs/${pack.id}/export?format=json`,
                            `${pack.framework}_${pack.academic_year}.json`
                          )
                        }
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-slate-300 hover:bg-slate-50 text-slate-700 text-xs font-medium rounded-lg"
                      >
                        <Download className="w-3.5 h-3.5" />
                        JSON
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {pack.criteria.map((c) => (
                      <div
                        key={c.code}
                        className="border border-slate-200 rounded-lg p-3 bg-slate-50 space-y-1.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-slate-800">
                            {c.code}: {c.name}
                          </span>
                          <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-white border border-slate-200 text-slate-700">
                            {c.status}
                          </span>
                        </div>
                        <div className="text-xs text-slate-600 space-y-0.5">
                          {Object.entries(c.metrics).map(([k, v]) => (
                            <div key={k} className="flex justify-between">
                              <span className="text-slate-500">{k.replace(/_/g, ' ')}</span>
                              <span className="font-mono font-semibold text-slate-900">
                                {v === null ? 'N/A' : String(v)}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>

                  {pack.data_gaps.length > 0 && (
                    <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-900">
                      <span className="font-semibold">Explicit Data Limitations: </span>
                      {pack.data_gaps.join(' • ')}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 2: REPORTS (Admin + Student) */}
      {subTab === 'reports' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <FileText className="w-4 h-4 text-cyan-600" />
                {isAdmin ? 'Student Readiness Report Generator' : 'Generate My Readiness Report'}
              </h3>
              <p className="text-xs text-slate-600">
                Consolidates verified external profiles, evidence-gated skills, skill gaps,
                assessments, eligibility records, and learning milestones without inflating
                unverified resume claims.
              </p>
              {isAdmin && (
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">
                    Target Student
                  </label>
                  <select
                    value={selectedStudentId}
                    onChange={(e) => setSelectedStudentId(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
                  >
                    {students.map((s) => (
                      <option key={s.student_id} value={s.student_id}>
                        {s.full_name} ({s.department || 'N/A'} | {s.graduation_year || 'N/A'})
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <button
                onClick={handleGenerateStudentReport}
                disabled={busy === 'student-report'}
                className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white text-sm font-medium rounded-lg disabled:opacity-50"
              >
                {busy === 'student-report' ? 'Generating...' : 'Generate Student Readiness Report'}
              </button>
            </div>

            {isAdmin && (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
                <h3 className="text-base font-semibold text-slate-900">
                  Institutional & Cohort Placement Report
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">Type</label>
                    <select
                      value={instReportCategory}
                      onChange={(e) =>
                        setInstReportCategory(
                          e.target.value as 'INSTITUTIONAL_PLACEMENT' | 'DEPARTMENT_ANALYSIS'
                        )
                      }
                      className="w-full px-2.5 py-2 text-sm border border-slate-300 rounded-lg bg-white"
                    >
                      <option value="INSTITUTIONAL_PLACEMENT">Institutional Overview</option>
                      <option value="DEPARTMENT_ANALYSIS">Department Analysis</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">
                      Batch Year
                    </label>
                    <input
                      value={instGradYear}
                      onChange={(e) => setInstGradYear(e.target.value)}
                      placeholder="All batches"
                      className="w-full px-2.5 py-2 text-sm border border-slate-300 rounded-lg"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">
                      Department
                    </label>
                    <input
                      value={instDepartment}
                      onChange={(e) => setInstDepartment(e.target.value)}
                      placeholder="All branches"
                      className="w-full px-2.5 py-2 text-sm border border-slate-300 rounded-lg"
                    />
                  </div>
                </div>
                <button
                  onClick={handleGenerateInstitutionalReport}
                  disabled={busy === 'inst-report'}
                  className="px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-medium rounded-lg disabled:opacity-50"
                >
                  {busy === 'inst-report' ? 'Generating...' : 'Generate Institutional Report'}
                </button>
              </div>
            )}
          </div>

          <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
            <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">
                Persisted Reports & Export History ({reports.length})
              </h3>
            </div>
            {reports.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-500">
                No generated reports yet. Use a generator above to create an auditable export.
              </div>
            ) : (
              <div className="divide-y divide-slate-200">
                {reports.map((rep) => {
                  const isStudentRep = rep.report_category === 'STUDENT_READINESS';
                  const baseExportPath = isStudentRep
                    ? `/api/reports/student/${rep.student_id}/export?report_id=${rep.id}&`
                    : `/api/reports/institutional/${rep.id}/export?`;
                  return (
                    <div
                      key={rep.id}
                      className="p-4 flex flex-wrap items-center justify-between gap-3 hover:bg-slate-50"
                    >
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-xs font-semibold">
                            {rep.report_category}
                          </span>
                          <span className="text-sm font-semibold text-slate-900">{rep.title}</span>
                        </div>
                        <p className="text-xs text-slate-500 mt-1 font-mono">
                          Checksum: {rep.checksum_sha256.slice(0, 24)}... • Created:{' '}
                          {rep.created_at ? new Date(rep.created_at).toLocaleString() : 'N/A'}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          onClick={() =>
                            downloadFile(`${baseExportPath}format=pdf`, `report_${rep.id.slice(0, 8)}.pdf`)
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-white"
                        >
                          <Download className="w-3.5 h-3.5" />
                          PDF
                        </button>
                        <button
                          onClick={() =>
                            downloadFile(`${baseExportPath}format=xlsx`, `report_${rep.id.slice(0, 8)}.xlsx`)
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-white"
                        >
                          <Download className="w-3.5 h-3.5" />
                          XLSX
                        </button>
                        <button
                          onClick={() =>
                            downloadFile(`${baseExportPath}format=csv`, `report_${rep.id.slice(0, 8)}.csv`)
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-white"
                        >
                          <Download className="w-3.5 h-3.5" />
                          CSV
                        </button>
                        <button
                          onClick={() =>
                            downloadFile(`${baseExportPath}format=json`, `report_${rep.id.slice(0, 8)}.json`)
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-white"
                        >
                          <Download className="w-3.5 h-3.5" />
                          JSON
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: OPEN BADGES 3.0 & W3C VC */}
      {subTab === 'credentials' && (
        <div className="space-y-6">
          {issuer && (
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-cyan-700 uppercase">
                  W3C Cryptographic Issuer ({issuer.algorithm})
                </div>
                <div className="text-sm font-semibold text-slate-900">{issuer.issuer_name}</div>
                <div className="text-xs font-mono text-slate-500 break-all">{issuer.issuer_did}</div>
              </div>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 text-xs font-semibold border border-emerald-200">
                <Lock className="w-3.5 h-3.5" />
                Ed25519 Private Key Encrypted at Rest
              </span>
            </div>
          )}

          {isAdmin && (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
              <h3 className="text-base font-semibold text-slate-900">
                Issue Evidence-Gated Open Badge 3.0 Credential
              </h3>
              <p className="text-xs text-slate-600">
                Only independently verified skills, verified platforms, passed assessments (&ge;60%),
                completed learning roadmaps (&ge;80%), or confirmed eligibility/offer records qualify.
                Unverified resume skills cannot be issued.
              </p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">Student</label>
                  <select
                    value={selectedStudentId}
                    onChange={(e) => setSelectedStudentId(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
                  >
                    {students.map((s) => (
                      <option key={s.student_id} value={s.student_id}>
                        {s.full_name} ({s.department || 'N/A'})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">
                    Verified Evidence Source
                  </label>
                  <select
                    value={selectedSourceKey}
                    onChange={(e) => setSelectedSourceKey(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
                  >
                    {eligibleSources.length === 0 ? (
                      <option value="">No verified evidence eligible for badge issuance</option>
                    ) : (
                      eligibleSources.map((src) => (
                        <option
                          key={`${src.achievement_type}::${src.source_entity_id}`}
                          value={`${src.achievement_type}::${src.source_entity_id}`}
                        >
                          [{src.achievement_type}] {src.label}
                        </option>
                      ))
                    )}
                  </select>
                </div>
                <button
                  onClick={handleIssueCredential}
                  disabled={!selectedSourceKey || busy === 'issue-vc'}
                  className="px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-medium rounded-lg disabled:opacity-50"
                >
                  {busy === 'issue-vc' ? 'Signing VC...' : 'Sign & Issue Open Badge'}
                </button>
              </div>
            </div>
          )}

          <div className="space-y-3">
            {credentials.length === 0 ? (
              <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
                No verifiable credentials issued yet.
              </div>
            ) : (
              credentials.map((cred) => (
                <div
                  key={cred.id}
                  className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="px-2 py-0.5 rounded bg-cyan-50 text-cyan-800 border border-cyan-200 text-xs font-semibold">
                          {cred.achievement_type}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-xs font-semibold ${
                            cred.status === 'ISSUED'
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-rose-100 text-rose-800'
                          }`}
                        >
                          {cred.status}
                        </span>
                        {cred.student_name && (
                          <span className="text-xs font-medium text-slate-600">
                            Recipient: {cred.student_name}
                          </span>
                        )}
                      </div>
                      <h4 className="text-base font-semibold text-slate-900 mt-1">{cred.title}</h4>
                      <p className="text-xs text-slate-600 mt-0.5">{cred.description}</p>
                      <p className="text-[11px] font-mono text-slate-500 mt-1">
                        ID: {cred.id} • Hash: {cred.credential_hash.slice(0, 20)}...
                      </p>
                    </div>

                    <div className="flex flex-wrap gap-2">
                      {!isAdmin && cred.status === 'ISSUED' && (
                        <button
                          onClick={() => handleToggleVisibility(cred)}
                          disabled={busy === `vis-${cred.id}`}
                          className={`px-3 py-1.5 text-xs font-medium rounded-lg border ${
                            cred.is_public_shareable
                              ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                              : 'border-slate-300 bg-slate-50 text-slate-700'
                          }`}
                        >
                          {cred.is_public_shareable ? 'Shared with Recruiters' : 'Private (Hidden)'}
                        </button>
                      )}
                      <button
                        onClick={() => {
                          setVerifyIdInput(cred.id);
                          setVerifyPayloadInput(JSON.stringify(cred.credential_json, null, 2));
                          setSubTab('verifier');
                        }}
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-cyan-300 bg-cyan-50 text-cyan-800 rounded-lg"
                      >
                        <Shield className="w-3.5 h-3.5" />
                        Verify
                      </button>
                      <button
                        onClick={() =>
                          downloadFile(
                            `/api/credentials/${cred.id}/pdf`,
                            `badge_${cred.id.slice(0, 8)}.pdf`
                          )
                        }
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-slate-50"
                      >
                        <Download className="w-3.5 h-3.5" />
                        Certificate PDF
                      </button>
                      <button
                        onClick={() =>
                          downloadFile(
                            `/api/credentials/${cred.id}/jsonld`,
                            `credential_${cred.id.slice(0, 8)}.jsonld`
                          )
                        }
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium border border-slate-300 rounded-lg hover:bg-slate-50"
                      >
                        <Download className="w-3.5 h-3.5" />
                        JSON-LD
                      </button>
                      {isAdmin && cred.status === 'ISSUED' && (
                        <button
                          onClick={() => setRevokeTargetId(cred.id)}
                          className="px-3 py-1.5 text-xs font-medium border border-rose-300 text-rose-700 hover:bg-rose-50 rounded-lg"
                        >
                          Revoke
                        </button>
                      )}
                    </div>
                  </div>

                  {cred.revocation_reason && (
                    <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 px-3 py-2 rounded-lg">
                      Revoked: {cred.revocation_reason}
                    </div>
                  )}

                  {isAdmin && revokeTargetId === cred.id && (
                    <div className="flex flex-wrap gap-2 pt-2 border-t border-slate-200">
                      <input
                        value={revokeReason}
                        onChange={(e) => setRevokeReason(e.target.value)}
                        placeholder="Mandatory revocation justification (min 5 chars)..."
                        className="flex-1 min-w-[220px] px-3 py-1.5 text-xs border border-rose-300 rounded-lg"
                      />
                      <button
                        onClick={() => handleRevokeCredential(cred.id)}
                        disabled={busy === `revoke-${cred.id}`}
                        className="px-3 py-1.5 bg-rose-600 text-white text-xs font-medium rounded-lg"
                      >
                        Confirm Revoke
                      </button>
                      <button
                        onClick={() => {
                          setRevokeTargetId(null);
                          setRevokeReason('');
                        }}
                        className="px-3 py-1.5 text-xs text-slate-600 border border-slate-300 rounded-lg"
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 4: CRYPTOGRAPHIC VERIFIER */}
      {subTab === 'verifier' && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <Search className="w-4 h-4 text-cyan-600" />
                Verify by Credential ID
              </h3>
              <p className="text-xs text-slate-600">
                Checks live Ed25519 signature against the persisted institution DID key and checks
                revocation / expiration status.
              </p>
              <div className="flex gap-2">
                <input
                  value={verifyIdInput}
                  onChange={(e) => setVerifyIdInput(e.target.value)}
                  placeholder="Enter credential UUID..."
                  className="flex-1 px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg"
                />
                <button
                  onClick={handleVerifyById}
                  disabled={busy === 'verify-id'}
                  className="px-4 py-2 bg-slate-900 text-white text-sm font-medium rounded-lg"
                >
                  Verify ID
                </button>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <Shield className="w-4 h-4 text-cyan-600" />
                Verify Raw W3C VC JSON-LD Payload
              </h3>
              <textarea
                rows={5}
                value={verifyPayloadInput}
                onChange={(e) => setVerifyPayloadInput(e.target.value)}
                placeholder="Paste exported .jsonld credential payload here (tampering any field triggers TAMPERED status)..."
                className="w-full px-3 py-2 text-xs font-mono border border-slate-300 rounded-lg"
              />
              <button
                onClick={handleVerifyPayload}
                disabled={busy === 'verify-payload'}
                className="px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-medium rounded-lg"
              >
                Verify Cryptographic Proof
              </button>
            </div>
          </div>

          {verifyResult && (
            <div
              className={`rounded-xl border p-5 space-y-2 ${
                verifyResult.verification_status === 'VALID'
                  ? 'bg-emerald-50 border-emerald-200 text-emerald-950'
                  : 'bg-rose-50 border-rose-200 text-rose-950'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-lg font-bold">
                  Verification Result: {verifyResult.verification_status}
                </span>
                <span className="text-xs font-mono px-2.5 py-1 rounded bg-white/80 border">
                  signature_valid={String(verifyResult.signature_valid)}
                </span>
              </div>
              <p className="text-sm">{verifyResult.details}</p>
              <div className="text-xs font-mono pt-2 grid grid-cols-1 md:grid-cols-2 gap-2">
                <div>Issuer DID: {verifyResult.issuer_did || 'N/A'}</div>
                <div>Credential ID: {verifyResult.credential_id || 'N/A'}</div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
