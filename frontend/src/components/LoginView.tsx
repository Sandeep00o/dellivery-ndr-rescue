import { useState } from 'react';
import { Lock, PackageCheck, ShieldAlert } from 'lucide-react';
import { verifyOperator } from '../api/opsClient';
import type { OperatorCredentials } from '../types/ops';

interface Props {
  onAuthenticated: (creds: OperatorCredentials) => void;
}

export function LoginView({ onAuthenticated }: Props) {
  const [operatorId, setOperatorId] = useState('Fatima');
  const [token, setToken] = useState('');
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
    <div className="min-h-screen grid lg:grid-cols-12 bg-slate-50">
      <div className="hidden lg:flex lg:col-span-5 flex-col justify-between bg-slate-900 p-10 text-slate-100">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500 text-white">
            <PackageCheck className="h-5 w-5" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-white">Dellivery NDR Rescue</p>
            <p className="text-xs text-slate-400">Gurugram Operations Console</p>
          </div>
        </div>

        <div className="space-y-4">
          <h1 className="text-3xl font-semibold tracking-tight text-white leading-tight">
            Recover failed COD deliveries with full TMS auditability.
          </h1>
          <p className="text-sm text-slate-400 leading-relaxed max-w-md">
            Monitor live multilingual conversations across English, Hindi, Hinglish, and Tamil,
            intervene seamlessly with human takeover, and track idempotent TMS write-backs in one
            workspace.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs text-slate-400 border-t border-slate-800 pt-5">
          <Lock className="h-3.5 w-3.5 text-slate-500" />
          <span>PII-masked console · Bearer token enforced by FastAPI backend</span>
        </div>
      </div>

      <div className="lg:col-span-7 flex items-center justify-center p-6">
        <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="mb-6">
            <div className="flex lg:hidden items-center gap-2.5 mb-5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
                <PackageCheck className="h-4 w-4" />
              </div>
              <span className="text-sm font-semibold text-slate-900">Dellivery NDR Rescue</span>
            </div>
            <h2 className="text-xl font-semibold text-slate-900">Operator Sign In</h2>
            <p className="mt-1 text-sm text-slate-500">
              Authenticate with the backend <code className="rounded bg-slate-100 px-1 py-0.5 text-xs">OPS_API_TOKEN</code>.
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="operator-id" className="block text-xs font-medium text-slate-700 mb-1.5">
                Operator Name / ID
              </label>
              <input
                id="operator-id"
                type="text"
                value={operatorId}
                onChange={(e) => setOperatorId(e.target.value)}
                placeholder="e.g. Fatima"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                autoComplete="username"
              />
            </div>

            <div>
              <label htmlFor="operator-token" className="block text-xs font-medium text-slate-700 mb-1.5">
                Operator Access Token
              </label>
              <input
                id="operator-token"
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste OPS_API_TOKEN"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                autoComplete="current-password"
              />
            </div>

            {error && (
              <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">
                <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? 'Verifying…' : 'Open Operations Console'}
            </button>
          </form>

          <p className="mt-5 text-[11px] text-slate-400 leading-relaxed">
            Credentials are stored strictly in this tab&apos;s <code className="font-mono">sessionStorage</code> and
            never hardcoded in the frontend bundle.
          </p>
        </div>
      </div>
    </div>
  );
}
