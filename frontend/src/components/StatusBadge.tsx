import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Eye,
  EyeOff,
  HelpCircle,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import type { VerificationStatus } from '../types/verification';

const STATUS_META: Record<
  string,
  { label: string; classes: string; icon: React.ReactNode }
> = {
  VERIFIED: {
    label: 'Verified (L3)',
    classes: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    icon: <ShieldCheck className="w-3.5 h-3.5" />,
  },
  PARTIALLY_VERIFIED: {
    label: 'Partially Verified (L2)',
    classes: 'bg-amber-50 text-amber-700 border-amber-200',
    icon: <CheckCircle2 className="w-3.5 h-3.5" />,
  },
  NEEDS_REVIEW: {
    label: 'Needs Review',
    classes: 'bg-orange-50 text-orange-700 border-orange-200',
    icon: <AlertTriangle className="w-3.5 h-3.5" />,
  },
  INSUFFICIENT_EVIDENCE: {
    label: 'Insufficient Evidence',
    classes: 'bg-slate-100 text-slate-700 border-slate-300',
    icon: <HelpCircle className="w-3.5 h-3.5" />,
  },
  UNSUPPORTED: {
    label: 'Unsupported Platform',
    classes: 'bg-purple-50 text-purple-700 border-purple-200',
    icon: <ShieldAlert className="w-3.5 h-3.5" />,
  },
  UNVERIFIED: {
    label: 'Unverified (L1)',
    classes: 'bg-rose-50 text-rose-700 border-rose-200',
    icon: <XCircle className="w-3.5 h-3.5" />,
  },
  VERIFICATION_FAILED: {
    label: 'Verification Failed',
    classes: 'bg-red-50 text-red-700 border-red-200',
    icon: <XCircle className="w-3.5 h-3.5" />,
  },
  PROCESSING: {
    label: 'Processing',
    classes: 'bg-indigo-50 text-indigo-700 border-indigo-200',
    icon: <Loader2 className="w-3.5 h-3.5 animate-spin" />,
  },
  PENDING: {
    label: 'Pending',
    classes: 'bg-slate-100 text-slate-600 border-slate-200',
    icon: <Clock className="w-3.5 h-3.5" />,
  },
};

export function StatusBadge({ status }: { status: VerificationStatus | string }) {
  const meta = STATUS_META[status] || STATUS_META.PENDING;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${meta.classes}`}
    >
      {meta.icon}
      {meta.label}
    </span>
  );
}

export function ShowcaseBadge({
  canShowcase,
  label,
}: {
  canShowcase: boolean;
  label?: string;
}) {
  if (canShowcase) {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
        <Eye className="w-3 h-3" />
        {label === 'PARTIAL_LABELED' ? 'Showcase (Partial)' : 'Recruiter Allowed'}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-slate-100 text-slate-600 border border-slate-200">
      <EyeOff className="w-3 h-3" />
      {label === 'PENDING_REVIEW' ? 'Pending Review' : 'Restricted'}
    </span>
  );
}
