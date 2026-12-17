import { BookOpen, ExternalLink, FileText, ShieldCheck, X } from 'lucide-react';
import type { RecruiterCandidateDetail } from '../../types/recruiter';

interface Props {
  detail: RecruiterCandidateDetail;
  onClose: () => void;
}

export function RecruiterCandidateProfileModal({ detail, onClose }: Props) {
  const { basic, academics, skills, projects, external_profiles, assessments, eligibility, learning_progress } = detail;

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-4xl w-full p-6 space-y-5 shadow-2xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between border-b border-slate-200 pb-4">
          <div>
            <h2 className="text-lg font-bold text-slate-900">{basic.full_name}</h2>
            <p className="text-xs text-slate-500">
              {basic.institution || 'Institution'} • {basic.department || 'Branch N/A'} • Batch{' '}
              {basic.graduation_year || 'N/A'}
              {basic.authorized_email ? ` • ${basic.authorized_email}` : ' • Email withheld until applicant applies'}
            </p>
          </div>
          <button onClick={onClose} className="p-1 rounded-lg hover:bg-slate-100">
            <X className="w-5 h-5 text-slate-500" />
          </button>
        </div>

        {/* A & B. Summary, Resume & Academics */}
        <div className="grid md:grid-cols-2 gap-4 text-xs">
          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
            <p className="font-bold text-slate-800 flex items-center gap-1.5">
              <FileText className="w-4 h-4 text-indigo-600" /> Profile & Resume
            </p>
            {basic.professional_summary && <p className="text-slate-600">{basic.professional_summary}</p>}
            <p className="text-slate-600">
              <strong>Target Roles:</strong> {basic.target_roles.join(', ') || 'None specified'}
            </p>
            <p className="text-slate-600">
              <strong>Resume:</strong> {basic.resume ? `${basic.resume.filename}` : 'No resume uploaded'}
            </p>
            {basic.application && (
              <p className="text-indigo-700 font-semibold">
                Application Status: {basic.application.status} ({basic.application.current_stage || 'Submitted'})
              </p>
            )}
          </div>

          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
            <p className="font-bold text-slate-800">Academic Record</p>
            {academics ? (
              <div className="grid grid-cols-2 gap-2 text-slate-700">
                <div>
                  CGPA: <strong>{academics.cgpa ?? 'Unavailable'}</strong> / {academics.cgpa_scale}
                </div>
                <div>
                  Degree: <strong>{academics.degree || 'N/A'}</strong>
                </div>
                <div>
                  Percentage: <strong>{academics.percentage ?? 'N/A'}</strong>
                </div>
                <div>
                  Active Backlogs:{' '}
                  <strong>{academics.active_backlogs !== null ? academics.active_backlogs : 'Restricted'}</strong>
                </div>
              </div>
            ) : (
              <p className="text-slate-500">Academic details not provided by student.</p>
            )}
          </div>
        </div>

        {/* C. Normalized Technical Skills */}
        <div className="space-y-2">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
            Normalized Skill Profile & Evidence ({skills.length})
          </h3>
          {skills.length === 0 ? (
            <p className="text-xs text-slate-500">No extracted technical skills recorded.</p>
          ) : (
            <div className="grid sm:grid-cols-2 md:grid-cols-3 gap-2 text-xs">
              {skills.map((sk) => (
                <div key={sk.skill_id} className="p-2.5 rounded-xl border border-slate-200 bg-white">
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-bold text-slate-900">{sk.skill_name}</span>
                    <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] font-semibold">
                      {sk.proficiency_level}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 mt-1">
                    {sk.evidence_status} • {sk.evidence_count} evidence items ({sk.sources.join(', ')})
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* D & E. Projects & Permitted External Profiles */}
        <div className="grid md:grid-cols-2 gap-4 text-xs">
          <div className="space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Verified & Documented Projects ({projects.length})
            </h3>
            {projects.length === 0 ? (
              <p className="text-slate-500">No projects listed.</p>
            ) : (
              projects.map((p) => (
                <div key={p.id} className="p-3 rounded-xl border border-slate-200 space-y-1">
                  <p className="font-bold text-slate-900">{p.title}</p>
                  {p.description && <p className="text-slate-600">{p.description}</p>}
                  {p.student_contribution && (
                    <p className="text-slate-500">Contribution: {p.student_contribution}</p>
                  )}
                  <div className="flex flex-wrap gap-1 pt-1">
                    {p.technologies.map((t) => (
                      <span key={t} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px]">
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Permitted External Profiles ({external_profiles.length})
            </h3>
            {external_profiles.length === 0 ? (
              <p className="text-slate-500">No profiles permitted for recruiter showcase.</p>
            ) : (
              external_profiles.map((ep) => (
                <div key={ep.profile_id} className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/40 flex items-center justify-between">
                  <div>
                    <p className="font-bold text-slate-900 uppercase flex items-center gap-1">
                      <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" /> {ep.platform}
                    </p>
                    <p className="text-slate-600">
                      {ep.verification_status} • Score:{' '}
                      {ep.verification_score !== null ? `${ep.verification_score}/100` : 'N/A'}
                    </p>
                  </div>
                  <a
                    href={ep.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-indigo-700 font-semibold hover:underline"
                  >
                    Open <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              ))
            )}
          </div>
        </div>

        {/* F & G. Assessments & Official Eligibility */}
        <div className="grid md:grid-cols-2 gap-4 text-xs">
          <div className="p-4 rounded-xl border border-slate-200 space-y-2">
            <h3 className="font-bold text-slate-900">Assessment Results ({assessments.length})</h3>
            {assessments.length === 0 ? (
              <p className="text-slate-500">No completed assessments available.</p>
            ) : (
              assessments.map((a) => (
                <div key={a.attempt_id} className="flex justify-between p-2 rounded-lg bg-slate-50">
                  <span className="font-semibold text-slate-800">{a.assessment_type}</span>
                  <span>
                    {a.score ?? 'N/A'} / {a.max_score ?? 'N/A'} ({a.percentage ?? 'N/A'}%)
                  </span>
                </div>
              ))
            )}
          </div>

          <div className="p-4 rounded-xl border border-slate-200 space-y-2">
            <h3 className="font-bold text-slate-900">Placement Eligibility Agent Result</h3>
            {eligibility ? (
              <>
                <p className="font-semibold text-indigo-700">
                  {eligibility.effective_status} (Rule v{eligibility.rule_set_version})
                </p>
                <p className="text-slate-600">{eligibility.summary_explanation}</p>
                <div className="space-y-1">
                  {eligibility.checklist.map((c, i) => (
                    <div key={i} className="flex justify-between text-[11px] bg-slate-50 px-2 py-1 rounded">
                      <span>{c.criterion}</span>
                      <span className="font-semibold">{c.result}</span>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <p className="text-slate-500">Select a drive context to inspect drive-specific rule eligibility.</p>
            )}
          </div>
        </div>

        {/* H. Learning Progress (Student-Consent Gated) */}
        <div className="p-4 rounded-xl border border-slate-200 text-xs space-y-1.5">
          <h3 className="font-bold text-slate-900 flex items-center gap-1.5">
            <BookOpen className="w-4 h-4 text-indigo-600" /> Personalized Learning Progress
          </h3>
          {learning_progress.authorized_by_student ? (
            <div className="space-y-1">
              {(learning_progress.paths || []).map((lp) => (
                <p key={lp.id} className="text-slate-700">
                  Roadmap: <strong>{lp.target_role}</strong> — {lp.overall_progress_pct}% ({lp.status})
                </p>
              ))}
              {learning_progress.completed_objectives && learning_progress.completed_objectives.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {learning_progress.completed_objectives.map((o, idx) => (
                    <span key={idx} className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[11px]">
                      Completed: {o.skill_name}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <p className="text-slate-500">{learning_progress.message}</p>
          )}
        </div>
      </div>
    </div>
  );
}
