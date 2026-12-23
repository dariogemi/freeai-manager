import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Eye,
  Filter,
  FlaskConical,
  Layers,
  Lock,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Wrench,
  X,
  Zap,
} from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { Lang, ModelRow, Pool, PoolCandidate } from '../types';

function fmtTokens(ctx: number): string {
  if (!ctx || ctx <= 0) return '-';
  if (ctx >= 1_000_000) return `${(ctx / 1_000_000).toFixed(ctx % 1_000_000 === 0 ? 0 : 1)}M`;
  if (ctx >= 1_000) return `${Math.round(ctx / 1_000)}K`;
  return String(ctx);
}

function healthBadge(status: string): string {
  if (status === 'verified') return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  if (status === 'quarantined') return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
  if (status === 'degraded') return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  return 'bg-slate-700/40 text-slate-300 border-slate-700';
}

function scoreColor(score: number): string {
  if (score >= 75) return 'text-emerald-300';
  if (score >= 55) return 'text-cyan-300';
  if (score >= 35) return 'text-amber-300';
  return 'text-rose-300';
}

export function PoolsModelsView({ lang }: { lang: Lang }) {
  const [pools, setPools] = useState<Pool[]>([]);
  const [models, setModels] = useState<ModelRow[]>([]);
  const [search, setSearch] = useState('');
  const [filterProvider, setFilterProvider] = useState('');
  const [filterHealth, setFilterHealth] = useState('');
  const [filterMinCtx, setFilterMinCtx] = useState(0);
  const [filterVision, setFilterVision] = useState(false);
  const [filterTools, setFilterTools] = useState(false);
  const [filterFree, setFilterFree] = useState(false);

  const [discovering, setDiscovering] = useState(false);
  const [syncingFreeLLM, setSyncingFreeLLM] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [msg, setMsg] = useState('');
  const [newSlug, setNewSlug] = useState('');
  const [newName, setNewName] = useState('');

  // Pool Set Builder modal state
  const [editingPool, setEditingPool] = useState<Pool | null>(null);
  const [candidates, setCandidates] = useState<PoolCandidate[]>([]);
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [savingPool, setSavingPool] = useState(false);

  const load = async () => {
    const [p, m] = await Promise.all([api.listPools(), api.listModels()]);
    setPools(p);
    setModels(m);
  };

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

  const openPoolModal = async (pool: Pool) => {
    setEditingPool({ ...pool });
    setLoadingCandidates(true);
    try {
      const res = await api.getPoolCandidates(pool.id, 100);
      setCandidates(res.candidates);
    } catch {
      setCandidates([]);
    } finally {
      setLoadingCandidates(false);
    }
  };

  const refreshCandidates = async (poolId: number) => {
    setLoadingCandidates(true);
    try {
      const res = await api.getPoolCandidates(poolId, 100);
      setCandidates(res.candidates);
    } finally {
      setLoadingCandidates(false);
    }
  };

  const handleSavePool = async () => {
    if (!editingPool) return;
    setSavingPool(true);
    try {
      const updated = await api.updatePool(editingPool.id, {
        name: editingPool.name,
        description: editingPool.description,
        strategy: editingPool.strategy,
        require_vision: editingPool.require_vision,
        require_tools: editingPool.require_tools,
        require_json: editingPool.require_json,
        free_only: editingPool.free_only,
        min_context_tokens: editingPool.min_context_tokens,
        max_latency_ms: editingPool.max_latency_ms,
        only_verified: editingPool.only_verified,
        min_success_rate: editingPool.min_success_rate,
        allowed_providers: editingPool.allowed_providers,
        excluded_providers: editingPool.excluded_providers,
        preferred_models: editingPool.preferred_models,
        strict_models: editingPool.strict_models,
        smart_prompt_routing: editingPool.smart_prompt_routing,
        web_search_mode: editingPool.web_search_mode,
      });
      setEditingPool(updated);
      await load();
      await refreshCandidates(updated.id);
      setMsg(`Saved model set rules for ${updated.slug}.`);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setSavingPool(false);
    }
  };

  const handleAutoSelect = async (poolId: number, inModal = false) => {
    try {
      const res = await api.autoSelectPool(poolId, { max_models: 6, max_per_provider: 2, lock_strict: false });
      setMsg(`Auto-selected ${res.count} top diverse models for pool #${poolId}.`);
      await load();
      if (inModal && res.pool) {
        setEditingPool(res.pool);
        await refreshCandidates(poolId);
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDiscover = async () => {
    setDiscovering(true);
    setMsg('');
    try {
      const res = await api.discoverModels();
      setMsg(`Discovered/updated ${res.total_discovered} live models across ${res.results.length} providers.`);
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setDiscovering(false);
    }
  };

  const handleSyncFreeLLMAPI = async () => {
    setSyncingFreeLLM(true);
    setMsg('');
    try {
      const res = await api.syncFreeLLMAPIModels({ include_profiles: true });
      const warnText = res.warnings?.length ? ` · Warnings: ${res.warnings.join('; ')}` : '';
      setMsg(
        `FreeLLMAPI sync (${res.source_url}): ${res.imported} imported, ${res.updated} updated across ${res.providers_matched.length} providers · ${res.created_pools} pools created · ${res.skipped_china_gated} china-gated skipped.${warnText}`,
      );
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncingFreeLLM(false);
    }
  };

  const handleVerify = async () => {
    setVerifying(true);
    setMsg('');
    try {
      const res = await api.verifyModelsBatch(12);
      setMsg(
        `Live verify finished: tested ${res.tested} · ${res.verified} verified · ${res.quarantined} quarantined/degraded · ${res.key_errors} key errors.`,
      );
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setVerifying(false);
    }
  };

  const handleCreatePool = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSlug.trim() || !newName.trim()) return;
    try {
      await api.createPool({ slug: newSlug.trim(), name: newName.trim(), strategy: 'balanced' });
      setNewSlug('');
      setNewName('');
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const togglePreferred = (fullId: string) => {
    if (!editingPool) return;
    const exists = editingPool.preferred_models.includes(fullId);
    setEditingPool({
      ...editingPool,
      preferred_models: exists
        ? editingPool.preferred_models.filter((m) => m !== fullId)
        : [...editingPool.preferred_models, fullId],
    });
  };

  const cycleProviderFilter = (pid: string) => {
    if (!editingPool) return;
    const inAllowed = editingPool.allowed_providers.includes(pid);
    const inExcluded = editingPool.excluded_providers.includes(pid);
    if (!inAllowed && !inExcluded) {
      setEditingPool({ ...editingPool, allowed_providers: [...editingPool.allowed_providers, pid] });
    } else if (inAllowed) {
      setEditingPool({
        ...editingPool,
        allowed_providers: editingPool.allowed_providers.filter((x) => x !== pid),
        excluded_providers: [...editingPool.excluded_providers, pid],
      });
    } else {
      setEditingPool({
        ...editingPool,
        excluded_providers: editingPool.excluded_providers.filter((x) => x !== pid),
      });
    }
  };

  const uniqueProviders = Array.from(new Set(models.map((m) => m.provider_id))).sort();

  const filteredModels = models.filter((m) => {
    if (filterProvider && m.provider_id !== filterProvider) return false;
    if (filterHealth && m.health_status !== filterHealth) return false;
    if (filterMinCtx > 0 && (m.context_window || 0) < filterMinCtx) return false;
    if (filterVision && !m.supports_vision) return false;
    if (filterTools && !m.supports_tools) return false;
    if (filterFree && !m.is_free) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return m.model_id.toLowerCase().includes(q) || m.provider_id.toLowerCase().includes(q) || m.display_name.toLowerCase().includes(q);
  });

  const verifiedCount = models.filter((m) => m.health_status === 'verified').length;
  const quarantinedCount = models.filter((m) => m.health_status === 'quarantined').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">{t(lang, 'pools')}</h1>
          <p className="text-xs text-slate-400">
            {models.length} models · <span className="text-emerald-400">{verifiedCount} verified</span> ·{' '}
            <span className="text-rose-400">{quarantinedCount} quarantined</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={handleSyncFreeLLMAPI}
            disabled={syncingFreeLLM}
            className="inline-flex items-center gap-2 rounded-lg bg-violet-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
          >
            <Zap className={`h-4 w-4 ${syncingFreeLLM ? 'animate-pulse' : ''}`} />
            {t(lang, 'syncFreeLLMAPIModels')}
          </button>
          <button
            onClick={handleVerify}
            disabled={verifying}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <FlaskConical className={`h-4 w-4 ${verifying ? 'animate-pulse' : ''}`} />
            {t(lang, 'verifyModels')}
          </button>
          <button
            onClick={handleDiscover}
            disabled={discovering}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${discovering ? 'animate-spin' : ''}`} />
            {t(lang, 'discoverModels')}
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {pools.map((pool) => (
          <div key={pool.id} className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5">
            <div>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="flex items-center gap-2 font-semibold text-white">
                    <Layers className="h-4 w-4 text-indigo-400" />
                    {pool.name}
                  </h3>
                  <code className="text-xs text-indigo-300">{pool.slug}</code>
                </div>
                {!pool.is_system && (
                  <button
                    onClick={async () => {
                      await api.deletePool(pool.id);
                      await load();
                    }}
                    className="text-slate-500 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
              <p className="mt-2 text-xs text-slate-400">{pool.description || 'Custom routing pool'}</p>

              <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-cyan-300">{pool.strategy}</span>
                {pool.smart_prompt_routing && <span className="rounded bg-fuchsia-500/15 px-1.5 py-0.5 text-fuchsia-300">Smart Prompt</span>}
                {pool.web_search_mode !== 'off' && <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">Web:{pool.web_search_mode}</span>}
                {pool.require_vision && <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 text-cyan-300">Vision</span>}
                {pool.require_tools && <span className="rounded bg-violet-500/15 px-1.5 py-0.5 text-violet-300">Tools</span>}
                {pool.require_json && <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 text-indigo-300">JSON</span>}
                {pool.free_only && <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">Free</span>}
                {pool.only_verified && <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-emerald-200">Verified</span>}
                {pool.min_context_tokens > 0 && (
                  <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">{fmtTokens(pool.min_context_tokens)}+</span>
                )}
                {pool.max_latency_ms > 0 && (
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">&lt;{pool.max_latency_ms / 1000}s</span>
                )}
                {pool.preferred_models.length > 0 && (
                  <span className="inline-flex items-center gap-1 rounded bg-indigo-500/20 px-1.5 py-0.5 text-indigo-200">
                    {pool.strict_models && <Lock className="h-3 w-3" />}
                    {pool.preferred_models.length} pinned
                  </span>
                )}
              </div>
            </div>

            <div className="mt-4 flex gap-2 border-t border-slate-800 pt-3">
              <button
                onClick={() => openPoolModal(pool)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-600"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                {t(lang, 'configureSet')}
              </button>
              <button
                onClick={() => handleAutoSelect(pool.id)}
                className="inline-flex items-center justify-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1.5 text-xs text-emerald-300 hover:bg-emerald-500/20"
                title={t(lang, 'autoSelectBest')}
              >
                <Sparkles className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ))}

        <form onSubmit={handleCreatePool} className="flex flex-col justify-between rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-5">
          <div className="space-y-3">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Plus className="h-4 w-4 text-indigo-400" />
              {t(lang, 'newPool')}
            </h3>
            <input
              value={newSlug}
              onChange={(e) => setNewSlug(e.target.value)}
              placeholder="slug (e.g. fast_free_128k)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Display Name"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
          </div>
          <button type="submit" className="mt-3 rounded-lg bg-slate-800 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-600">
            Create Pool
          </button>
        </form>
      </div>

      {/* Models Explorer with Smart Filters */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Filter className="h-4 w-4 text-cyan-400" />
            Models ({filteredModels.length})
          </h2>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search model..."
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
            />
            <select
              value={filterProvider}
              onChange={(e) => setFilterProvider(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
            >
              <option value="">All Providers</option>
              {uniqueProviders.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
            <select
              value={filterHealth}
              onChange={(e) => setFilterHealth(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
            >
              <option value="">All Health</option>
              <option value="verified">Verified</option>
              <option value="unknown">Unknown</option>
              <option value="degraded">Degraded</option>
              <option value="quarantined">Quarantined</option>
            </select>
            <select
              value={filterMinCtx}
              onChange={(e) => setFilterMinCtx(Number(e.target.value))}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-white"
            >
              <option value={0}>Any Tokens</option>
              <option value={32000}>32K+</option>
              <option value={64000}>64K+</option>
              <option value={128000}>128K+</option>
              <option value={500000}>500K+</option>
              <option value={1000000}>1M+</option>
            </select>
            <label className="inline-flex cursor-pointer items-center gap-1 rounded bg-slate-800 px-2 py-1">
              <input type="checkbox" checked={filterVision} onChange={(e) => setFilterVision(e.target.checked)} /> Vision
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1 rounded bg-slate-800 px-2 py-1">
              <input type="checkbox" checked={filterTools} onChange={(e) => setFilterTools(e.target.checked)} /> Tools
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1 rounded bg-slate-800 px-2 py-1">
              <input type="checkbox" checked={filterFree} onChange={(e) => setFilterFree(e.target.checked)} /> Free
            </label>
          </div>
        </div>

        <div className="max-h-[460px] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 border-b border-slate-800 bg-slate-900 uppercase text-slate-400">
              <tr>
                <th className="px-2 py-2">On</th>
                <th className="px-2 py-2">Provider</th>
                <th className="px-2 py-2">Model ID</th>
                <th className="px-2 py-2">Context</th>
                <th className="px-2 py-2">Speed</th>
                <th className="px-2 py-2">Score</th>
                <th className="px-2 py-2">Health</th>
                <th className="px-2 py-2">Caps</th>
                <th className="px-2 py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filteredModels.map((m) => (
                <tr key={m.id} className="hover:bg-slate-800/30">
                  <td className="px-2 py-2">
                    <input
                      type="checkbox"
                      checked={m.enabled}
                      onChange={async (e) => {
                        await api.updateModel(m.id, { enabled: e.target.checked });
                        await load();
                      }}
                    />
                  </td>
                  <td className="px-2 py-2 text-slate-300">{m.provider_id}</td>
                  <td className="px-2 py-2 font-mono text-indigo-300">{m.model_id}</td>
                  <td className="px-2 py-2 text-slate-300">{fmtTokens(m.context_window)}</td>
                  <td className="px-2 py-2 text-slate-300">{m.avg_latency_ms > 0 ? `${Math.round(m.avg_latency_ms)} ms` : '-'}</td>
                  <td className={`px-2 py-2 font-semibold ${scoreColor(m.feasibility_score)}`}>{Math.round(m.feasibility_score)}</td>
                  <td className="px-2 py-2">
                    <span
                      title={m.last_error || undefined}
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] ${healthBadge(m.health_status)}`}
                    >
                      {m.health_status === 'verified' && <CheckCircle2 className="h-3 w-3" />}
                      {m.health_status === 'quarantined' && <ShieldAlert className="h-3 w-3" />}
                      {m.health_status}
                    </span>
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex gap-1">
                      {m.supports_vision && (
                        <span className="inline-flex items-center gap-0.5 rounded bg-cyan-500/15 px-1.5 py-0.5 text-[10px] text-cyan-300">
                          <Eye className="h-3 w-3" /> V
                        </span>
                      )}
                      {m.supports_tools && (
                        <span className="inline-flex items-center gap-0.5 rounded bg-violet-500/15 px-1.5 py-0.5 text-[10px] text-violet-300">
                          <Wrench className="h-3 w-3" /> T
                        </span>
                      )}
                      {m.is_free && <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">free</span>}
                    </div>
                  </td>
                  <td className="px-2 py-2 text-right">
                    {(m.health_status === 'quarantined' || m.health_status === 'degraded') && (
                      <button
                        onClick={async () => {
                          await api.updateModel(m.id, { reset_health: true });
                          await load();
                        }}
                        title={t(lang, 'unquarantine')}
                        className="inline-flex items-center gap-1 rounded border border-amber-500/40 px-2 py-0.5 text-[10px] text-amber-300 hover:bg-amber-500/10"
                      >
                        <RotateCcw className="h-3 w-3" /> Reset
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Pool Set Builder Modal */}
      {editingPool && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <h3 className="text-lg font-semibold text-white">
                  {t(lang, 'configureSet')}: {editingPool.name}
                </h3>
                <code className="text-xs text-indigo-300">{editingPool.slug}</code>
              </div>
              <button onClick={() => setEditingPool(null)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-6 text-xs">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-slate-400">Strategy</label>
                  <select
                    value={editingPool.strategy}
                    onChange={(e) => setEditingPool({ ...editingPool, strategy: e.target.value as Pool['strategy'] })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  >
                    <option value="balanced">balanced</option>
                    <option value="fastest">fastest</option>
                    <option value="smartest">smartest</option>
                    <option value="most_reliable">most_reliable</option>
                    <option value="round_robin">round_robin</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">{t(lang, 'minTokens')}</label>
                  <div className="flex flex-wrap gap-1">
                    {[
                      [0, 'Any'],
                      [32000, '32K+'],
                      [64000, '64K+'],
                      [128000, '128K+'],
                      [500000, '500K+'],
                      [1000000, '1M+'],
                    ].map(([val, lbl]) => (
                      <button
                        key={lbl}
                        type="button"
                        onClick={() => setEditingPool({ ...editingPool, min_context_tokens: Number(val) })}
                        className={`rounded px-2 py-1 ${
                          editingPool.min_context_tokens === val ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">{t(lang, 'maxLatency')}</label>
                  <div className="flex flex-wrap gap-1">
                    {[
                      [0, 'Any'],
                      [1500, '<1.5s'],
                      [3000, '<3s'],
                      [5000, '<5s'],
                    ].map(([val, lbl]) => (
                      <button
                        key={lbl}
                        type="button"
                        onClick={() => setEditingPool({ ...editingPool, max_latency_ms: Number(val) })}
                        className={`rounded px-2 py-1 ${
                          editingPool.max_latency_ms === val ? 'bg-cyan-600 text-white' : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                {([
                  ['require_vision', 'Vision'],
                  ['require_tools', 'Tools'],
                  ['require_json', 'JSON'],
                  ['free_only', 'Free Only'],
                  ['only_verified', t(lang, 'verifiedOnly')],
                  ['strict_models', t(lang, 'lockStrictSet')],
                  ['smart_prompt_routing', t(lang, 'smartPromptRouting')],
                ] as const).map(([field, label]) => (
                  <label key={field} className="inline-flex cursor-pointer items-center gap-1.5 text-slate-200">
                    <input
                      type="checkbox"
                      checked={Boolean(editingPool[field])}
                      onChange={(e) => setEditingPool({ ...editingPool, [field]: e.target.checked })}
                    />
                    {label}
                  </label>
                ))}
                <div className="flex items-center gap-2">
                  <span className="text-slate-400">{t(lang, 'webSearch')}:</span>
                  <select
                    value={editingPool.web_search_mode}
                    onChange={(e) => setEditingPool({ ...editingPool, web_search_mode: e.target.value as Pool['web_search_mode'] })}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white"
                  >
                    <option value="off">off</option>
                    <option value="auto">auto</option>
                    <option value="always">always</option>
                  </select>
                </div>
                <div className="ml-auto flex items-center gap-2">
                  <span className="text-slate-400">Min Success:</span>
                  <select
                    value={editingPool.min_success_rate}
                    onChange={(e) => setEditingPool({ ...editingPool, min_success_rate: Number(e.target.value) })}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white"
                  >
                    <option value={0}>Any</option>
                    <option value={0.7}>70%+</option>
                    <option value={0.9}>90%+</option>
                  </select>
                </div>
              </div>

              <div>
                <div className="mb-1.5 text-slate-400">
                  Provider Filter <span className="text-slate-500">(click to cycle: neutral → include → exclude)</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {uniqueProviders.map((pid) => {
                    const inc = editingPool.allowed_providers.includes(pid);
                    const exc = editingPool.excluded_providers.includes(pid);
                    return (
                      <button
                        key={pid}
                        type="button"
                        onClick={() => cycleProviderFilter(pid)}
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] ${
                          inc
                            ? 'border-emerald-500/40 bg-emerald-500/20 text-emerald-200'
                            : exc
                            ? 'border-rose-500/40 bg-rose-500/20 text-rose-200 line-through'
                            : 'border-slate-700 bg-slate-800 text-slate-300'
                        }`}
                      >
                        {pid}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="font-semibold text-white">
                    Live Matching Model Set ({loadingCandidates ? '...' : candidates.length})
                    <span className="ml-2 font-normal text-slate-400">
                      ({editingPool.preferred_models.length} pinned)
                    </span>
                  </h4>
                  <button
                    type="button"
                    onClick={() => handleAutoSelect(editingPool.id, true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600/20 px-3 py-1.5 text-emerald-300 hover:bg-emerald-600/30"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {t(lang, 'autoSelectBest')}
                  </button>
                </div>

                <div className="max-h-60 overflow-auto rounded-lg border border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 border-b border-slate-800 bg-slate-950 text-slate-400">
                      <tr>
                        <th className="px-2 py-2">Pin</th>
                        <th className="px-2 py-2">Model</th>
                        <th className="px-2 py-2">Context</th>
                        <th className="px-2 py-2">Latency</th>
                        <th className="px-2 py-2">Score</th>
                        <th className="px-2 py-2">Health</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {candidates.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-3 py-4 text-center text-slate-500">
                            No matching models for current filters. Try saving filters or relaxing constraints.
                          </td>
                        </tr>
                      ) : (
                        candidates.map((c) => {
                          const pinned = editingPool.preferred_models.includes(c.full_id);
                          return (
                            <tr key={c.full_id} className="hover:bg-slate-800/30">
                              <td className="px-2 py-1.5">
                                <input type="checkbox" checked={pinned} onChange={() => togglePreferred(c.full_id)} />
                              </td>
                              <td className="px-2 py-1.5 font-mono text-indigo-300">{c.full_id}</td>
                              <td className="px-2 py-1.5 text-slate-300">{fmtTokens(c.context_window)}</td>
                              <td className="px-2 py-1.5 text-slate-300">{c.latency_ms > 0 ? `${Math.round(c.latency_ms)} ms` : '-'}</td>
                              <td className={`px-2 py-1.5 font-semibold ${scoreColor(c.feasibility_score)}`}>
                                {Math.round(c.feasibility_score)}
                              </td>
                              <td className="px-2 py-1.5">
                                <span className={`rounded-full border px-2 py-0.5 text-[10px] ${healthBadge(c.health_status)}`}>
                                  {c.health_status}
                                </span>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-800 px-6 py-3">
              <button
                type="button"
                onClick={() => setEditingPool(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
              >
                {t(lang, 'cancel')}
              </button>
              <button
                type="button"
                onClick={handleSavePool}
                disabled={savingPool}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {savingPool ? 'Saving...' : t(lang, 'save')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
