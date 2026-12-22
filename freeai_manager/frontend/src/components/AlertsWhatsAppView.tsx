import React, { useEffect, useState } from 'react';
import { Bell, Bot, CheckCircle2, MessageCircle, Plus, Send, Trash2 } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { AlertChannel, AppSettings, Assistant, Lang, WhatsAppTarget } from '../types';

export function AlertsWhatsAppView({ lang }: { lang: Lang }) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [assistants, setAssistants] = useState<Assistant[]>([]);
  const [channels, setChannels] = useState<AlertChannel[]>([]);
  const [targets, setTargets] = useState<WhatsAppTarget[]>([]);
  const [waApiKey, setWaApiKey] = useState('');
  const [waStatus, setWaStatus] = useState('');
  const [allowInput, setAllowInput] = useState('');
  const [simSender, setSimSender] = useState('');
  const [simMsg, setSimMsg] = useState('!ai hola, resumen rapido');
  const [msg, setMsg] = useState('');

  // New alert channel form
  const [chName, setChName] = useState('');
  const [chType, setChType] = useState<AlertChannel['channel_type']>('whatsapp');
  const [chDest, setChDest] = useState('');
  const [chTargetType, setChTargetType] = useState<'group_id' | 'number'>('group_id');

  const load = async () => {
    const [s, a, c] = await Promise.all([api.getSettings(), api.listAssistants(), api.listAlertChannels()]);
    setSettings(s);
    setAssistants(a);
    setChannels(c);
  };

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

  const handleTestWA = async () => {
    if (!settings) return;
    setWaStatus('Testing...');
    const res = await api.testWhatsApp({
      bridge_url: settings.whatsapp_bridge_url,
      api_key: waApiKey,
      account_id: settings.whatsapp_account_id,
    });
    if (res.ok) {
      setWaStatus(`Connected at ${res.bridge_url}`);
      if (waApiKey) {
        await api.updateSettings({ whatsapp_api_key: waApiKey, whatsapp_bridge_url: res.bridge_url, whatsapp_account_id: settings.whatsapp_account_id });
        setWaApiKey('');
      } else {
        await api.updateSettings({ whatsapp_bridge_url: res.bridge_url, whatsapp_account_id: settings.whatsapp_account_id });
      }
      await load();
    } else {
      setWaStatus(`Error: ${res.error}`);
    }
  };

  const handleLoadTargets = async () => {
    try {
      const res = await api.listWhatsAppTargets();
      setTargets([...res.groups, ...res.chats]);
      setMsg(`Loaded ${res.groups.length} groups and ${res.chats.length} chats from WhatsApp Bridge Studio.`);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleAddAllow = async (val: string) => {
    if (!settings || !val.trim()) return;
    const clean = val.trim();
    if (settings.whatsapp_bot_allowed_senders.includes(clean)) return;
    const next = [...settings.whatsapp_bot_allowed_senders, clean];
    setSettings(await api.updateSettings({ whatsapp_bot_allowed_senders: next }));
    setAllowInput('');
  };

  const handleRemoveAllow = async (val: string) => {
    if (!settings) return;
    const next = settings.whatsapp_bot_allowed_senders.filter((x) => x !== val);
    setSettings(await api.updateSettings({ whatsapp_bot_allowed_senders: next }));
  };

  const handleCreateChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chName.trim() || !chDest.trim()) return;
    const config: Record<string, string> =
      chType === 'whatsapp'
        ? { destination: chDest.trim(), target_type: chDest.includes('@g.us') ? 'group_id' : chTargetType }
        : chType === 'ha_notify'
        ? { service: chDest.trim() }
        : { url: chDest.trim() };
    await api.createAlertChannel({ name: chName.trim(), channel_type: chType, config, enabled: true });
    setChName('');
    setChDest('');
    setMsg('Alert channel created.');
    await load();
  };

  if (!settings) return <div className="p-6 text-slate-400">Loading...</div>;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-white">{t(lang, 'alertsWhatsapp')}</h1>
      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      {/* WhatsApp Bridge Studio Connection */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <MessageCircle className="h-5 w-5 text-emerald-400" />
            WhatsApp Bridge Studio Connection
          </h2>
          {waStatus && (
            <span className="inline-flex items-center gap-1 rounded-full bg-slate-800 px-3 py-0.5 text-xs text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" /> {waStatus}
            </span>
          )}
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3 text-xs">
          <div>
            <label className="mb-1 block text-slate-400">Bridge URL</label>
            <input
              value={settings.whatsapp_bridge_url}
              onChange={(e) => setSettings({ ...settings, whatsapp_bridge_url: e.target.value })}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">Account ID</label>
            <input
              value={settings.whatsapp_account_id}
              onChange={(e) => setSettings({ ...settings, whatsapp_account_id: e.target.value })}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">API Key (encrypted)</label>
            <input
              type="password"
              value={waApiKey}
              onChange={(e) => setWaApiKey(e.target.value)}
              placeholder={settings.whatsapp_api_key_set ? 'Saved (enter to replace)' : 'Optional'}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button onClick={handleTestWA} className="rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-500">
            Save &amp; Test Connection
          </button>
          <button onClick={handleLoadTargets} className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs text-slate-200 hover:bg-slate-700">
            Load Groups &amp; Chats ({targets.length})
          </button>
        </div>
      </div>

      {/* Inbound WhatsApp AI Bot */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-5 text-xs">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Bot className="h-5 w-5 text-indigo-400" />
            WhatsApp Inbound AI Bot (Allowlisted)
          </h2>
          <label className="flex cursor-pointer items-center gap-2 text-slate-200">
            <input
              type="checkbox"
              checked={settings.whatsapp_bot_enabled}
              onChange={async (e) => setSettings(await api.updateSettings({ whatsapp_bot_enabled: e.target.checked }))}
            />
            Enabled
          </label>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-slate-400">Assistant</label>
            <select
              value={settings.whatsapp_bot_assistant_slug}
              onChange={async (e) => setSettings(await api.updateSettings({ whatsapp_bot_assistant_slug: e.target.value }))}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            >
              {assistants.map((a) => (
                <option key={a.id} value={a.slug}>{a.name} (assistant:{a.slug})</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400">Trigger Prefix (empty = respond to all allowed)</label>
            <input
              value={settings.whatsapp_bot_prefix}
              onChange={(e) => setSettings({ ...settings, whatsapp_bot_prefix: e.target.value })}
              onBlur={() => api.updateSettings({ whatsapp_bot_prefix: settings.whatsapp_bot_prefix })}
              placeholder="!ai"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-white"
            />
          </div>
        </div>
        <div>
          <label className="mb-1 block text-slate-400">Allowed Senders / Group JIDs (empty blocks everyone for security)</label>
          <div className="flex gap-2">
            <input
              list="wa-targets-list"
              value={allowInput}
              onChange={(e) => setAllowInput(e.target.value)}
              placeholder="e.g. 59896216996 or 120363...@g.us"
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
            />
            <button onClick={() => handleAddAllow(allowInput)} className="rounded bg-indigo-600 px-3 py-1.5 text-white">Add</button>
          </div>
          <datalist id="wa-targets-list">
            {targets.map((tg) => (
              <option key={tg.id} value={tg.id}>{tg.name}</option>
            ))}
          </datalist>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {settings.whatsapp_bot_allowed_senders.map((s) => (
              <span key={s} className="inline-flex items-center gap-1.5 rounded-full bg-indigo-500/20 px-2.5 py-0.5 text-indigo-200">
                {s}
                <button onClick={() => handleRemoveAllow(s)} className="hover:text-white">×</button>
              </span>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-slate-800 pt-3">
          <input
            value={simSender}
            onChange={(e) => setSimSender(e.target.value)}
            placeholder="Simulate sender"
            className="w-44 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
          />
          <input
            value={simMsg}
            onChange={(e) => setSimMsg(e.target.value)}
            className="flex-1 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
          />
          <button
            onClick={async () => {
              const res = await api.simulateWhatsAppInbound({
                sender: simSender,
                chat_jid: simSender,
                message: simMsg,
                dry_run: true,
                force_enable: true,
              });
              setMsg(res.handled ? `Bot replied (${res.model_target}): ${res.reply}` : `Ignored: ${res.reason}`);
            }}
            className="rounded bg-slate-800 px-3 py-1.5 text-slate-200 hover:bg-slate-700"
          >
            Simulate (Dry-Run)
          </button>
        </div>
      </div>

      {/* Alert Channels CRUD */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-5 text-xs">
        <h2 className="flex items-center gap-2 text-base font-semibold text-white">
          <Bell className="h-5 w-5 text-amber-400" />
          Alert Channels ({channels.length})
        </h2>
        <form onSubmit={handleCreateChannel} className="grid grid-cols-1 gap-2 md:grid-cols-4">
          <input
            required
            placeholder="Channel name"
            value={chName}
            onChange={(e) => setChName(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
          />
          <select
            value={chType}
            onChange={(e) => setChType(e.target.value as AlertChannel['channel_type'])}
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
          >
            <option value="whatsapp">WhatsApp Bridge</option>
            <option value="ha_notify">HA Notify Service</option>
            <option value="webhook">Webhook URL</option>
          </select>
          <input
            required
            list={chType === 'whatsapp' ? 'wa-targets-list' : undefined}
            placeholder={
              chType === 'whatsapp'
                ? 'Group JID or phone'
                : chType === 'ha_notify'
                ? 'persistent_notification or mobile_app_...'
                : 'https://...'
            }
            value={chDest}
            onChange={(e) => {
              setChDest(e.target.value);
              setChTargetType(e.target.value.includes('@g.us') ? 'group_id' : 'number');
            }}
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
          />
          <button type="submit" className="inline-flex items-center justify-center gap-1 rounded bg-indigo-600 px-3 py-2 font-medium text-white">
            <Plus className="h-4 w-4" /> Add Channel
          </button>
        </form>

        <div className="space-y-2">
          {channels.map((ch) => (
            <div key={ch.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-4 py-3">
              <div>
                <div className="font-medium text-white">{ch.name}</div>
                <div className="text-[11px] text-slate-400">
                  {ch.channel_type} · {ch.config.destination || ch.config.service || ch.config.url}
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={async () => {
                    const res = await api.testAlertChannel(ch.id);
                    setMsg(res.ok ? `Test alert sent to ${ch.name}!` : `Failed: ${res.error}`);
                  }}
                  className="inline-flex items-center gap-1 rounded border border-emerald-500/40 px-2.5 py-1 text-emerald-300 hover:bg-emerald-500/10"
                >
                  <Send className="h-3 w-3" /> Test
                </button>
                <button
                  onClick={async () => {
                    await api.deleteAlertChannel(ch.id);
                    await load();
                  }}
                  className="rounded border border-rose-500/30 px-2 py-1 text-rose-300 hover:bg-rose-500/10"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
