import React, { useEffect, useState } from 'react';
import {
  ExternalLink,
  Eye,
  FlaskConical,
  KeyRound,
  Plus,
  Power,
  Search,
  ShieldCheck,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { ApiKeyRow, CatalogResponse, Lang, ProviderInfo } from '../types';

export function ProvidersView({ lang }: { lang: Lang }) {
  const [category, setCategory] = useState<'free' | 'paid' | 'local'>('free');
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [keys, setKeys] = useState<ApiKeyRow[]>([]);
  const [search, setSearch] = useState('');
  const [selectedProvider, setSelectedProvider] = useState<ProviderInfo | null>(null);
  const [filterProviderKeys, setFilterProviderKeys] = useState('');
  const [newKey, setNewKey] = useState('');
  const [newLabel, setNewLabel] = useState('');
  const [newBaseUrl, setNewBaseUrl] = useState('');
  const [toast, setToast] = useState('');
  const [testingId, setTestingId] = useState<number | null>(null);

  const load = async () => {
    const [cat, ks] = await Promise.all([api.getCatalog(category), api.listKeys()]);
    setCatalog(cat);
    setKeys(ks);
  };

  useEffect(() => {
    load().catch((e) => setToast(String(e)));
  }, [category]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(''), 4000);
  };

  const handleAddKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProvider) return;
    try {
      await api.createKey({
        provider_id: selectedProvider.id,
        key: newKey.trim(),
        label: newLabel.trim(),
        base_url: newBaseUrl.trim(),
      });
      setSelectedProvider(null);
      setNewKey('');
      setNewLabel('');
      setNewBaseUrl('');
      showToast('API key saved and queued for validation.');
      await load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err));
    }
  };

  const handleTest = async (id: number) => {
    setTestingId(id);
    try {
      const res = await api.testKey(id);
      if (res.ok) {
        showToast(`OK (${res.latency_ms} ms, ${res.models_discovered} models discovered)`);
      } else {
        showToast(`Failed: ${res.error}`);
      }
      await load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingId(null);
    }
  };

  const handleToggle = async (k: ApiKeyRow) => {
    await api.updateKey(k.id, { enabled: !k.enabled });
    await load();
  };

  const handleDelete = async (id: number) => {
    await api.deleteKey(id);
    await load();
  };

  const providers = (catalog?.providers ?? []).filter((p) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q) || p.notes.toLowerCase().includes(q);
  });

  const visibleKeys = keys.filter((k) => !filterProviderKeys || k.provider_id === filterProviderKeys);

  const statusPill = (status: string) => {
    const map: Record<string, string> = {
      healthy: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
      pending: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
      cooldown: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
      error: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
      disabled: 'bg-slate-700/40 text-slate-400 border-slate-700',
    };
    return map[status] || map.pending;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">{t(lang, 'providers')}</h1>
          {catalog?.hide_china_gated && (
            <p className="mt-1 inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              {catalog.china_hidden_count} {t(lang, 'chinaHidden')}
            </p>
          )}
        </div>
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search provider..."
            className="rounded-lg border border-slate-700 bg-slate-900 py-2 pl-9 pr-3 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {toast && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">
          {toast}
        </div>
      )}

      <div className="flex gap-2 border-b border-slate-800 pb-2">
        {([
          ['free', t(lang, 'freeGlobal')],
          ['paid', t(lang, 'paid')],
          ['local', t(lang, 'local')],
        ] as const).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setCategory(key)}
            className={`rounded-lg px-4 py-2 text-sm font-medium transition ${
              category === key
                ? 'bg-indigo-600 text-white'
                : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {providers.map((p) => (
          <div
            key={p.id}
            className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5 transition hover:border-slate-700"
          >
            <div>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-base font-semibold text-white">{p.name}</h3>
                  <span className="font-mono text-xs text-slate-500">{p.id}</span>
                </div>
                <a
                  href={p.api_key_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={`${t(lang, 'getKey')}: ${p.api_key_url}`}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25"
                >
                  {t(lang, 'getKey')}
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {!p.requires_card && (
                  <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">
                    {t(lang, 'noCard')}
                  </span>
                )}
                {p.auth_methods.slice(0, 3).map((m) => (
                  <span key={m} className="rounded bg-slate-800 px-2 py-0.5 text-[11px] capitalize text-slate-300">
                    {m}
                  </span>
                ))}
                {p.capabilities.vision && (
                  <span className="inline-flex items-center gap-1 rounded bg-cyan-500/15 px-2 py-0.5 text-[11px] text-cyan-300">
                    <Eye className="h-3 w-3" /> Vision
                  </span>
                )}
                {p.capabilities.tools && (
                  <span className="inline-flex items-center gap-1 rounded bg-violet-500/15 px-2 py-0.5 text-[11px] text-violet-300">
                    <Wrench className="h-3 w-3" /> Tools
                  </span>
                )}
              </div>

              <p className="mt-3 text-xs leading-relaxed text-slate-400">{p.notes}</p>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3">
              <button
                onClick={() => setFilterProviderKeys(filterProviderKeys === p.id ? '' : p.id)}
                className="text-xs text-slate-400 hover:text-white"
              >
                <span className="font-semibold text-slate-200">{p.key_counts.total}</span> keys (
                <span className="text-emerald-400">{p.key_counts.healthy}</span> ok)
              </button>
              <button
                onClick={() => {
                  setSelectedProvider(p);
                  setNewBaseUrl(p.base_url);
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-600"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, 'addKey')}
              </button>
            </div>
          </div>
        ))}
      </div>

      {/* Stored Keys Table */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <KeyRound className="h-4 w-4 text-indigo-400" />
            Configured Keys ({visibleKeys.length})
          </h2>
          {filterProviderKeys && (
            <button
              onClick={() => setFilterProviderKeys('')}
              className="text-xs text-indigo-400 hover:underline"
            >
              Clear filter ({filterProviderKeys})
            </button>
          )}
        </div>
        {visibleKeys.length === 0 ? (
          <p className="text-sm text-slate-400">No API keys added yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Provider</th>
                  <th className="px-3 py-2">Label</th>
                  <th className="px-3 py-2">Key</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Latency</th>
                  <th className="px-3 py-2">Usage</th>
                  <th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {visibleKeys.map((k) => (
                  <tr key={k.id} className="hover:bg-slate-800/30">
                    <td className="px-3 py-2 font-medium text-slate-200">{k.provider_id}</td>
                    <td className="px-3 py-2 text-slate-300">{k.label || '-'}</td>
                    <td className="px-3 py-2 font-mono text-xs text-slate-400">{k.key_masked}</td>
                    <td className="px-3 py-2">
                      <span className={`rounded-full border px-2 py-0.5 text-xs ${statusPill(k.status)}`}>
                        {k.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-300">
                      {k.latency_ema_ms > 0 ? `${Math.round(k.latency_ema_ms)} ms` : '-'}
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-400">
                      {k.requests_ok} ok / {k.requests_err} err
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => handleTest(k.id)}
                          disabled={testingId === k.id}
                          className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
                          title={t(lang, 'test')}
                        >
                          <FlaskConical className={`h-3.5 w-3.5 ${testingId === k.id ? 'animate-pulse' : ''}`} />
                        </button>
                        <button
                          onClick={() => handleToggle(k)}
                          className={`rounded border px-2 py-1 text-xs ${
                            k.enabled
                              ? 'border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10'
                              : 'border-slate-700 text-slate-500 hover:bg-slate-800'
                          }`}
                          title="Toggle enabled"
                        >
                          <Power className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => handleDelete(k.id)}
                          className="rounded border border-rose-500/30 px-2 py-1 text-xs text-rose-300 hover:bg-rose-500/10"
                          title={t(lang, 'delete')}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Add Key Modal */}
      {selectedProvider && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <form
            onSubmit={handleAddKey}
            className="w-full max-w-md space-y-4 rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-white">
                {t(lang, 'addKey')} — {selectedProvider.name}
              </h3>
              <button type="button" onClick={() => setSelectedProvider(null)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">
                API Key {selectedProvider.onboarding === 'local' ? '(optional for local)' : '*'}
              </label>
              <input
                type="password"
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                required={selectedProvider.onboarding !== 'local'}
                placeholder={selectedProvider.key_prefixes[0] ? `${selectedProvider.key_prefixes[0]}...` : 'Paste API key'}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Label (optional)</label>
              <input
                value={newLabel}
                onChange={(e) => setNewLabel(e.target.value)}
                placeholder="e.g. main-account"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Base URL</label>
              <input
                value={newBaseUrl}
                onChange={(e) => setNewBaseUrl(e.target.value)}
                placeholder={selectedProvider.base_url || 'https://api.example.com/v1'}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div className="flex items-center justify-between pt-2">
              <a
                href={selectedProvider.api_key_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-xs text-indigo-400 hover:underline"
              >
                {t(lang, 'getKey')} <ExternalLink className="h-3 w-3" />
              </a>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedProvider(null)}
                  className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800"
                >
                  {t(lang, 'cancel')}
                </button>
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500">
                  {t(lang, 'save')}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
