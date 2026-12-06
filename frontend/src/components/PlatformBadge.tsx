import React from 'react';
import {
  Award,
  BarChart3,
  Briefcase,
  Code2,
  Cpu,
  GitBranch,
  Globe,
  Terminal,
} from 'lucide-react';

const PLATFORM_CONFIG: Record<
  string,
  { label: string; bg: string; text: string; icon: React.ReactNode }
> = {
  github: {
    label: 'GitHub',
    bg: 'bg-slate-900 text-white',
    text: 'text-slate-900',
    icon: <GitBranch className="w-4 h-4" />,
  },
  codeforces: {
    label: 'Codeforces',
    bg: 'bg-blue-600 text-white',
    text: 'text-blue-700',
    icon: <BarChart3 className="w-4 h-4" />,
  },
  leetcode: {
    label: 'LeetCode',
    bg: 'bg-amber-500 text-white',
    text: 'text-amber-700',
    icon: <Code2 className="w-4 h-4" />,
  },
  kaggle: {
    label: 'Kaggle',
    bg: 'bg-sky-600 text-white',
    text: 'text-sky-700',
    icon: <Cpu className="w-4 h-4" />,
  },
  codechef: {
    label: 'CodeChef',
    bg: 'bg-orange-700 text-white',
    text: 'text-orange-700',
    icon: <Terminal className="w-4 h-4" />,
  },
  hackerrank: {
    label: 'HackerRank',
    bg: 'bg-emerald-600 text-white',
    text: 'text-emerald-700',
    icon: <Award className="w-4 h-4" />,
  },
  linkedin: {
    label: 'LinkedIn',
    bg: 'bg-indigo-700 text-white',
    text: 'text-indigo-700',
    icon: <Briefcase className="w-4 h-4" />,
  },
  generic: {
    label: 'Website / Other',
    bg: 'bg-slate-500 text-white',
    text: 'text-slate-600',
    icon: <Globe className="w-4 h-4" />,
  },
};

export function PlatformBadge({ platform }: { platform: string | null | undefined }) {
  const key = (platform || 'generic').toLowerCase();
  const cfg = PLATFORM_CONFIG[key] || PLATFORM_CONFIG.generic;
  return (
    <div className="inline-flex items-center gap-2">
      <span className={`inline-flex items-center justify-center w-7 h-7 rounded-lg ${cfg.bg}`}>
        {cfg.icon}
      </span>
      <span className={`font-semibold text-sm ${cfg.text}`}>{cfg.label}</span>
    </div>
  );
}
