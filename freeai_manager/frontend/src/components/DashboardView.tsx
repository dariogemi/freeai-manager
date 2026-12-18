import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Clock, Cpu, KeyRound, RefreshCw, Zap } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { DashboardData, Lang } from '../types';

export function DashboardView({ lang }: { lang: Lang }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      setData(await api.getDashboard());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const id = setInterval(load, 15000);
    return () => clearInterval(id);
  }, []);

  if (loading && !data) {
    return <div className="p-8 text-slate-400">Loading dashboard...</div>;
  }
  if (error && !data) {
    return <div className="p-8 text-rose-400">{error}</div>;
  }
  if (!data) return null;

  const cards = [
    { label: t(lang, 'activeKeys'), value: data.keys.active, sub: `${data.keys.healthy} ${t(lang, 'healthy')}`, icon: KeyRound, color: 'text-indigo-400' },
    { label: t(lang, 'cooldown'), value: data.keys.cooldown, sub: `${data.keys.errors} ${t(lang, 'errors')}`, icon: Clock, color: 'text-amber-400' },
    { label: t(lang, 'requests24h'), value: data.traffic_24h.requests, sub: `${data.traffic_24h.ok} ok / ${data.traffic_24h.errors} err`, icon: Activity, color: 'text-emerald-400' },
    { label: t(lang, 'avgLatency'), value: `${Math.round(data.traffic_24h.avg_latency_ms)} ms`, sub: `${data.models_enabled} ${t(lang, 'enabledModels')}`, icon: Zap, color: 'text-cyan-400' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">{t(lang, 'dashboard')}</h1>
          <p className="text-sm text-slate-400">
            FreeAI Manager v{data.version} · Catalog v{data.catalog_version} · Probe queue: {data.probe_queue}
          </p>
        </div>
        <button
          onClick={load}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          {t(lang, 'refresh')}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <div key={c.label} className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
              <div className="flex items-center justify-between">
                <span className="text-sm text-slate-400">{c.label}</span>
                <Icon className={`h-5 w-5 ${c.color}`} />
              </div>
              <div className="mt-2 text-3xl font-bold text-white">{c.value}</div>
              <div className="mt-1 text-xs text-slate-400">{c.sub}</div>
            </div>
          );
        })}
      </div>

      {data.provider_breakdown.length > 0 && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <h2 className="mb-3 flex items-center gap-2 text-base font-semibold text-white">
            <Cpu className="h-4 w-4 text-indigo-400" />
            Provider Health
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {data.provider_breakdown.map((p) => (
              <div key={p.provider_id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-4 py-3">
                <div>
                  <div className="font-medium text-slate-100">{p.provider_name}</div>
                  <div className="text-xs text-slate-400">
                    {p.healthy}/{p.total} healthy · {Math.round(p.avg_latency_ms)} ms
                  </div>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  {p.cooldown > 0 && (
                    <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-amber-300">{p.cooldown} cd</span>
                  )}
                  {p.errors > 0 && (
                    <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-rose-300">{p.errors} err</span>
                  )}
                  {p.healthy > 0 && (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <h2 className="mb-3 text-base font-semibold text-white">{t(lang, 'recentActivity')}</h2>
        {data.recent_logs.length === 0 ? (
          <div className="flex items-center gap-2 rounded-lg border border-dashed border-slate-700 p-6 text-sm text-slate-400">
            <AlertTriangle className="h-4 w-4 text-amber-400" />
            {t(lang, 'noLogsYet')}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Time</th>
                  <th className="px-3 py-2">Requested</th>
                  <th className="px-3 py-2">Resolved</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Latency</th>
                  <th className="px-3 py-2">Tokens</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {data.recent_logs.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2 text-xs text-slate-400">
                      {new Date(log.created_at * 1000).toLocaleTimeString()}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-indigo-300">{log.requested_model}</td>
                    <td className="px-3 py-2 text-xs text-slate-200">
                      {log.resolved_provider ? `${log.resolved_provider} / ${log.resolved_model}` : '-'}
                      {log.failover_attempts > 1 && (
                        <span className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                          {log.failover_attempts} tries
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-xs ${
                          log.status_code === 200
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-rose-500/15 text-rose-300'
                        }`}
                      >
                        {log.status_code}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-300">{Math.round(log.latency_ms)} ms</td>
                    <td className="px-3 py-2 text-xs text-slate-400">{log.tokens_in + log.tokens_out}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
