import { useState } from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Lock,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { verifyOperator } from '../api/opsClient';
import type { OperatorCredentials } from '../types/ops';
import { BrandMark } from './BrandMark';

interface Props {
  onAuthenticated: (creds: OperatorCredentials) => void;
}

export function LoginView({ onAuthenticated }: Props) {
  const [operatorId, setOperatorId] = useState('Fatima');
  const [token, setToken] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const trimmedId = operatorId.trim();
    const trimmedToken = token.trim();
    if (!trimmedId || !trimmedToken) {
      setError('Enter both your operator name and access token.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await verifyOperator({ operatorId: trimmedId, token: trimmedToken });
      onAuthenticated({ operatorId: res.operator_id, token: trimmedToken });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authorization failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen grid lg:grid-cols-12 bg-[#f6f7f9]">
      {/* Left Enterprise Brand Panel */}
      <aside className="hidden lg:flex lg:col-span-5 flex-col justify-between bg-[#0b1120] sidebar-grid p-11 text-slate-100 border-r border-slate-800/80">
        <div className="flex items-center gap-3">
          <BrandMark size="lg" inverted />
          <div>
            <p className="text-[15px] font-semibold tracking-tight text-white">Dellivery</p>
            <p className="text-xs text-slate-400">NDR Rescue Operations Console</p>
          </div>
        </div>

        <div className="space-y-7 max-w-md">
          <div className="space-y-3.5">
            <span className="inline-flex items-center gap-1.5 rounded-md bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-300 ring-1 ring-inset ring-indigo-400/25">
              <ShieldCheck className="h-3.5 w-3.5" /> Enterprise Recovery Desk
            </span>
            <h1 className="text-[32px] font-semibold tracking-tight text-white leading-[1.18]">
              Recover failed COD deliveries with complete TMS auditability.
            </h1>
            <p className="text-sm text-slate-400 leading-relaxed">
              Supervise live multilingual conversations across English, Hindi, Hinglish, and Tamil,
              step in seamlessly with exclusive human takeover, and verify every idempotent TMS
              write-back in real time.
            </p>
          </div>

          <ul className="space-y-2.5 text-xs text-slate-300">
            {[
              'Real-time PostgreSQL metrics & outcome distribution',
              'Exclusive human takeover with automatic AI & reminder pause',
              'PII-masked transcript view & irreversible STOP compliance latch',
            ].map((item) => (
              <li key={item} className="flex items-center gap-2.5">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="flex items-center justify-between gap-3 text-[11px] text-slate-400 border-t border-slate-800 pt-5">
          <span className="inline-flex items-center gap-2">
            <Lock className="h-3.5 w-3.5 text-slate-500" />
            Protected by FastAPI bearer token verification
          </span>
          <span className="font-mono text-slate-500">v1.0</span>
        </div>
      </aside>

      {/* Right Sign-In Form */}
      <main className="lg:col-span-7 flex items-center justify-center p-6 sm:p-10">
        <div className="w-full max-w-[420px]">
          <div className="flex lg:hidden items-center gap-2.5 mb-7">
            <BrandMark size="md" />
            <div>
              <p className="text-sm font-semibold text-slate-900">Dellivery NDR Rescue</p>
              <p className="text-[11px] text-slate-500">Operations Console</p>
            </div>
          </div>

          <div className="surface-card rounded-xl p-8">
            <div className="mb-6">
              <h2 className="text-xl font-semibold tracking-tight text-slate-900">
                Operator Sign In
              </h2>
              <p className="mt-1.5 text-sm text-slate-500">
                Enter your operator identity and backend{' '}
                <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-700">
                  OPS_API_TOKEN
                </code>{' '}
                to open the desk.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label
                  htmlFor="operator-id"
                  className="block text-xs font-medium text-slate-700 mb-1.5"
                >
                  Operator Name / ID
                </label>
                <input
                  id="operator-id"
                  type="text"
                  value={operatorId}
                  onChange={(e) => setOperatorId(e.target.value)}
                  placeholder="e.g. Fatima"
                  autoComplete="username"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
                />
              </div>

              <div>
                <label
                  htmlFor="operator-token"
                  className="block text-xs font-medium text-slate-700 mb-1.5"
                >
                  Operator Access Token
                </label>
                <div className="relative">
                  <input
                    id="operator-token"
                    type={showToken ? 'text' : 'password'}
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    placeholder="Paste OPS_API_TOKEN"
                    autoComplete="current-password"
                    className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pl-3.5 pr-10 text-sm text-slate-900 placeholder-slate-400 transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
                  />
                  <button
                    type="button"
                    onClick={() => setShowToken((prev) => !prev)}
                    aria-label={showToken ? 'Hide access token' : 'Show access token'}
                    title={showToken ? 'Hide token' : 'Show token'}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                  >
                    {showToken ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              {error && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700"
                >
                  <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-[#0b1120] px-4 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {submitting ? 'Verifying credentials…' : 'Open Operations Console'}
                {!submitting && <ArrowRight className="h-4 w-4" />}
              </button>
            </form>

            <p className="mt-5 border-t border-slate-100 pt-4 text-[11px] text-slate-400 leading-relaxed">
              Credentials stay strictly in this tab&apos;s{' '}
              <code className="font-mono text-slate-500">sessionStorage</code> and are never
              embedded in the production bundle.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
