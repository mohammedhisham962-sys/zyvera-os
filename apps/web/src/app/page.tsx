import Link from 'next/link';
import {
  ArrowRight,
  Bot,
  Code2,
  GitPullRequest,
  Layers,
  Lock,
  ShieldCheck,
  Terminal,
  Wrench,
} from 'lucide-react';
import { MarketingHeader } from '@/components/layout/MarketingHeader';
import {
  Badge,
  BrandLogo,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui';

const CAPABILITIES = [
  {
    icon: Code2,
    title: 'AI-Powered Software Development',
    description:
      'Turn structured client feature requests into architectural specifications, clean code changes, and pull requests verified by automated test suites.',
  },
  {
    icon: Wrench,
    title: 'Continuous Maintenance & Remediation',
    description:
      'Isolate regressions, diagnose root causes across your repository, and validate fixes inside sandboxed environments before any release.',
  },
  {
    icon: ShieldCheck,
    title: 'Security & Human Approval Governance',
    description:
      'Every engineering workflow passes deterministic security checks and mandatory human sign-off prior to merge or deployment.',
  },
];

const WORKFLOW_STAGES = [
  { step: '01', name: 'Ticket Triage', detail: 'Classify request, scope & acceptance criteria' },
  { step: '02', name: 'Repository Analysis', detail: 'Map architecture, stack & candidate files' },
  { step: '03', name: 'Architectural Plan', detail: 'Design minimal-diff changes & test strategy' },
  { step: '04', name: 'Sandboxed Build', detail: 'Implement patches in isolated worktrees' },
  { step: '05', name: 'QA & Debugging', detail: 'Verify tests, linters & regression safety' },
  { step: '06', name: 'Security & Approval', detail: 'Audit diffs and enforce human release gate' },
];

const ARCHITECTURE_PILLARS = [
  {
    icon: Layers,
    title: 'Strict Organization Isolation',
    description:
      'Every project, ticket, repository, and audit event is strictly scoped to its client organization with backend RBAC enforcement.',
  },
  {
    icon: Bot,
    title: 'Eight-Role Engineering Graph',
    description:
      'Ticket Analyst, Repository Analyst, Software Architect, Developer, QA, Security Reviewer, Release Agent, and Sentinel.',
  },
  {
    icon: Lock,
    title: 'Admin-Controlled Inference',
    description:
      'Configure approved AI inference providers centrally without vendor lock-in or exposing keys to client browsers.',
  },
];

export default function HomePage() {
  return (
    <div className="min-h-screen bg-[#FAF9FF] text-[#17152C]">
      <MarketingHeader />

      {/* Hero Section */}
      <section className="relative overflow-hidden bg-soft-aurora border-b border-[#E6DFFF]">
        <div className="bg-architectural-grid">
          <div className="mx-auto max-w-7xl px-4 py-20 sm:px-6 sm:py-28 lg:px-8">
            <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-12">
              <div className="lg:col-span-7 space-y-7">
                <Badge variant="lavender" dot>
                  Zyvera Digital • Zyvera OS Platform
                </Badge>

                <h1 className="font-[family-name:var(--font-manrope)] text-4xl font-extrabold tracking-tight text-[#17152C] sm:text-5xl lg:text-[3.35rem] lg:leading-[1.1]">
                  AI-Powered Software Development &amp; Engineering Delivery.
                </h1>

                <p className="max-w-2xl text-base sm:text-lg text-[#4C4866] leading-relaxed">
                  Zyvera Digital builds, maintains, and hardens modern software systems through{' '}
                  <span className="font-semibold text-[#17152C]">Zyvera OS</span> — an
                  autonomous ticket-driven engineering platform combining specialized AI workflows
                  with human architectural oversight.
                </p>

                <div className="flex flex-wrap items-center gap-3.5 pt-1">
                  <Link href="/register">
                    <Button
                      variant="primary"
                      size="lg"
                      rightIcon={<ArrowRight className="h-4 w-4" />}
                    >
                      Open Client Workspace
                    </Button>
                  </Link>
                  <Link href="/dashboard">
                    <Button variant="outline" size="lg">
                      Explore Zyvera OS Shell
                    </Button>
                  </Link>
                </div>

                <div className="flex flex-wrap items-center gap-6 pt-3 text-xs font-medium text-[#787392]">
                  <span className="inline-flex items-center gap-2">
                    <Terminal className="h-3.5 w-3.5 text-[#9670E8]" />
                    Ticket-Driven Engineering
                  </span>
                  <span className="inline-flex items-center gap-2">
                    <GitPullRequest className="h-3.5 w-3.5 text-[#9670E8]" />
                    Sandboxed PR Verification
                  </span>
                  <span className="inline-flex items-center gap-2">
                    <ShieldCheck className="h-3.5 w-3.5 text-[#9670E8]" />
                    Mandatory Approval Gates
                  </span>
                </div>
              </div>

              {/* Architectural Blueprint Card */}
              <div className="lg:col-span-5">
                <Card tone="aurora" className="p-6">
                  <div className="flex items-center justify-between border-b border-[#E6DFFF] pb-4">
                    <div>
                      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[#9670E8]">
                        Delivery Blueprint
                      </p>
                      <h2 className="mt-0.5 font-[family-name:var(--font-manrope)] text-lg font-bold text-[#17152C]">
                        Autonomous Ticket Lifecycle
                      </h2>
                    </div>
                    <Badge variant="neutral">8-Agent Model</Badge>
                  </div>

                  <div className="mt-4 space-y-2.5">
                    {WORKFLOW_STAGES.map((stage) => (
                      <div
                        key={stage.step}
                        className="flex items-start gap-3 rounded-xl border border-[#E6DFFF] bg-white/95 px-3.5 py-2.5"
                      >
                        <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[#EDE6FF] text-[11px] font-bold text-[#9670E8]">
                          {stage.step}
                        </span>
                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-[#17152C]">
                            {stage.name}
                          </p>
                          <p className="text-xs text-[#4C4866]">{stage.detail}</p>
                        </div>
                      </div>
                    ))}
                  </div>
                </Card>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Capabilities Section */}
      <section id="capabilities" className="mx-auto max-w-7xl px-4 py-20 sm:px-6 lg:px-8">
        <div className="max-w-2xl space-y-3">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#9670E8]">
            Engineering Services
          </p>
          <h2 className="font-[family-name:var(--font-manrope)] text-3xl font-bold tracking-tight text-[#17152C]">
            Built for reliable software delivery, maintenance, and scale.
          </h2>
          <p className="text-sm sm:text-base text-[#4C4866] leading-relaxed">
            From greenfield web platforms to ongoing issue triage and automated verification,
            Zyvera Digital structures every engagement around transparent engineering artifacts.
          </p>
        </div>

        <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
          {CAPABILITIES.map((item) => {
            const Icon = item.icon;
            return (
              <Card key={item.title} className="flex flex-col justify-between">
                <CardHeader>
                  <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8] border border-[#C7AEFF]/50">
                    <Icon className="h-5 w-5" />
                  </div>
                  <CardTitle>{item.title}</CardTitle>
                  <CardDescription>{item.description}</CardDescription>
                </CardHeader>
                <CardContent className="pt-2">
                  <div className="h-px w-full bg-[#EDE6FF]" />
                  <p className="mt-3 text-xs font-medium text-[#787392]">
                    Governed via Zyvera OS Portal
                  </p>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </section>

      {/* Architecture & Security Section */}
      <section
        id="workflow"
        className="border-t border-[#E6DFFF] bg-white/75"
      >
        <div
          id="architecture"
          className="mx-auto max-w-7xl px-4 py-20 sm:px-6 lg:px-8"
        >
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="max-w-2xl space-y-2.5">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#9670E8]">
                System Architecture
              </p>
              <h2 className="font-[family-name:var(--font-manrope)] text-3xl font-bold tracking-tight text-[#17152C]">
                Enterprise isolation from database to interface.
              </h2>
            </div>
            <Link href="/login">
              <Button variant="secondary" size="md">
                Client &amp; Staff Sign In
              </Button>
            </Link>
          </div>

          <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
            {ARCHITECTURE_PILLARS.map((pillar) => {
              const Icon = pillar.icon;
              return (
                <Card key={pillar.title} tone="subtle">
                  <CardHeader>
                    <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-white border border-[#C7AEFF]/60 text-[#9670E8]">
                      <Icon className="h-4 w-4" />
                    </div>
                    <CardTitle>{pillar.title}</CardTitle>
                    <CardDescription>{pillar.description}</CardDescription>
                  </CardHeader>
                </Card>
              );
            })}
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-[#E6DFFF] bg-[#FAF9FF]">
        <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 px-4 py-10 sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <BrandLogo href="/" productLabel="ZYVERA OS" />
          <div className="flex flex-wrap items-center gap-6 text-xs text-[#4C4866]">
            <Link href="/login" className="hover:text-[#17152C]">
              Sign In
            </Link>
            <Link href="/register" className="hover:text-[#17152C]">
              Register Organization
            </Link>
            <Link href="/dashboard" className="hover:text-[#17152C]">
              Dashboard
            </Link>
            <span className="text-[#787392]">
              &copy; {new Date().getFullYear()} Zyvera Digital
            </span>
          </div>
        </div>
      </footer>
    </div>
  );
}
