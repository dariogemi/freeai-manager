import React, { useEffect, useState } from 'react';
import { Bell, Camera, Play, Plus, RefreshCw, Trash2, Upload, X } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import { compressImageFileToDataUrl } from '../imageUtils';
import type { AlertChannel, AppSettings, CameraRule, Lang, VisionEvent } from '../types';

function severityPill(sev: string): string {
  if (sev === 'high') return 'bg-rose-500/20 text-rose-300 border-rose-500/40';
  if (sev === 'medium') return 'bg-amber-500/20 text-amber-300 border-amber-500/40';
  return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
}

export function CamerasView({ lang }: { lang: Lang }) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [haCams, setHaCams] = useState<Array<{ entity_id: string; name: string; state: string }>>([]);
  const [frigateInfo, setFrigateInfo] = useState<{ ok: boolean; version?: string; cameras?: string[]; error?: string }>({ ok: false });
  const [rules, setRules] = useState<CameraRule[]>([]);
  const [channels, setChannels] = useState<AlertChannel[]>([]);
  const [events, setEvents] = useState<VisionEvent[]>([]);
  const [alertsOnly, setAlertsOnly] = useState(false);
  const [severityFilter, setSeverityFilter] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);

  // Rule modal
  const [showRuleModal, setShowRuleModal] = useState(false);
  const [newRule, setNewRule] = useState<Partial<CameraRule>>({
    name: '',
    source_type: 'frigate',
    frigate_camera: '',
    camera_entity: '',
    frigate_label: 'person',
    frigate_zone: '',
    prompt: 'Describe concisely what is happening. Alert only if a person or unusual activity is near the door.',
    pool_slug: 'auto:vision',
    min_severity: 'medium',
    cooldown_sec: 60,
    schedule_start: '',
    schedule_end: '',
    alert_channel_ids: [],
    enabled: true,
  });

  // Analyze now modal
  const [showAnalyzeModal, setShowAnalyzeModal] = useState(false);
  const [anSource, setAnSource] = useState<'frigate' | 'ha_camera' | 'upload'>('ha_camera');
  const [anCam, setAnCam] = useState('');
  const [anImage, setAnImage] = useState('');
  const [anPrompt, setAnPrompt] = useState('Describe what you see and flag anything unusual.');
  const [anChannelId, setAnChannelId] = useState<number | ''>('');

  const loadAll = async () => {
    const [s, cams, r, ch, ev] = await Promise.all([
      api.getSettings(),
      api.listVisionCameras(),
      api.listCameraRules(),
      api.listAlertChannels(),
      api.listVisionTimeline({ alerts_only: alertsOnly, severity: severityFilter }),
    ]);
    setSettings(s);
    setHaCams(cams.ha_cameras);
    setFrigateInfo(cams.frigate);
    setRules(r);
    setChannels(ch);
    setEvents(ev);
  };

  useEffect(() => {
    loadAll().catch((e) => setMsg(String(e)));
  }, [alertsOnly, severityFilter]);

  const handleSaveRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRule.name?.trim()) return;
    try {
      await api.createCameraRule({
        ...newRule,
        name: newRule.name.trim(),
        camera_entity: newRule.camera_entity || newRule.frigate_camera || '',
      });
      setShowRuleModal(false);
      setMsg('Camera rule created.');
      await loadAll();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleAnalyzeNow = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg('');
    try {
      const ev = await api.analyzeCamera({
        source_type: anSource,
        camera_ref: anCam,
        image_data_url: anSource === 'upload' ? anImage : '',
        prompt: anPrompt,
        pool_slug: 'auto:vision',
        min_severity: 'low',
        alert_channel_ids: anChannelId ? [Number(anChannelId)] : [],
        force_alert: Boolean(anChannelId),
      });
      setShowAnalyzeModal(false);
      setAnImage('');
      setMsg(`Analyzed: ${ev.title} (${ev.severity})${ev.alert_sent ? ' · Alert sent!' : ''}`);
      await loadAll();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const toggleRuleChannel = (cid: number) => {
    const cur = newRule.alert_channel_ids || [];
    setNewRule({
      ...newRule,
      alert_channel_ids: cur.includes(cid) ? cur.filter((x) => x !== cid) : [...cur, cid],
    });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">{t(lang, 'cameras')}</h1>
          <p className="text-xs text-slate-400">
            Frigate:{' '}
            {frigateInfo.ok ? (
              <span className="text-emerald-400">connected v{frigateInfo.version} ({frigateInfo.cameras?.length || 0} cams)</span>
            ) : (
              <span className="text-amber-400">not reachable</span>
            )}{' '}
            · HA Cameras: {haCams.length}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => setShowAnalyzeModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-cyan-500"
          >
            <Camera className="h-4 w-4" /> Analyze Now
          </button>
          <button
            onClick={() => setShowRuleModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" /> New Rule
          </button>
          <button
            onClick={() => loadAll()}
            className="rounded-lg border border-slate-700 bg-slate-900 p-2 text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      {/* Frigate auto-poller bar */}
      {settings && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/80 px-5 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-slate-400">Frigate URL:</span>
            <input
              value={settings.frigate_url}
              onChange={(e) => setSettings({ ...settings, frigate_url: e.target.value })}
              className="w-64 rounded border border-slate-700 bg-slate-950 px-2.5 py-1 font-mono text-white"
            />
            <button
              onClick={async () => {
                await api.updateSettings({ frigate_url: settings.frigate_url });
                const info = await api.testFrigate(settings.frigate_url);
                setFrigateInfo(info);
                setMsg(info.ok ? `Frigate OK v${info.version} (${info.cameras?.length || 0} cams)` : `Frigate error: ${info.error}`);
              }}
              className="rounded bg-slate-800 px-2.5 py-1 text-slate-200 hover:bg-slate-700"
            >
              Save &amp; Test
            </button>
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-slate-200">
            <input
              type="checkbox"
              checked={settings.frigate_poll_enabled}
              onChange={async (e) => {
                const upd = await api.updateSettings({ frigate_poll_enabled: e.target.checked });
                setSettings(upd);
              }}
            />
            Auto-analyze Frigate events (Pi 5 capped)
          </label>
        </div>
      )}

      {/* Camera Rules */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {rules.length === 0 ? (
          <div className="col-span-full rounded-xl border border-dashed border-slate-700 p-6 text-center text-sm text-slate-400">
            No camera rules yet. Create a rule or click <strong>Analyze Now</strong> to test any camera or uploaded snapshot.
          </div>
        ) : (
          rules.map((r) => (
            <div key={r.id} className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-white">{r.name}</h3>
                  <div className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-cyan-300">
                      {r.source_type}: {r.frigate_camera || r.camera_entity || 'any'}
                    </span>
                    {r.frigate_label && <span className="rounded bg-violet-500/15 px-2 py-0.5 text-violet-300">{r.frigate_label}</span>}
                    <span className={`rounded-full border px-2 py-0.5 ${severityPill(r.min_severity)}`}>min: {r.min_severity}</span>
                    {r.schedule_start && r.schedule_end && (
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-300">
                        {r.schedule_start}–{r.schedule_end}
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex gap-1">
                  <button
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const ev = await api.runCameraRule(r.id);
                        setMsg(`Rule ran: ${ev.title} (${ev.severity})${ev.alert_sent ? ' · Alert sent!' : ''}`);
                        await loadAll();
                      } catch (e) {
                        setMsg(e instanceof Error ? e.message : String(e));
                      } finally {
                        setBusy(false);
                      }
                    }}
                    disabled={busy}
                    className="rounded border border-cyan-500/40 px-2 py-1 text-xs text-cyan-300 hover:bg-cyan-500/10"
                    title="Run now"
                  >
                    <Play className="h-3.5 w-3.5" />
                  </button>
                  <button
                    onClick={async () => {
                      await api.deleteCameraRule(r.id);
                      await loadAll();
                    }}
                    className="rounded border border-rose-500/30 px-2 py-1 text-xs text-rose-300 hover:bg-rose-500/10"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
              <p className="mt-2 line-clamp-2 text-xs text-slate-400">{r.prompt || 'Default security vision prompt'}</p>
              <div className="mt-3 flex items-center justify-between text-[11px] text-slate-500">
                <span>cooldown {r.cooldown_sec}s · {r.alert_channel_ids.length} alert channel(s)</span>
                <label className="flex cursor-pointer items-center gap-1.5 text-slate-300">
                  <input
                    type="checkbox"
                    checked={r.enabled}
                    onChange={async (e) => {
                      await api.updateCameraRule(r.id, { enabled: e.target.checked });
                      await loadAll();
                    }}
                  />
                  Enabled
                </label>
              </div>
            </div>
          ))
        )}
      </div>

      {/* Visual Timeline */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-white">Visual Timeline ({events.length})</h2>
          <div className="flex items-center gap-2 text-xs">
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white"
            >
              <option value="">All Severities</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            <label className="flex cursor-pointer items-center gap-1.5 rounded bg-slate-800 px-2.5 py-1 text-slate-200">
              <input type="checkbox" checked={alertsOnly} onChange={(e) => setAlertsOnly(e.target.checked)} />
              Alerts only
            </label>
          </div>
        </div>

        {events.length === 0 ? (
          <p className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center text-sm text-slate-500">
            No analyzed camera events yet.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {events.map((ev) => (
              <div key={ev.id} className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/80">
                {ev.snapshot_filename && (
                  <img
                    src={`./api/vision/snapshots/${encodeURIComponent(ev.snapshot_filename)}`}
                    alt={ev.title}
                    className="h-44 w-full object-cover"
                  />
                )}
                <div className="space-y-2 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-white">{ev.title}</h3>
                      <div className="text-[11px] text-slate-400">
                        {ev.camera_name} · {new Date(ev.created_at * 1000).toLocaleString()}
                      </div>
                    </div>
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] uppercase ${severityPill(ev.severity)}`}>
                      {ev.severity}
                    </span>
                  </div>
                  <p className="text-xs text-slate-300">{ev.summary}</p>
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[10px] text-slate-500">
                    <div className="flex flex-wrap gap-1">
                      {ev.alert_sent && (
                        <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                          <Bell className="h-3 w-3" /> Alert sent
                        </span>
                      )}
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">
                        {ev.provider_id} / {ev.model_id}
                      </span>
                      <span>{Math.round(ev.latency_ms)} ms</span>
                    </div>
                    <button
                      onClick={async () => {
                        await api.deleteVisionEvent(ev.id);
                        await loadAll();
                      }}
                      className="text-slate-500 hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Create Rule Modal */}
      {showRuleModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <form onSubmit={handleSaveRule} className="w-full max-w-lg space-y-3 rounded-xl border border-slate-700 bg-slate-900 p-6 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">New Camera Vision Rule</h3>
              <button type="button" onClick={() => setShowRuleModal(false)} className="text-slate-400 hover:text-white"><X className="h-5 w-5" /></button>
            </div>
            <input
              required
              placeholder="Rule name (e.g. Front Door Person)"
              value={newRule.name || ''}
              onChange={(e) => setNewRule({ ...newRule, name: e.target.value })}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={newRule.source_type}
                onChange={(e) => setNewRule({ ...newRule, source_type: e.target.value as 'frigate' | 'ha_camera' })}
                className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="frigate">Frigate Event</option>
                <option value="ha_camera">Home Assistant Camera</option>
              </select>
              {newRule.source_type === 'frigate' ? (
                <input
                  list="frigate-cams-list"
                  placeholder="Frigate camera name"
                  value={newRule.frigate_camera || ''}
                  onChange={(e) => setNewRule({ ...newRule, frigate_camera: e.target.value })}
                  className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              ) : (
                <select
                  value={newRule.camera_entity || ''}
                  onChange={(e) => setNewRule({ ...newRule, camera_entity: e.target.value })}
                  className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">Select camera...</option>
                  {haCams.map((c) => (
                    <option key={c.entity_id} value={c.entity_id}>{c.name}</option>
                  ))}
                </select>
              )}
              <datalist id="frigate-cams-list">
                {(frigateInfo.cameras || []).map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="Frigate label (e.g. person, car)"
                value={newRule.frigate_label || ''}
                onChange={(e) => setNewRule({ ...newRule, frigate_label: e.target.value })}
                className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="Zone (optional)"
                value={newRule.frigate_zone || ''}
                onChange={(e) => setNewRule({ ...newRule, frigate_zone: e.target.value })}
                className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <textarea
              rows={3}
              value={newRule.prompt || ''}
              onChange={(e) => setNewRule({ ...newRule, prompt: e.target.value })}
              className="w-full rounded border border-slate-700 bg-slate-950 p-2.5 text-white"
            />
            <div className="grid grid-cols-3 gap-2">
              <select
                value={newRule.min_severity}
                onChange={(e) => setNewRule({ ...newRule, min_severity: e.target.value as 'low' | 'medium' | 'high' })}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-2 text-white"
              >
                <option value="low">min: low</option>
                <option value="medium">min: medium</option>
                <option value="high">min: high</option>
              </select>
              <input
                placeholder="Start HH:MM"
                value={newRule.schedule_start || ''}
                onChange={(e) => setNewRule({ ...newRule, schedule_start: e.target.value })}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-2 text-white"
              />
              <input
                placeholder="End HH:MM"
                value={newRule.schedule_end || ''}
                onChange={(e) => setNewRule({ ...newRule, schedule_end: e.target.value })}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-2 text-white"
              />
            </div>
            {channels.length > 0 && (
              <div>
                <div className="mb-1 text-slate-400">Alert Channels:</div>
                <div className="flex flex-wrap gap-2">
                  {channels.map((ch) => (
                    <label key={ch.id} className="inline-flex cursor-pointer items-center gap-1 rounded bg-slate-800 px-2 py-1 text-slate-200">
                      <input
                        type="checkbox"
                        checked={(newRule.alert_channel_ids || []).includes(ch.id)}
                        onChange={() => toggleRuleChannel(ch.id)}
                      />
                      {ch.name} ({ch.channel_type})
                    </label>
                  ))}
                </div>
              </div>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowRuleModal(false)} className="rounded border border-slate-700 px-3 py-1.5 text-slate-300">Cancel</button>
              <button type="submit" className="rounded bg-indigo-600 px-4 py-1.5 font-medium text-white">Save Rule</button>
            </div>
          </form>
        </div>
      )}

      {/* Analyze Now Modal */}
      {showAnalyzeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <form onSubmit={handleAnalyzeNow} className="w-full max-w-md space-y-3 rounded-xl border border-slate-700 bg-slate-900 p-6 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">Analyze Snapshot Now</h3>
              <button type="button" onClick={() => setShowAnalyzeModal(false)} className="text-slate-400 hover:text-white"><X className="h-5 w-5" /></button>
            </div>
            <select
              value={anSource}
              onChange={(e) => setAnSource(e.target.value as 'frigate' | 'ha_camera' | 'upload')}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            >
              <option value="ha_camera">Home Assistant Camera</option>
              <option value="frigate">Frigate Live Camera</option>
              <option value="upload">Upload Image</option>
            </select>
            {anSource === 'upload' ? (
              <label className="flex cursor-pointer items-center justify-center gap-2 rounded border border-dashed border-slate-600 p-4 text-slate-300 hover:border-cyan-500">
                <Upload className="h-4 w-4" />
                {anImage ? 'Image loaded' : 'Choose image file...'}
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = '';
                    if (!f) return;
                    compressImageFileToDataUrl(f, 1280, 0.82)
                      .then((url) => setAnImage(url))
                      .catch((err) => setMsg(err instanceof Error ? err.message : String(err)));
                  }}
                />
              </label>
            ) : anSource === 'ha_camera' ? (
              <select value={anCam} onChange={(e) => setAnCam(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white">
                <option value="">Select HA camera...</option>
                {haCams.map((c) => (
                  <option key={c.entity_id} value={c.entity_id}>{c.name} ({c.entity_id})</option>
                ))}
              </select>
            ) : (
              <input
                list="frigate-cams-list"
                placeholder="Frigate camera name"
                value={anCam}
                onChange={(e) => setAnCam(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            )}
            <textarea rows={3} value={anPrompt} onChange={(e) => setAnPrompt(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 p-2.5 text-white" />
            {channels.length > 0 && (
              <select
                value={anChannelId}
                onChange={(e) => setAnChannelId(e.target.value ? Number(e.target.value) : '')}
                className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="">No alert dispatch (timeline only)</option>
                {channels.map((ch) => (
                  <option key={ch.id} value={ch.id}>Send alert via: {ch.name}</option>
                ))}
              </select>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowAnalyzeModal(false)} className="rounded border border-slate-700 px-3 py-1.5 text-slate-300">Cancel</button>
              <button type="submit" disabled={busy} className="rounded bg-cyan-600 px-4 py-1.5 font-medium text-white disabled:opacity-50">
                {busy ? 'Analyzing...' : 'Analyze'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
