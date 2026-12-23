import React, { useEffect, useState } from 'react';
import { Copy, Globe, KeyRound, RefreshCw, ShieldCheck } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { AppSettings, Lang } from '../types';

export function SettingsView({ lang, onLangChange }: { lang: Lang; onLangChange: (l: Lang) => void }) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [msg, setMsg] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [wsApiKey, setWsApiKey] = useState('');
  const [wsTestQuery, setWsTestQuery] = useState('latest Home Assistant release');
  const [wsTesting, setWsTesting] = useState(false);
  const [flPassword, setFlPassword] = useState('');
  const [flApiKey, setFlApiKey] = useState('');

  const load = async () => setSettings(await api.getSettings());

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

  const handleSave = async (
    patch: Partial<AppSettings> & {
      web_search_api_key?: string;
      freellmapi_password?: string;
      freellmapi_api_key?: string;
    },
  ) => {
    const updated = await api.updateSettings(patch);
    setSettings(updated);
    setMsg('Settings updated.');
    setTimeout(() => setMsg(''), 3000);
  };

  const handleSync = async () => {
    setSyncing(true);
    try {
      const res = await api.syncCatalog();
      setMsg(`Synced! models.dev entries: ${res.models_dev_entries}${res.warnings.length ? ` · Warnings: ${res.warnings.join('; ')}` : ''}`);
      await load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncing(false);
    }
  };

  if (!settings) return <div className="p-6 text-slate-400">Loading settings...</div>;

  return (
    <div className="max-w-3xl space-y-6">
      <h1 className="text-2xl font-bold text-white">{t(lang, 'settings')}</h1>
      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2 font-medium text-white">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              Hide China-gated providers (WeChat / +86 / CN KYC)
            </div>
            <p className="text-xs text-slate-400">Recommended. Keeps catalog and bulk importer clean of mainland-only signups.</p>
          </div>
          <input
            type="checkbox"
            checked={settings.hide_china_gated}
            onChange={(e) => handleSave({ hide_china_gated: e.target.checked })}
            className="h-5 w-5"
          />
        </div>

        <div className="flex items-center justify-between border-t border-slate-800 pt-4">
          <div>
            <div className="font-medium text-white">Language / Idioma</div>
            <p className="text-xs text-slate-400">Switch UI language instantly.</p>
          </div>
          <div className="flex gap-1">
            {(['en', 'es'] as const).map((code) => (
              <button
                key={code}
                onClick={() => onLangChange(code)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium uppercase ${
                  lang === code ? 'bg-indigo-600 text-white' : 'border border-slate-700 text-slate-300'
                }`}
              >
                {code}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-slate-800 pt-4">
          <div>
            <div className="font-medium text-white">Log Retention (days)</div>
            <p className="text-xs text-slate-400">Auto-prunes old SQLite request logs to protect Raspberry Pi 5 SD/SSD storage.</p>
          </div>
          <input
            type="number"
            min={1}
            max={365}
            value={settings.retention_days}
            onChange={(e) => handleSave({ retention_days: Number(e.target.value) })}
            className="w-24 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
          />
        </div>

        <div className="space-y-2 border-t border-slate-800 pt-4">
          <div className="flex items-center gap-2 font-medium text-white">
            <KeyRound className="h-4 w-4 text-indigo-400" />
            Gateway API Key (optional)
          </div>
          <p className="text-xs text-slate-400">
            Protect <code className="text-indigo-300">/v1/*</code> endpoints with a Bearer token. Leave empty for trusted LAN-only access.
          </p>
          <div className="flex gap-2">
            <input
              value={settings.gateway_api_key}
              onChange={(e) => setSettings({ ...settings, gateway_api_key: e.target.value })}
              placeholder="(no auth required)"
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
            />
            <button
              onClick={async () => {
                const res = await api.generateGatewayKey();
                setSettings({ ...settings, gateway_api_key: res.gateway_api_key });
                setMsg('Generated new gateway API key.');
              }}
              className="rounded-lg bg-slate-800 px-3 py-2 text-xs text-white hover:bg-slate-700"
            >
              Generate
            </button>
            {settings.gateway_api_key && (
              <button
                onClick={() => {
                  navigator.clipboard.writeText(settings.gateway_api_key);
                  setMsg('Copied!');
                }}
                className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
              >
                <Copy className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>

        <div className="space-y-3 border-t border-slate-800 pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-medium text-white">
              <KeyRound className="h-4 w-4 text-violet-400" />
              FreeLLMAPI Connection (Encrypted)
            </div>
            <div className="flex gap-2 text-[10px]">
              {settings.freellmapi_password_set && (
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-300">Password saved ✓</span>
              )}
              {settings.freellmapi_api_key_set && (
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-300">API key saved ✓</span>
              )}
            </div>
          </div>
          <p className="text-xs text-slate-400">
            Stored encrypted with AES-256-GCM so <strong>1-Click FreeLLMAPI Models</strong> (in Pools &amp; Models) and live migration reuse them automatically.
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs text-slate-400">FreeLLMAPI URL</label>
              <input
                value={settings.freellmapi_url || ''}
                onChange={(e) => setSettings({ ...settings, freellmapi_url: e.target.value })}
                placeholder="http://local-freellmapi-gateway:3001"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Admin Email</label>
              <input
                value={settings.freellmapi_email || ''}
                onChange={(e) => setSettings({ ...settings, freellmapi_email: e.target.value })}
                placeholder="ops@example.com"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Admin Password</label>
              <input
                type="password"
                value={flPassword}
                onChange={(e) => setFlPassword(e.target.value)}
                placeholder={settings.freellmapi_password_set ? 'Password saved (enter new to replace)' : 'Enter admin password'}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Proxy API Key (Bearer Token)</label>
              <input
                type="password"
                value={flApiKey}
                onChange={(e) => setFlApiKey(e.target.value)}
                placeholder={settings.freellmapi_api_key_set ? 'API key saved (enter new to replace)' : 'Enter Proxy API key'}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
          </div>
          <button
            onClick={async () => {
              const patch: Partial<AppSettings> & { freellmapi_password?: string; freellmapi_api_key?: string } = {
                freellmapi_url: (settings.freellmapi_url || '').trim(),
                freellmapi_email: (settings.freellmapi_email || '').trim(),
              };
              if (flPassword) patch.freellmapi_password = flPassword;
              if (flApiKey.trim()) patch.freellmapi_api_key = flApiKey.trim();
              await handleSave(patch);
              setFlPassword('');
              setFlApiKey('');
            }}
            className="rounded-lg bg-violet-600 px-4 py-2 text-xs font-medium text-white hover:bg-violet-500"
          >
            Save FreeLLMAPI Credentials
          </button>
        </div>

        <div className="space-y-3 border-t border-slate-800 pt-4">
          <div className="flex items-center gap-2 font-medium text-white">
            <Globe className="h-4 w-4 text-sky-400" />
            Web Search Grounding (Free DuckDuckGo / SearXNG / Brave / Tavily)
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs text-slate-400">Engine</label>
              <select
                value={settings.web_search_engine}
                onChange={(e) => handleSave({ web_search_engine: e.target.value as AppSettings['web_search_engine'] })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              >
                <option value="duckduckgo">DuckDuckGo (Free, no key)</option>
                <option value="searxng">SearXNG (Self-hosted)</option>
                <option value="brave">Brave Search (API key)</option>
                <option value="tavily">Tavily (API key)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Max Results</label>
              <input
                type="number"
                min={1}
                max={10}
                value={settings.web_search_max_results}
                onChange={(e) => handleSave({ web_search_max_results: Number(e.target.value) })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
          </div>
          {settings.web_search_engine === 'searxng' && (
            <input
              value={settings.web_search_searxng_url}
              onChange={(e) => setSettings({ ...settings, web_search_searxng_url: e.target.value })}
              onBlur={() => handleSave({ web_search_searxng_url: settings.web_search_searxng_url })}
              placeholder="http://192.168.1.50:8080"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
            />
          )}
          {(settings.web_search_engine === 'brave' || settings.web_search_engine === 'tavily') && (
            <div className="flex gap-2">
              <input
                type="password"
                value={wsApiKey}
                onChange={(e) => setWsApiKey(e.target.value)}
                placeholder={settings.web_search_api_key_set ? 'Key saved (enter new to replace)' : 'Enter search API key'}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <button
                onClick={async () => {
                  await handleSave({ web_search_api_key: wsApiKey });
                  setWsApiKey('');
                }}
                className="rounded-lg bg-slate-800 px-3 py-2 text-xs text-white hover:bg-slate-700"
              >
                Save Key
              </button>
            </div>
          )}
          <div className="flex gap-2">
            <input
              value={wsTestQuery}
              onChange={(e) => setWsTestQuery(e.target.value)}
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
            <button
              disabled={wsTesting}
              onClick={async () => {
                setWsTesting(true);
                try {
                  const res = await api.testWebSearch(wsTestQuery);
                  setMsg(`Web search (${res.engine}): ${res.count} results in ${res.latency_ms} ms`);
                } catch (e) {
                  setMsg(e instanceof Error ? e.message : String(e));
                } finally {
                  setWsTesting(false);
                }
              }}
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {wsTesting ? 'Testing...' : 'Test Web Search'}
            </button>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-slate-800 pt-4">
          <div>
            <div className="font-medium text-white">Catalog & Metadata Sync</div>
            <p className="text-xs text-slate-400">Catalog v{settings.catalog_version} · Enriches model capabilities from models.dev</p>
          </div>
          <button
            onClick={handleSync}
            disabled={syncing}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${syncing ? 'animate-spin' : ''}`} />
            {t(lang, 'syncCatalog')}
          </button>
        </div>
      </div>
    </div>
  );
}
