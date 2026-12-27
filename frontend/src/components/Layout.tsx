import React, { useEffect, useState } from 'react';
import {
  Activity,
  Award,
  BarChart3,
  Bell,
  BookOpen,
  Briefcase,
  Building2,
  ClipboardCheck,
  Cpu,
  FileBarChart2,
  FileText,
  FolderGit2,
  KeyRound,
  LayoutDashboard,
  LogOut,
  PlusCircle,
  Search,
  Shield,
  Sliders,
  UserCheck,
  Users,
  X,
} from 'lucide-react';
import { apiRequest, setAuthToken } from '../api/client';
import type { UserProfile } from '../types/verification';

interface HeaderNotification {
  id: string;
  title: string;
  message: string;
  is_read: boolean;
  created_at: string | null;
}

export type NavTab =
  | 'overview'
  | 'add-profiles'
  | 'progress'
  | 'profile-detail'
  | 'consolidated-report'
  | 'skills-overview'
  | 'skill-detail'
  | 'resume-profile'
  | 'projects-github'
  | 'skill-report'
  | 'skill-gap'
  | 'learning-path'
  | 'assessments'
  | 'eligibility'
  | 'placement-hub'
  | 'admin-dashboard'
  | 'tnp-students'
  | 'tnp-outcomes'
  | 'tnp-mock-drives'
  | 'tnp-calendar'
  | 'tnp-announcements'
  | 'tnp-reports'
  | 'tnp-settings'
  | 'tnp-drives'
  | 'tnp-eligibility'
  | 'tnp-assessments'
  | 'tnp-gaps'
  | 'tnp-learning'
  | 'tnp-predictive'
  | 'tnp-industry'
  | 'tnp-governance'
  | 'tnp-verifications'
  | 'tnp-accreditation'
  | 'student-credentials'
  | 'recruiter-portal'
  | 'recruiter-companies'
  | 'recruiter-drives'
  | 'recruiter-discovery'
  | 'recruiter-feedback'
  | 'recruiter-analytics'
  | 'recruiter-notifications'
  | 'recruiter-account'
  | 'recruiter-showcase';

interface LayoutProps {
  user: UserProfile;
  activeTab: NavTab;
  onNavigate: (tab: NavTab) => void;
  onLogout: () => void;
  children: React.ReactNode;
}

export function Layout({ user, activeTab, onNavigate, onLogout, children }: LayoutProps) {
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState<HeaderNotification[]>([]);
  const [pwOpen, setPwOpen] = useState(false);
  const [curPw, setCurPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confPw, setConfPw] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState<string | null>(null);
  const [pwErr, setPwErr] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    apiRequest<{ notifications: HeaderNotification[] }>('/api/placement/notifications')
      .then((res) => {
        if (active) setNotifications(res.notifications || []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [user.id, activeTab]);

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  async function handleMarkRead(id: string) {
    try {
      await apiRequest(`/api/placement/notifications/${id}/read`, { method: 'POST' });
      setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    } catch {
      // ignore transient error
    }
  }

  async function handleServerLogout() {
    try {
      await apiRequest('/api/auth/logout', { method: 'POST' });
    } catch {
      // Always proceed with local sign-out
    }
    onLogout();
  }

  async function handleChangePassword(e: React.FormEvent) {
    e.preventDefault();
    setPwErr(null);
    setPwMsg(null);
    if (newPw !== confPw) {
      setPwErr('New passwords do not match.');
      return;
    }
    setPwBusy(true);
    try {
      const res = await apiRequest<{ message: string; access_token?: string }>(
        '/api/auth/change-password',
        {
          method: 'POST',
          body: JSON.stringify({ current_password: curPw, new_password: newPw }),
        }
      );
      if (res.access_token) setAuthToken(res.access_token);
      setPwMsg(res.message);
      setCurPw('');
      setNewPw('');
      setConfPw('');
    } catch (err) {
      setPwErr(err instanceof Error ? err.message : 'Failed to change password.');
    } finally {
      setPwBusy(false);
    }
  }
  const studentLinks: Array<{ id: NavTab; label: string; group: string; icon: React.ReactNode }> = [
    { id: 'overview', label: 'Verification Overview', group: 'Profile Verification', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'add-profiles', label: 'Add External Profiles', group: 'Profile Verification', icon: <PlusCircle className="w-4 h-4" /> },
    { id: 'progress', label: 'Verification Progress', group: 'Profile Verification', icon: <Activity className="w-4 h-4" /> },
    { id: 'consolidated-report', label: 'Consolidated Report', group: 'Profile Verification', icon: <FileBarChart2 className="w-4 h-4" /> },
    { id: 'skills-overview', label: 'Skill Profile Overview', group: 'Skill Profiling', icon: <Cpu className="w-4 h-4" /> },
    { id: 'resume-profile', label: 'Resume & Background', group: 'Skill Profiling', icon: <FileText className="w-4 h-4" /> },
    { id: 'projects-github', label: 'Projects & GitHub', group: 'Skill Profiling', icon: <FolderGit2 className="w-4 h-4" /> },
    { id: 'skill-report', label: 'Skill Profile Report', group: 'Skill Profiling', icon: <Award className="w-4 h-4" /> },
    { id: 'skill-gap', label: 'Skill Gap Analysis', group: 'Gap & Readiness', icon: <Sliders className="w-4 h-4" /> },
    { id: 'learning-path', label: 'Learning Path', group: 'Gap & Readiness', icon: <BookOpen className="w-4 h-4" /> },
    { id: 'assessments', label: 'Assessments & Interview', group: 'Gap & Readiness', icon: <ClipboardCheck className="w-4 h-4" /> },
    { id: 'eligibility', label: 'Placement Eligibility', group: 'Gap & Readiness', icon: <Briefcase className="w-4 h-4" /> },
    { id: 'placement-hub', label: 'Placement Drives & Offers', group: 'Gap & Readiness', icon: <Award className="w-4 h-4" /> },
    { id: 'student-credentials', label: 'Reports & Credentials', group: 'Gap & Readiness', icon: <Award className="w-4 h-4" /> },
  ];

  const adminLinks: Array<{ id: NavTab; label: string; group?: string; icon: React.ReactNode }> = [
    { id: 'admin-dashboard', label: 'T&P Overview', group: 'Command Center', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'tnp-students', label: 'Students & Readiness', group: 'Command Center', icon: <Users className="w-4 h-4" /> },
    { id: 'tnp-drives', label: 'Drives & Companies', group: 'Recruitment Ops', icon: <Briefcase className="w-4 h-4" /> },
    { id: 'tnp-outcomes', label: 'Placement Outcomes', group: 'Recruitment Ops', icon: <Award className="w-4 h-4" /> },
    { id: 'tnp-mock-drives', label: 'Mock Drives', group: 'Recruitment Ops', icon: <Activity className="w-4 h-4" /> },
    { id: 'tnp-eligibility', label: 'Eligibility Reviews', group: 'Agents & Quality', icon: <Sliders className="w-4 h-4" /> },
    { id: 'tnp-verifications', label: 'Profile Verifications', group: 'Agents & Quality', icon: <Shield className="w-4 h-4" /> },
    { id: 'tnp-assessments', label: 'Assessments & Bank', group: 'Agents & Quality', icon: <ClipboardCheck className="w-4 h-4" /> },
    { id: 'tnp-gaps', label: 'Cohort Skill Gaps', group: 'Cohort Intelligence', icon: <BarChart3 className="w-4 h-4" /> },
    { id: 'tnp-learning', label: 'Learning Progress', group: 'Cohort Intelligence', icon: <BookOpen className="w-4 h-4" /> },
    { id: 'tnp-predictive', label: 'Predictive Analytics', group: 'Cohort Intelligence', icon: <Activity className="w-4 h-4" /> },
    { id: 'tnp-industry', label: 'Industry Intelligence', group: 'Cohort Intelligence', icon: <Briefcase className="w-4 h-4" /> },
    { id: 'tnp-governance', label: 'Trust & Governance', group: 'Comms & Governance', icon: <Shield className="w-4 h-4" /> },
    { id: 'tnp-calendar', label: 'Placement Calendar', group: 'Comms & Governance', icon: <FileText className="w-4 h-4" /> },
    { id: 'tnp-announcements', label: 'Announcements', group: 'Comms & Governance', icon: <Bell className="w-4 h-4" /> },
    { id: 'tnp-reports', label: 'Reports & Export', group: 'Comms & Governance', icon: <FileBarChart2 className="w-4 h-4" /> },
    { id: 'tnp-accreditation', label: 'Accreditation & Badges', group: 'Comms & Governance', icon: <Award className="w-4 h-4" /> },
    { id: 'tnp-settings', label: 'Settings & Audit', group: 'Comms & Governance', icon: <Sliders className="w-4 h-4" /> },
  ];

  const recruiterLinks: Array<{ id: NavTab; label: string; group?: string; icon: React.ReactNode }> = [
    { id: 'recruiter-portal', label: 'Recruiter Overview', group: 'Workspace', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'recruiter-companies', label: 'Companies', group: 'Workspace', icon: <Building2 className="w-4 h-4" /> },
    { id: 'recruiter-drives', label: 'Drives, Interviews & Offers', group: 'Hiring Pipeline', icon: <Briefcase className="w-4 h-4" /> },
    { id: 'recruiter-discovery', label: 'Candidate Discovery & Compare', group: 'Hiring Pipeline', icon: <Search className="w-4 h-4" /> },
    { id: 'recruiter-feedback', label: 'Interview Feedback', group: 'Hiring Pipeline', icon: <ClipboardCheck className="w-4 h-4" /> },
    { id: 'recruiter-analytics', label: 'Recruitment Analytics', group: 'Insights & Alerts', icon: <BarChart3 className="w-4 h-4" /> },
    { id: 'recruiter-notifications', label: 'Notifications', group: 'Insights & Alerts', icon: <Bell className="w-4 h-4" /> },
    { id: 'recruiter-showcase', label: 'Verified Talent Showcase', group: 'Governance', icon: <Users className="w-4 h-4" /> },
    { id: 'recruiter-account', label: 'Account Settings', group: 'Governance', icon: <UserCheck className="w-4 h-4" /> },
  ];

  const links =
    user.role === 'student'
      ? studentLinks
      : user.role === 'tnp_admin'
      ? adminLinks
      : recruiterLinks;

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 bg-white border-b border-slate-200 px-4 sm:px-6 h-16 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm">
            <Shield className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-bold text-slate-900 tracking-tight">SkillBridge AI</span>
              <span className="hidden sm:inline-flex text-[11px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200">
                Placement Intelligence
              </span>
            </div>
            <p className="text-xs text-slate-500">
              {user.institution_name || user.institution_code || 'Placement Intelligence Platform'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          {/* Global Notification Bell */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setNotifOpen((o) => !o)}
              aria-label="Notifications"
              className="relative p-2 rounded-lg text-slate-600 hover:text-slate-900 hover:bg-slate-100 border border-slate-200 transition"
            >
              <Bell className="w-4 h-4" />
              {unreadCount > 0 && (
                <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-600 text-white text-[10px] font-bold flex items-center justify-center">
                  {unreadCount > 99 ? '99+' : unreadCount}
                </span>
              )}
            </button>
            {notifOpen && (
              <div className="absolute right-0 mt-2 w-80 max-h-96 overflow-y-auto bg-white rounded-2xl border border-slate-200 shadow-lg z-50 p-3 space-y-2">
                <div className="flex items-center justify-between pb-1 border-b border-slate-100">
                  <span className="text-xs font-bold text-slate-900">Notifications ({unreadCount} unread)</span>
                  <button type="button" onClick={() => setNotifOpen(false)} className="text-slate-400 hover:text-slate-700">
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
                {notifications.length === 0 ? (
                  <p className="text-xs text-slate-500 py-3 text-center">No notifications yet.</p>
                ) : (
                  notifications.slice(0, 12).map((n) => (
                    <div
                      key={n.id}
                      onClick={() => {
                        if (!n.is_read) handleMarkRead(n.id);
                      }}
                      className={`p-2.5 rounded-xl border text-xs cursor-pointer transition ${
                        n.is_read
                          ? 'bg-white border-slate-100 text-slate-600'
                          : 'bg-indigo-50/60 border-indigo-200 text-slate-900'
                      }`}
                    >
                      <p className="font-semibold">{n.title}</p>
                      <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2">{n.message}</p>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>

          <div className="text-right hidden sm:block">
            <p className="text-sm font-semibold text-slate-800">{user.full_name}</p>
            <p className="text-xs text-slate-500 capitalize">
              {user.role.replace('_', ' ')} • {user.email}
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setPwErr(null);
              setPwMsg(null);
              setPwOpen(true);
            }}
            title="Change Password"
            className="inline-flex items-center gap-1.5 p-2 sm:px-3 sm:py-1.5 rounded-lg text-sm font-medium text-slate-700 hover:text-slate-900 hover:bg-slate-100 border border-slate-200 transition"
          >
            <KeyRound className="w-4 h-4" />
            <span className="hidden lg:inline">Password</span>
          </button>
          <button
            onClick={handleServerLogout}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium text-slate-700 hover:text-slate-900 hover:bg-slate-100 border border-slate-200 transition"
          >
            <LogOut className="w-4 h-4" />
            <span className="hidden sm:inline">Sign Out</span>
          </button>
        </div>
      </header>

      {user.is_synthetic_demo && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-1.5 text-center text-xs font-medium text-amber-800">
          Synthetic Demonstration Environment — Sample profiles are clearly labeled and never represent real student verifications.
        </div>
      )}

      <div className="flex-1 flex max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 gap-6">
        {/* Sidebar Navigation */}
        <aside className="hidden md:flex flex-col w-60 shrink-0 gap-1">
          {links.map((item, idx) => {
            const showGroup = item.group && (idx === 0 || links[idx - 1].group !== item.group);
            const active =
              activeTab === item.id ||
              (item.id === 'overview' && activeTab === 'profile-detail') ||
              (item.id === 'skills-overview' && activeTab === 'skill-detail');
            return (
              <React.Fragment key={item.id}>
                {showGroup && (
                  <p className="px-3.5 pt-3 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                    {item.group}
                  </p>
                )}
                <button
                  onClick={() => onNavigate(item.id)}
                  className={`flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl text-sm font-medium text-left ${
                    active
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-600 hover:bg-white hover:text-slate-900 hover:shadow-xs'
                  }`}
                >
                  {item.icon}
                  {item.label}
                </button>
              </React.Fragment>
            );
          })}
        </aside>

        {/* Mobile Nav */}
        <div className="md:hidden fixed bottom-0 left-0 right-0 z-30 bg-white border-t border-slate-200 flex justify-around py-2 px-2">
          {links.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => onNavigate(item.id)}
                className={`flex flex-col items-center gap-0.5 px-2 py-1 rounded-lg text-[11px] font-medium ${
                  active ? 'text-indigo-600' : 'text-slate-500'
                }`}
              >
                {item.icon}
                <span className="truncate max-w-[80px]">{item.label.split(' ')[0]}</span>
              </button>
            );
          })}
        </div>

        {/* Main Content */}
        <main className="flex-1 min-w-0 pb-16 md:pb-6">{children}</main>
      </div>

      {/* Change Password Modal */}
      {pwOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleChangePassword}
            className="w-full max-w-sm bg-white rounded-2xl border border-slate-200 shadow-xl p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Change Password</h3>
              <button type="button" onClick={() => setPwOpen(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            {pwMsg && <div className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800">{pwMsg}</div>}
            {pwErr && <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">{pwErr}</div>}
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Current Password</label>
              <input
                type="password"
                required
                value={curPw}
                onChange={(e) => setCurPw(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">New Password</label>
              <input
                type="password"
                required
                minLength={8}
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
                placeholder="Min 8 characters"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Confirm New Password</label>
              <input
                type="password"
                required
                minLength={8}
                value={confPw}
                onChange={(e) => setConfPw(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPwOpen(false)}
                className="px-3 py-2 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100"
              >
                Close
              </button>
              <button
                type="submit"
                disabled={pwBusy}
                className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700 disabled:opacity-60"
              >
                {pwBusy ? 'Updating...' : 'Update Password'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
