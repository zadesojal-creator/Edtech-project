import React, { useEffect, useState } from 'react';
import { Shield, Sparkles, UserCheck, Building2, Briefcase } from 'lucide-react';
import { apiRequest, setAuthToken } from '../api/client';
import type { UserProfile } from '../types/verification';

interface LoginPageProps {
  onAuthenticated: (user: UserProfile) => void;
}

export function LoginPage({ onAuthenticated }: LoginPageProps) {
  const [mode, setMode] = useState<'login' | 'register' | 'forgot' | 'reset'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [fullName, setFullName] = useState('');
  const [role, setRole] = useState<'student'>('student');
  const [institutionCode, setInstitutionCode] = useState('');
  const [department, setDepartment] = useState('Computer Science & Engineering');
  const [graduationYear, setGraduationYear] = useState(() => new Date().getFullYear());
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [demoAccounts, setDemoAccounts] = useState<UserProfile[]>([]);
  const [institutions, setInstitutions] = useState<Array<{ id: string; code: string; name: string }>>([]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const verifyTok = params.get('verify_email_token');
    if (verifyTok) {
      params.delete('verify_email_token');
      const cleanUrl = `${window.location.pathname}${params.toString() ? `?${params.toString()}` : ''}`;
      window.history.replaceState({}, '', cleanUrl);
      apiRequest<{ message: string }>('/api/auth/verify-email', {
        method: 'POST',
        body: JSON.stringify({ token: verifyTok }),
      })
        .then((res) => setNotice(res.message))
        .catch((err) => setError(err instanceof Error ? err.message : 'Email verification failed.'));
    }
    const urlToken = params.get('reset_token');
    if (urlToken) {
      setResetToken(urlToken);
      setMode('reset');
      params.delete('reset_token');
      const cleanUrl = `${window.location.pathname}${params.toString() ? `?${params.toString()}` : ''}`;
      window.history.replaceState({}, '', cleanUrl);
    }
    apiRequest<{ enabled: boolean; accounts: UserProfile[] }>('/api/auth/demo-accounts')
      .then((res) => {
        if (res.enabled) setDemoAccounts(res.accounts);
      })
      .catch(() => {});
    apiRequest<{ institutions: Array<{ id: string; code: string; name: string }> }>('/api/auth/institutions')
      .then((res) => {
        const list = res.institutions || [];
        setInstitutions(list);
        if (list.length > 0) {
          setInstitutionCode((prev) => prev || list[0].code);
        }
      })
      .catch(() => {});
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      if (mode === 'forgot') {
        const res = await apiRequest<{ status: string; message: string; email_delivery: string }>(
          '/api/auth/forgot-password',
          {
            method: 'POST',
            body: JSON.stringify({ email }),
          }
        );
        setNotice(res.message);
        setMode('reset');
        return;
      }
      if (mode === 'reset') {
        if (newPassword !== confirmPassword) {
          setError('Passwords do not match.');
          return;
        }
        const res = await apiRequest<{ status: string; message: string }>(
          '/api/auth/reset-password',
          {
            method: 'POST',
            body: JSON.stringify({ token: resetToken.trim(), new_password: newPassword }),
          }
        );
        setNotice(res.message);
        setResetToken('');
        setNewPassword('');
        setConfirmPassword('');
        setMode('login');
        return;
      }
      const endpoint = mode === 'login' ? '/api/auth/login' : '/api/auth/register';
      const body =
        mode === 'login'
          ? { email, password }
          : {
              email,
              password,
              full_name: fullName,
              role,
              institution_code: institutionCode,
              department,
              graduation_year: graduationYear,
            };
      const res = await apiRequest<{ access_token: string; user: UserProfile }>(endpoint, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      setAuthToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setLoading(false);
    }
  }

  async function handleDemoLogin(demoEmail: string) {
    setError(null);
    setLoading(true);
    try {
      const res = await apiRequest<{ access_token: string; user: UserProfile }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: demoEmail, password: 'DemoPass123!' }),
      });
      setAuthToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo sign-in failed.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col lg:flex-row">
      {/* Left Hero */}
      <div className="lg:w-1/2 p-8 lg:p-14 flex flex-col justify-between text-white bg-gradient-to-br from-slate-900 via-indigo-950 to-slate-900 border-b lg:border-b-0 lg:border-r border-slate-800">
        <div>
          <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-full bg-indigo-500/15 border border-indigo-400/30 text-indigo-300 text-xs font-semibold mb-8">
            <Shield className="w-4 h-4" />
            SkillBridge AI • Placement Intelligence
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold tracking-tight leading-tight mb-4">
            Multi-Platform Student Profile Verification Agent
          </h1>
          <p className="text-slate-300 text-base max-w-xl leading-relaxed">
            Evidence-based verification across GitHub, Codeforces, LeetCode, Kaggle, CodeChef, HackerRank, LinkedIn, and personal portfolios—with explainable scoring, ownership checks, and strict recruiter showcase enforcement.
          </p>
        </div>

        <div className="grid sm:grid-cols-3 gap-4 mt-10">
          <div className="p-4 rounded-xl bg-white/5 border border-white/10">
            <UserCheck className="w-5 h-5 text-emerald-400 mb-2" />
            <h3 className="font-semibold text-sm">Independent Profiles</h3>
            <p className="text-xs text-slate-400 mt-1">
              Submit unlimited URLs; one failed account never invalidates verified profiles.
            </p>
          </div>
          <div className="p-4 rounded-xl bg-white/5 border border-white/10">
            <Building2 className="w-5 h-5 text-indigo-400 mb-2" />
            <h3 className="font-semibold text-sm">T&P Governance</h3>
            <p className="text-xs text-slate-400 mt-1">
              Configurable platform weights, thresholds, manual review overrides, and audit logs.
            </p>
          </div>
          <div className="p-4 rounded-xl bg-white/5 border border-white/10">
            <Briefcase className="w-5 h-5 text-amber-400 mb-2" />
            <h3 className="font-semibold text-sm">Recruiter Policy</h3>
            <p className="text-xs text-slate-400 mt-1">
              Backend-enforced showcase visibility ensures only eligible verified evidence is shared.
            </p>
          </div>
        </div>
      </div>

      {/* Right Auth Panel */}
      <div className="lg:w-1/2 bg-slate-50 p-6 sm:p-10 lg:p-14 flex items-center justify-center">
        <div className="w-full max-w-md space-y-6">
          <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-6 sm:p-8">
            <div className="flex gap-2 p-1 rounded-xl bg-slate-100 mb-6">
              <button
                type="button"
                onClick={() => {
                  setMode('login');
                  setError(null);
                  setNotice(null);
                }}
                className={`flex-1 py-2 text-sm font-semibold rounded-lg transition ${
                  mode === 'login' || mode === 'forgot' || mode === 'reset'
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600'
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode('register');
                  setError(null);
                  setNotice(null);
                }}
                className={`flex-1 py-2 text-sm font-semibold rounded-lg transition ${
                  mode === 'register' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                }`}
              >
                Create Account
              </button>
            </div>

            {notice && (
              <div className="mb-4 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">
                {notice}
              </div>
            )}

            {error && (
              <div className="mb-4 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-sm">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              {mode === 'register' && (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name</label>
                    <input
                      type="text"
                      required
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="e.g., Ananya Kulkarni"
                      className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Role</label>
                      <select
                        value={role}
                        onChange={(e) => setRole(e.target.value as 'student')}
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-slate-50 text-slate-700"
                      >
                        <option value="student">Student (Self-Service)</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Institution Code</label>
                      <input
                        type="text"
                        required
                        list="skillbridge-institutions"
                        placeholder="e.g., IITB or CAMPUS-CODE"
                        value={institutionCode}
                        onChange={(e) => setInstitutionCode(e.target.value)}
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      />
                      <datalist id="skillbridge-institutions">
                        {institutions.map((inst) => (
                          <option key={inst.id} value={inst.code}>
                            {inst.name}
                          </option>
                        ))}
                      </datalist>
                    </div>
                  </div>
                  {role === 'student' && (
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">Department</label>
                        <input
                          type="text"
                          value={department}
                          onChange={(e) => setDepartment(e.target.value)}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">Grad Year</label>
                        <input
                          type="number"
                          value={graduationYear}
                          onChange={(e) => setGraduationYear(Number(e.target.value))}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                        />
                      </div>
                    </div>
                  )}
                </>
              )}

              {(mode === 'login' || mode === 'register' || mode === 'forgot') && (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Email Address</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@institution.edu"
                    className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  />
                </div>
              )}

              {(mode === 'login' || mode === 'register') && (
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="block text-xs font-semibold text-slate-700">Password</label>
                    {mode === 'login' && (
                      <button
                        type="button"
                        onClick={() => {
                          setMode('forgot');
                          setError(null);
                          setNotice(null);
                        }}
                        className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
                      >
                        Forgot password?
                      </button>
                    )}
                  </div>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  />
                </div>
              )}

              {mode === 'reset' && (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Reset Code / Token</label>
                    <input
                      type="text"
                      required
                      value={resetToken}
                      onChange={(e) => setResetToken(e.target.value)}
                      placeholder="Paste the code from your email"
                      className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-xs font-mono focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">New Password</label>
                    <input
                      type="password"
                      required
                      minLength={8}
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="At least 8 characters"
                      className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Confirm New Password</label>
                    <input
                      type="password"
                      required
                      minLength={8}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter new password"
                      className="w-full px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    />
                  </div>
                </>
              )}

              <button
                type="submit"
                disabled={loading}
                className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-sm transition disabled:opacity-60"
              >
                {loading
                  ? mode === 'forgot'
                    ? 'Sending Reset Link...'
                    : mode === 'reset'
                    ? 'Updating Password...'
                    : 'Authenticating...'
                  : mode === 'login'
                  ? 'Sign In'
                  : mode === 'register'
                  ? 'Create Account'
                  : mode === 'forgot'
                  ? 'Send Password Reset Link'
                  : 'Reset Password'}
              </button>

              {(mode === 'forgot' || mode === 'reset') && (
                <div className="flex items-center justify-between pt-1 text-xs">
                  <button
                    type="button"
                    onClick={() => {
                      setMode('login');
                      setError(null);
                      setNotice(null);
                    }}
                    className="font-semibold text-slate-600 hover:text-slate-900"
                  >
                    ← Back to Sign In
                  </button>
                  {mode === 'forgot' && (
                    <button
                      type="button"
                      onClick={() => {
                        setMode('reset');
                        setError(null);
                        setNotice(null);
                      }}
                      className="font-semibold text-indigo-600 hover:text-indigo-700"
                    >
                      Already have a reset code?
                    </button>
                  )}
                </div>
              )}
            </form>
          </div>

          {demoAccounts.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">
                <Sparkles className="w-3.5 h-3.5 text-amber-500" />
                Synthetic Demo Personas (Evaluation Only)
              </div>
              <div className="space-y-2">
                {demoAccounts.map((acc) => (
                  <button
                    key={acc.id}
                    type="button"
                    disabled={loading}
                    onClick={() => handleDemoLogin(acc.email)}
                    className="w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl border border-slate-200 hover:border-indigo-300 hover:bg-indigo-50/40 transition text-left"
                  >
                    <div>
                      <p className="text-sm font-semibold text-slate-800">{acc.full_name}</p>
                      <p className="text-xs text-slate-500">
                        {acc.email} • {acc.institution_code}
                      </p>
                    </div>
                    <span className="text-[11px] font-semibold uppercase px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                      {acc.role.replace('_', ' ')}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
