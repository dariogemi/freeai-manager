import React, { useEffect, useState } from 'react';
import { Download, FileUp, FolderOpen, HardDrive, Lock, ShieldAlert, UploadCloud, Zap } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { ImportPreviewResponse, Lang, ProviderInfo } from '../types';

export function ImportExportView({ lang }: { lang: Lang }) {
  const [tab, setTab] = useState<'live' | 'paste' | 'files' | 'folder' | 'share'>('live');
  const [liveUrl, setLiveUrl] = useState('http://local-freellmapi-gateway:3001');
  const [liveEmail, setLiveEmail] = useState('');
  const [livePassword, setLivePassword] = useState('');
  const [liveToken, setLiveToken] = useState('');
  const [livePairedJson, setLivePairedJson] = useState('');
  const [flPasswordSet, setFlPasswordSet] = useState(false);
  const [flApiKeySet, setFlApiKeySet] = useState(false);
  const [onlyHealthy, setOnlyHealthy] = useState(true);
  const [importProfiles, setImportProfiles] = useState(true);
  const [rawContent, setRawContent] = useState('');
  const [defaultProvider, setDefaultProvider] = useState('');
  const [subdir, setSubdir] = useState('');
  const [deleteAfter, setDeleteAfter] = useState(true);
  const [validateAfter, setValidateAfter] = useState(true);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [bulkOverride, setBulkOverride] = useState('');
  const [sharePath, setSharePath] = useState('/share/freeai_manager/import');
  const [backupPass, setBackupPass] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [busy, setBusy] = useState(false);

  const loadSavedSettings = () =>
    api
      .getSettings()
      .then((s) => {
        setSharePath(s.share_import_dir);
        if (s.freellmapi_url) setLiveUrl(s.freellmapi_url);
        if (s.freellmapi_email) setLiveEmail(s.freellmapi_email);
        setFlPasswordSet(Boolean(s.freellmapi_password_set));
        setFlApiKeySet(Boolean(s.freellmapi_api_key_set));
      })
      .catch(() => {});

  useEffect(() => {
    api.getCatalog().then((c) => setProviders(c.providers)).catch(() => {});
    loadSavedSettings();
  }, []);

  const downloadJson = (data: Record<string, unknown>, filename: string) => {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handlePreviewLive = async () => {
    setBusy(true);
    setStatusMsg('');
    try {
      const res = await api.migrateFreeLLMAPIPreview({
        base_url: liveUrl.trim(),
        email: liveEmail.trim(),
        password: livePassword,
        bearer_token: liveToken.trim(),
        exported_json: livePairedJson.trim(),
        only_healthy: onlyHealthy,
        import_profiles: importProfiles,
      });
      setPreview(res);
      setOverrides({});
      loadSavedSettings();
      if (res.warnings?.length) {
        setStatusMsg(res.warnings.join(' · '));
      } else {
        setStatusMsg(
          `Connected to ${res.source_url || liveUrl.trim()}: ${res.summary.new} new keys, ${res.summary.duplicate} duplicates, ${res.detected_profiles?.length || 0} profiles detected.`,
        );
      }
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleSyncModelsOneClick = async () => {
    setBusy(true);
    setStatusMsg('');
    try {
      const res = await api.syncFreeLLMAPIModels({
        base_url: liveUrl.trim(),
        email: liveEmail.trim(),
        password: livePassword,
        bearer_token: liveToken.trim(),
        include_profiles: importProfiles,
      });
      const warnText = res.warnings?.length ? ` · Warnings: ${res.warnings.join('; ')}` : '';
      setStatusMsg(
        `Synced ${res.total_models} models from ${res.source_url} (${res.imported} new, ${res.updated} updated across ${res.providers_matched.length} providers, ${res.created_pools} pools created, ${res.skipped_china_gated} china-gated skipped).${warnText}`,
      );
      loadSavedSettings();
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveFreeLLMAPICreds = async () => {
    setBusy(true);
    setStatusMsg('');
    try {
      const patch: { freellmapi_url?: string; freellmapi_email?: string; freellmapi_password?: string; freellmapi_api_key?: string } = {
        freellmapi_url: liveUrl.trim(),
        freellmapi_email: liveEmail.trim(),
      };
      if (livePassword) patch.freellmapi_password = livePassword;
      if (liveToken.trim()) patch.freellmapi_api_key = liveToken.trim();
      const updated = await api.updateSettings(patch);
      setFlPasswordSet(Boolean(updated.freellmapi_password_set));
      setFlApiKeySet(Boolean(updated.freellmapi_api_key_set));
      setLivePassword('');
      setLiveToken('');
      setStatusMsg('FreeLLMAPI credentials saved encrypted in app settings.');
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewPaste = async () => {
    setBusy(true);
    setStatusMsg('');
    try {
      const res = await api.previewImportRaw(rawContent, 'paste.json', defaultProvider);
      setPreview(res);
      setOverrides({});
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleFileChange = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setBusy(true);
    setStatusMsg('');
    try {
      const res = await api.previewImportFiles(Array.from(fileList), defaultProvider);
      setPreview(res);
      setOverrides({});
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleScanShare = async () => {
    setBusy(true);
    setStatusMsg('');
    try {
      const res = await api.scanShareFolder(subdir, defaultProvider);
      setPreview(res);
      setOverrides({});
      if (res.folder_exists === false) {
        setStatusMsg(`Folder does not exist yet: ${res.folder}`);
      }
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const applyBulkUnknownProvider = () => {
    if (!preview || !bulkOverride) return;
    const next = { ...overrides };
    for (const item of preview.items) {
      if (item.status === 'unknown_provider') {
        next[item.id] = bulkOverride;
      }
    }
    setOverrides(next);
  };

  const handleCommit = async () => {
    if (!preview || !preview.preview_token) return;
    setBusy(true);
    setStatusMsg('');
    try {
      if (tab === 'live') {
        const res = await api.migrateFreeLLMAPICommit({
          preview_token: preview.preview_token,
          provider_overrides: overrides,
          validate_after_import: validateAfter,
          create_profiles: importProfiles ? preview.detected_profiles || [] : [],
        });
        setStatusMsg(
          `Migrated ${res.imported} keys & created ${res.created_pools} pools (skipped ${res.skipped}, queued ${res.queued_for_validation} for validation).`,
        );
      } else {
        const res = await api.commitImport({
          preview_token: preview.preview_token,
          provider_overrides: overrides,
          delete_scanned_files: tab === 'share' ? deleteAfter : false,
          validate_after_import: validateAfter,
        });
        setStatusMsg(
          `Imported ${res.imported} keys (skipped ${res.skipped}, queued ${res.queued_for_validation} for validation, deleted ${res.deleted_files} files).`,
        );
      }
      setPreview(null);
      setRawContent('');
      setLivePairedJson('');
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleExportFreeLLMAPI = async () => {
    const data = await api.exportFreeLLMAPI();
    downloadJson(data, 'freellmapi-export.json');
  };

  const handleExportEncrypted = async () => {
    if (backupPass.length < 8) {
      setStatusMsg('Passphrase must be at least 8 characters.');
      return;
    }
    const data = await api.exportEncrypted(backupPass);
    downloadJson(data, 'freeai-manager-backup.enc.json');
    setStatusMsg('Encrypted backup downloaded.');
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">{t(lang, 'importExport')}</h1>
        <p className="mt-1 text-sm text-slate-400">
          Import FreeLLMAPI JSON configs, CSV, .env files, raw key lists, entire folders, or scan your Home Assistant /share directory.
        </p>
      </div>

      {statusMsg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-3 text-sm text-indigo-200">
          {statusMsg}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="mb-4 flex flex-wrap gap-2 border-b border-slate-800 pb-3">
          {([
            ['live', t(lang, 'liveMigrateTab'), Zap],
            ['paste', t(lang, 'pasteTab'), UploadCloud],
            ['files', t(lang, 'filesTab'), FileUp],
            ['folder', t(lang, 'folderTab'), FolderOpen],
            ['share', t(lang, 'shareTab'), HardDrive],
          ] as const).map(([key, label, Icon]) => (
            <button
              key={key}
              onClick={() => {
                setTab(key);
                setPreview(null);
              }}
              className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium ${
                tab === key ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </button>
          ))}
        </div>

        <div className="mb-4 max-w-xs">
          <label className="mb-1 block text-xs text-slate-400">Default Provider (optional fallback)</label>
          <select
            value={defaultProvider}
            onChange={(e) => setDefaultProvider(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="">Auto-detect (prefix / .env / JSON)</option>
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>

        {tab === 'live' && (
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-slate-400">FreeLLMAPI URL</label>
                <input
                  value={liveUrl}
                  onChange={(e) => setLiveUrl(e.target.value)}
                  placeholder="http://192.168.1.100:3001"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
                />
              </div>
              <div>
                <label className="mb-1 flex items-center justify-between text-xs text-slate-400">
                  <span>Bearer Token (optional)</span>
                  {flApiKeySet && <span className="text-[10px] text-emerald-400">Saved ✓</span>}
                </label>
                <input
                  type="password"
                  value={liveToken}
                  onChange={(e) => setLiveToken(e.target.value)}
                  placeholder={flApiKeySet ? 'Saved in app (leave blank to reuse, or enter new)' : 'Proxy API key (for /v1/models) or Admin JWT'}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Admin Email (optional)</label>
                <input
                  value={liveEmail}
                  onChange={(e) => setLiveEmail(e.target.value)}
                  placeholder="ops@example.com"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="mb-1 flex items-center justify-between text-xs text-slate-400">
                  <span>Admin Password (optional)</span>
                  {flPasswordSet && <span className="text-[10px] text-emerald-400">Saved ✓</span>}
                </label>
                <input
                  type="password"
                  value={livePassword}
                  onChange={(e) => setLivePassword(e.target.value)}
                  placeholder={flPasswordSet ? 'Saved in app (leave blank to reuse, or enter new)' : '••••••••'}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
            </div>
            <div>
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <label className="text-xs text-slate-400">
                  Optional FreeLLMAPI Export JSON (only needed if re-auth export is unavailable)
                </label>
                <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700">
                  <FileUp className="h-3.5 w-3.5 text-indigo-400" />
                  Load .json file
                  <input
                    type="file"
                    accept=".json"
                    className="hidden"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      setLivePairedJson(await f.text());
                      setStatusMsg(`Loaded ${f.name} for pairing.`);
                    }}
                  />
                </label>
              </div>
              <textarea
                value={livePairedJson}
                onChange={(e) => setLivePairedJson(e.target.value)}
                rows={4}
                placeholder='{"keys": [{"platform": "agnes", "key": "...", "label": "main"}]}'
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100"
              />
            </div>
            <div className="flex flex-wrap gap-4 text-xs text-slate-300">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={onlyHealthy} onChange={(e) => setOnlyHealthy(e.target.checked)} />
                Only migrate healthy/active keys (skip dead/402/invalid)
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={importProfiles} onChange={(e) => setImportProfiles(e.target.checked)} />
                Auto-create detected auto:* profiles (e.g. auto:ha_vision)
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                onClick={handlePreviewLive}
                disabled={busy || !liveUrl.trim()}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {busy ? 'Connecting...' : <>Connect &amp; {t(lang, 'preview')}</>}
              </button>
              <button
                onClick={handleSyncModelsOneClick}
                disabled={busy}
                className="inline-flex items-center gap-2 rounded-lg bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
              >
                <Zap className="h-4 w-4" />
                {t(lang, 'syncFreeLLMAPIModels')}
              </button>
              <button
                onClick={handleSaveFreeLLMAPICreds}
                disabled={busy}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
              >
                Save Credentials
              </button>
            </div>
          </div>
        )}

        {tab === 'paste' && (
          <div className="space-y-3">
            <textarea
              value={rawContent}
              onChange={(e) => setRawContent(e.target.value)}
              rows={8}
              placeholder={'Paste FreeLLMAPI JSON, CSV, .env lines, or hundreds of raw keys (one per line)...\n\n{"keys": [{"platform": "groq", "key": "gsk_...", "label": "main"}]}'}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100 placeholder-slate-600 focus:border-indigo-500 focus:outline-none"
            />
            <button
              onClick={handlePreviewPaste}
              disabled={busy || !rawContent.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {t(lang, 'preview')}
            </button>
          </div>
        )}

        {tab === 'files' && (
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 bg-slate-950/60 p-10 text-center hover:border-indigo-500">
            <FileUp className="mb-2 h-8 w-8 text-indigo-400" />
            <span className="text-sm font-medium text-slate-200">Click to upload .json, .env, .csv, or .txt files</span>
            <span className="mt-1 text-xs text-slate-500">Select one or hundreds of files at once</span>
            <input type="file" multiple accept=".json,.env,.csv,.txt,.cfg,.ini" className="hidden" onChange={(e) => handleFileChange(e.target.files)} />
          </label>
        )}

        {tab === 'folder' && (
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 bg-slate-950/60 p-10 text-center hover:border-indigo-500">
            <FolderOpen className="mb-2 h-8 w-8 text-indigo-400" />
            <span className="text-sm font-medium text-slate-200">Select a folder to recursively scan keys</span>
            <span className="mt-1 text-xs text-slate-500">Reads all .json, .env, .csv, and .txt files locally in your browser</span>
            <input
              type="file"
              multiple
              {...({ webkitdirectory: '', directory: '' } as React.InputHTMLAttributes<HTMLInputElement>)}
              className="hidden"
              onChange={(e) => handleFileChange(e.target.files)}
            />
          </label>
        )}

        {tab === 'share' && (
          <div className="space-y-3">
            <div className="text-xs text-slate-400">
              Drop files via Samba/SSH inside <code className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">{sharePath}</code>
            </div>
            <div className="flex flex-wrap gap-2">
              <input
                value={subdir}
                onChange={(e) => setSubdir(e.target.value)}
                placeholder="Optional subfolder (e.g. batch1)"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
              <button
                onClick={handleScanShare}
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
              >
                Scan Folder
              </button>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input type="checkbox" checked={deleteAfter} onChange={(e) => setDeleteAfter(e.target.checked)} className="rounded" />
              {t(lang, 'deleteAfterImport')}
            </label>
          </div>
        )}
      </div>

      {/* Dry-run preview */}
      {preview && (
        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {preview.formats_detected.map((f) => (
                <span key={f} className="rounded bg-indigo-500/20 px-2 py-0.5 font-mono text-indigo-300">
                  {f}
                </span>
              ))}
              <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">{preview.summary.new} new</span>
              <span className="rounded bg-slate-700/60 px-2 py-0.5 text-slate-300">{preview.summary.duplicate} duplicate</span>
              {preview.summary.unknown_provider > 0 && (
                <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">{preview.summary.unknown_provider} unknown</span>
              )}
              {preview.summary.china_gated > 0 && (
                <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-2 py-0.5 text-rose-300">
                  <ShieldAlert className="h-3 w-3" /> {preview.summary.china_gated} china-gated
                </span>
              )}
              {(preview.skipped_unhealthy ?? 0) > 0 && (
                <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">
                  {preview.skipped_unhealthy} unhealthy skipped
                </span>
              )}
              {(preview.provider_urls_resolved ?? 0) > 0 && (
                <span className="rounded bg-cyan-500/15 px-2 py-0.5 text-cyan-300">
                  {preview.provider_urls_resolved} URLs resolved
                </span>
              )}
              {(preview.detected_profiles?.length ?? 0) > 0 && (
                <span className="rounded bg-violet-500/15 px-2 py-0.5 text-violet-300">
                  +{preview.detected_profiles!.length} profiles
                </span>
              )}
            </div>
            <button
              onClick={handleCommit}
              disabled={busy || (preview.summary.new === 0 && Object.keys(overrides).length === 0)}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {t(lang, 'commitImport')}
            </button>
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input type="checkbox" checked={validateAfter} onChange={(e) => setValidateAfter(e.target.checked)} className="rounded" />
            {t(lang, 'validateAfterImport')}
          </label>

          {preview.summary.unknown_provider > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
              <span className="text-amber-200">Assign all unknown rows to:</span>
              <select
                value={bulkOverride}
                onChange={(e) => setBulkOverride(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
              >
                <option value="">Choose provider...</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
              <button onClick={applyBulkUnknownProvider} className="rounded bg-amber-600 px-2.5 py-1 font-medium text-white">
                Apply
              </button>
            </div>
          )}

          <div className="max-h-96 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 uppercase text-slate-400">
                <tr>
                  <th className="px-2 py-2">Status</th>
                  <th className="px-2 py-2">Provider</th>
                  <th className="px-2 py-2">Key (masked)</th>
                  <th className="px-2 py-2">Label</th>
                  <th className="px-2 py-2">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {preview.items.map((item) => (
                  <tr key={item.id}>
                    <td className="px-2 py-2">
                      <span
                        className={`rounded px-1.5 py-0.5 ${
                          item.status === 'new' || overrides[item.id]
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : item.status === 'china_gated'
                            ? 'bg-rose-500/15 text-rose-300'
                            : item.status === 'unknown_provider'
                            ? 'bg-amber-500/15 text-amber-300'
                            : 'bg-slate-700/50 text-slate-400'
                        }`}
                      >
                        {overrides[item.id] ? 'assigned' : item.status}
                      </span>
                    </td>
                    <td className="px-2 py-2">
                      {item.status === 'unknown_provider' ? (
                        <div className="space-y-1">
                          {item.raw_provider && (
                            <span className="inline-block rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                              {item.raw_provider}
                            </span>
                          )}
                          <select
                            value={overrides[item.id] || ''}
                            onChange={(e) => setOverrides({ ...overrides, [item.id]: e.target.value })}
                            className="block rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                          >
                            <option value="">Select...</option>
                            {providers.map((p) => (
                              <option key={p.id} value={p.id}>{p.name}</option>
                            ))}
                          </select>
                        </div>
                      ) : (
                        <div>
                          <span className="text-slate-200">{item.provider_id || item.raw_provider || '-'}</span>
                          {item.provider_id === 'custom' && item.base_url && (
                            <div className="truncate font-mono text-[10px] text-slate-500">{item.base_url}</div>
                          )}
                          {item.status === 'invalid' && item.reason && (
                            <div className="text-[10px] text-rose-300/80">{item.reason}</div>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-2 py-2 font-mono text-slate-400">{item.key_masked}</td>
                    <td className="px-2 py-2 text-slate-300">{item.label || '-'}</td>
                    <td className="px-2 py-2 text-slate-500">{item.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Export section */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Download className="h-4 w-4 text-indigo-400" />
            Export FreeLLMAPI JSON
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Plaintext JSON compatible with FreeLLMAPI <code className="text-indigo-300">FREEAPI_CONFIG_PATH</code>. Store securely.
          </p>
          <button
            onClick={handleExportFreeLLMAPI}
            className="mt-4 rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm text-white hover:bg-slate-700"
          >
            Download JSON
          </button>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Lock className="h-4 w-4 text-emerald-400" />
            Encrypted Backup (AES-256-GCM)
          </h2>
          <p className="mt-1 text-xs text-slate-400">Exports keys, custom pools, and assistants encrypted with a passphrase.</p>
          <div className="mt-3 flex gap-2">
            <input
              type="password"
              value={backupPass}
              onChange={(e) => setBackupPass(e.target.value)}
              placeholder="Passphrase (min 8 chars)"
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
            <button
              onClick={handleExportEncrypted}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500"
            >
              Export
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
