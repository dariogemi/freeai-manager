import React, { useEffect, useState } from 'react';
import { Eye, Layers, Plus, RefreshCw, Sparkles, Trash2, Wrench } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { Lang, ModelRow, Pool } from '../types';

export function PoolsModelsView({ lang }: { lang: Lang }) {
  const [pools, setPools] = useState<Pool[]>([]);
  const [models, setModels] = useState<ModelRow[]>([]);
  const [search, setSearch] = useState('');
  const [discovering, setDiscovering] = useState(false);
  const [msg, setMsg] = useState('');
  const [newSlug, setNewSlug] = useState('');
  const [newName, setNewName] = useState('');

  const load = async () => {
    const [p, m] = await Promise.all([api.listPools(), api.listModels()]);
    setPools(p);
    setModels(m);
  };

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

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

  const filteredModels = models.filter((m) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return m.model_id.toLowerCase().includes(q) || m.provider_id.toLowerCase().includes(q) || m.display_name.toLowerCase().includes(q);
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-white">{t(lang, 'pools')}</h1>
        <button
          onClick={handleDiscover}
          disabled={discovering}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${discovering ? 'animate-spin' : ''}`} />
          {t(lang, 'discoverModels')}
        </button>
      </div>

      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {pools.map((pool) => (
          <div key={pool.id} className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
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
            <div className="mt-3 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-slate-400">Strategy</span>
                <select
                  value={pool.strategy}
                  onChange={async (e) => {
                    await api.updatePool(pool.id, { strategy: e.target.value as Pool['strategy'] });
                    await load();
                  }}
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                >
                  <option value="balanced">balanced</option>
                  <option value="fastest">fastest</option>
                  <option value="smartest">smartest</option>
                  <option value="most_reliable">most_reliable</option>
                  <option value="round_robin">round_robin</option>
                </select>
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                {([
                  ['require_vision', 'Vision'],
                  ['require_tools', 'Tools'],
                  ['require_json', 'JSON'],
                  ['free_only', 'Free Only'],
                ] as const).map(([field, label]) => (
                  <label key={field} className="inline-flex cursor-pointer items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-300">
                    <input
                      type="checkbox"
                      checked={Boolean(pool[field])}
                      onChange={async (e) => {
                        await api.updatePool(pool.id, { [field]: e.target.checked });
                        await load();
                      }}
                    />
                    {label}
                  </label>
                ))}
              </div>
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
              placeholder="slug (e.g. cameras_fast)"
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

      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Sparkles className="h-4 w-4 text-cyan-400" />
            Models ({filteredModels.length})
          </h2>
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter models..."
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
          />
        </div>
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 border-b border-slate-800 bg-slate-900 uppercase text-slate-400">
              <tr>
                <th className="px-3 py-2">Enabled</th>
                <th className="px-3 py-2">Provider</th>
                <th className="px-3 py-2">Model ID</th>
                <th className="px-3 py-2">Capabilities</th>
                <th className="px-3 py-2">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filteredModels.map((m) => (
                <tr key={m.id} className="hover:bg-slate-800/30">
                  <td className="px-3 py-2">
                    <input
                      type="checkbox"
                      checked={m.enabled}
                      onChange={async (e) => {
                        await api.updateModel(m.id, { enabled: e.target.checked });
                        await load();
                      }}
                    />
                  </td>
                  <td className="px-3 py-2 text-slate-300">{m.provider_id}</td>
                  <td className="px-3 py-2 font-mono text-indigo-300">{m.model_id}</td>
                  <td className="px-3 py-2">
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
                  <td className="px-3 py-2 text-slate-500">{m.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
