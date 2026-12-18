import { useCallback, useEffect, useState } from 'react';
import { apiRequest, getAuthToken, setAuthToken } from './api/client';
import { Layout, type NavTab } from './components/Layout';
import { AddProfilesPage } from './pages/AddProfilesPage';
import { AdminDashboardPage } from './pages/AdminDashboardPage';
import { AssessmentCenterPage } from './pages/AssessmentCenterPage';
import { ConsolidatedReportPage } from './pages/ConsolidatedReportPage';
import { LearningPathPage } from './pages/LearningPathPage';
import { LoginPage } from './pages/LoginPage';
import { ProfileDetailPage } from './pages/ProfileDetailPage';
import { ProjectsAndGitHubPage } from './pages/ProjectsAndGitHubPage';
import { RecruiterPortalPage } from './pages/RecruiterPortalPage';
import { ResumeAndProfilePage } from './pages/ResumeAndProfilePage';
import { SkillDetailPage } from './pages/SkillDetailPage';
import { SkillGapPage } from './pages/SkillGapPage';
import { SkillOverviewPage } from './pages/SkillOverviewPage';
import { SkillReportPage } from './pages/SkillReportPage';
import { StudentEligibilityPage } from './pages/StudentEligibilityPage';
import { StudentOverviewPage } from './pages/StudentOverviewPage';
import { StudentPlacementPage } from './pages/StudentPlacementPage';
import { ReportsCredentialsPanel } from './components/credentials/ReportsCredentialsPanel';
import { VerificationProgressPage } from './pages/VerificationProgressPage';
import type { StudentSkillProfileData } from './types/skills';
import type { StudentPlatformProfile, UserProfile } from './types/verification';

export default function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [bootstrapping, setBootstrapping] = useState(true);
  const [activeTab, setActiveTab] = useState<NavTab>('overview');
  const [profiles, setProfiles] = useState<StudentPlatformProfile[]>([]);
  const [loadingProfiles, setLoadingProfiles] = useState(false);
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  // Skill Profiling state
  const [skillProfileData, setSkillProfileData] = useState<StudentSkillProfileData | null>(null);
  const [loadingSkills, setLoadingSkills] = useState(false);
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null);

  const fetchProfiles = useCallback(async () => {
    setLoadingProfiles(true);
    try {
      const res = await apiRequest<{ profiles: StudentPlatformProfile[] }>('/api/profiles');
      setProfiles(res.profiles);
    } catch {
      // handled gracefully
    } finally {
      setLoadingProfiles(false);
    }
  }, []);

  const fetchSkillProfile = useCallback(async () => {
    setLoadingSkills(true);
    try {
      const res = await apiRequest<StudentSkillProfileData>('/api/skills/profile');
      setSkillProfileData(res);
    } catch {
      // handled gracefully
    } finally {
      setLoadingSkills(false);
    }
  }, []);

  useEffect(() => {
    const token = getAuthToken();
    if (!token) {
      setBootstrapping(false);
      return;
    }
    apiRequest<UserProfile>('/api/auth/me')
      .then((me) => {
        setUser(me);
        if (me.role === 'tnp_admin') setActiveTab('admin-dashboard');
        else if (me.role === 'recruiter') setActiveTab('recruiter-portal');
        else {
          setActiveTab('overview');
          fetchProfiles();
          fetchSkillProfile();
        }
      })
      .catch(() => {
        setAuthToken(null);
      })
      .finally(() => setBootstrapping(false));
  }, [fetchProfiles, fetchSkillProfile]);

  function handleAuthenticated(u: UserProfile) {
    setUser(u);
    if (u.role === 'tnp_admin') setActiveTab('admin-dashboard');
    else if (u.role === 'recruiter') setActiveTab('recruiter-portal');
    else {
      setActiveTab('overview');
      fetchProfiles();
      fetchSkillProfile();
    }
  }

  function handleLogout() {
    setAuthToken(null);
    setUser(null);
    setProfiles([]);
    setSkillProfileData(null);
    setSelectedProfileId(null);
    setSelectedSkillId(null);
    setActiveRunId(null);
  }

  async function handleRunVerification(profileIds?: string[]) {
    setLoadingProfiles(true);
    try {
      const res = await apiRequest<{ run_id: string }>('/api/verification/run', {
        method: 'POST',
        body: JSON.stringify({ profile_ids: profileIds || null, sync: false }),
      });
      setActiveRunId(res.run_id);
      setActiveTab('progress');
    } finally {
      setLoadingProfiles(false);
    }
  }

  async function handleDeleteProfile(profileId: string) {
    await apiRequest(`/api/profiles/${profileId}`, { method: 'DELETE' });
    await fetchProfiles();
  }

  if (bootstrapping) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-sm text-slate-500">
        Initializing SkillBridge AI...
      </div>
    );
  }

  if (!user) {
    return <LoginPage onAuthenticated={handleAuthenticated} />;
  }

  return (
    <Layout user={user} activeTab={activeTab} onNavigate={setActiveTab} onLogout={handleLogout}>
      {user.role === 'student' && (
        <>
          {activeTab === 'overview' && (
            <StudentOverviewPage
              profiles={profiles}
              loading={loadingProfiles}
              onAddMore={() => setActiveTab('add-profiles')}
              onSelectProfile={(id) => {
                setSelectedProfileId(id);
                setActiveTab('profile-detail');
              }}
              onRunVerification={handleRunVerification}
              onDeleteProfile={handleDeleteProfile}
            />
          )}

          {activeTab === 'add-profiles' && (
            <AddProfilesPage
              existingUrls={profiles.map((p) => p.normalized_url)}
              onSubmitted={(runId) => {
                fetchProfiles();
                if (runId) {
                  setActiveRunId(runId);
                  setActiveTab('progress');
                } else {
                  setActiveTab('overview');
                }
              }}
            />
          )}

          {activeTab === 'progress' && (
            <VerificationProgressPage
              runId={activeRunId}
              profiles={profiles}
              onRefreshProfiles={fetchProfiles}
              onSelectProfile={(id) => {
                setSelectedProfileId(id);
                setActiveTab('profile-detail');
              }}
            />
          )}

          {activeTab === 'profile-detail' && selectedProfileId && (
            <ProfileDetailPage
              profileId={selectedProfileId}
              onBack={() => setActiveTab('overview')}
              onRefreshParent={fetchProfiles}
            />
          )}

          {activeTab === 'consolidated-report' && (
            <ConsolidatedReportPage
              onSelectProfile={(id) => {
                setSelectedProfileId(id);
                setActiveTab('profile-detail');
              }}
            />
          )}

          {activeTab === 'skills-overview' && (
            <SkillOverviewPage
              data={skillProfileData}
              loading={loadingSkills}
              onRefresh={fetchSkillProfile}
              onSelectSkill={(id) => {
                setSelectedSkillId(id);
                setActiveTab('skill-detail');
              }}
            />
          )}

          {activeTab === 'skill-detail' && selectedSkillId && (
            <SkillDetailPage
              skillId={selectedSkillId}
              onBack={() => setActiveTab('skills-overview')}
              onRefreshParent={fetchSkillProfile}
            />
          )}

          {activeTab === 'resume-profile' && (
            <ResumeAndProfilePage
              data={skillProfileData}
              onRefresh={fetchSkillProfile}
            />
          )}

          {activeTab === 'projects-github' && (
            <ProjectsAndGitHubPage
              data={skillProfileData}
              onRefresh={fetchSkillProfile}
            />
          )}

          {activeTab === 'skill-report' && (
            <SkillReportPage
              onSelectSkill={(id) => {
                setSelectedSkillId(id);
                setActiveTab('skill-detail');
              }}
            />
          )}

          {activeTab === 'skill-gap' && <SkillGapPage />}

          {activeTab === 'learning-path' && (
            <LearningPathPage onRefreshSkillProfile={fetchSkillProfile} />
          )}

          {activeTab === 'assessments' && (
            <AssessmentCenterPage onRefreshSkillProfile={fetchSkillProfile} />
          )}

          {activeTab === 'eligibility' && <StudentEligibilityPage />}

          {activeTab === 'placement-hub' && <StudentPlacementPage />}

          {activeTab === 'student-credentials' && (
            <ReportsCredentialsPanel mode="student" studentId={user.id} />
          )}
        </>
      )}

      {user.role === 'tnp_admin' && <AdminDashboardPage activeSection={activeTab} />}

      {user.role === 'recruiter' && (
        <RecruiterPortalPage activeSection={activeTab} onNavigate={setActiveTab} />
      )}
    </Layout>
  );
}
