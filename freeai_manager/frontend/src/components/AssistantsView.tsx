import React, { useEffect, useState } from 'react';
import { Bot, Info, Plus, Trash2, Wrench } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { Assistant, Lang, Pool } from '../types';

export function AssistantsView({ lang }: { lang: Lang }) {
  const [assistants, setAssistants] = useState<Assistant[]>([]);
  const [pools, setPools] = useState<Pool[]>([]);
  const [editing, setEditing] = useState<Partial<Assistant> | null>(null);
  const [msg, setMsg] = useState('');

  const load = async () => {
    const [a, p] = await Promise.all([api.listAssistants(), api.listPools()]);
    setAssistants(a);
    setPools(p);
  };

  useEffect(() => {
    load().catch((e) => setMsg(String(e)));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing || !editing.name || (!editing.id && !editing.slug)) return;
    try {
      if (editing.id) {
        await api.updateAssistant(editing.id, editing);
      } else {
        await api.createAssistant({
          slug: editing.slug!,
          name: editing.name,
          description: editing.description || '',
          model_target: editing.model_target || 'auto:assist_fast',
          system_prompt: editing.system_prompt || '',
          temperature: editing.temperature ?? 0.3,
          max_tokens: editing.max_tokens ?? 512,
          expose_ha_tools: editing.expose_ha_tools ?? true,
          web_search_mode: editing.web_search_mode || 'auto',
        });
      }
      setEditing(null);
      setMsg('Assistant saved.');
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">{t(lang, 'assistants')}</h1>
          <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-400">
            <Info className="h-3.5 w-3.5 text-indigo-400" />
            {t(lang, 'assistantsHint')}
          </p>
        </div>
        <button
          onClick={() =>
            setEditing({
              slug: '',
              name: '',
              description: '',
              model_target: 'auto:assist_fast',
              system_prompt: 'You are a helpful Home Assistant voice and chat assistant.',
              temperature: 0.3,
              max_tokens: 512,
              expose_ha_tools: true,
              web_search_mode: 'auto',
              enabled: true,
            })
          }
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" />
          {t(lang, 'newAssistant')}
        </button>
      </div>

      {msg && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">{msg}</div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {assistants.map((a) => (
          <div key={a.id} className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5">
            <div>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="flex items-center gap-2 font-semibold text-white">
                    <Bot className="h-4 w-4 text-indigo-400" />
                    {a.name}
                  </h3>
                  <code className="text-xs text-indigo-300">assistant:{a.slug}</code>
                </div>
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-cyan-300">
                  {a.model_target}
                </span>
              </div>
              <p className="mt-2 line-clamp-3 text-xs text-slate-400">{a.system_prompt || a.description}</p>
              <div className="mt-3 flex flex-wrap gap-2 text-[11px] text-slate-300">
                <span className="rounded bg-slate-800 px-2 py-0.5">temp: {a.temperature}</span>
                <span className="rounded bg-slate-800 px-2 py-0.5">max_tokens: {a.max_tokens}</span>
                {a.expose_ha_tools && (
                  <span className="inline-flex items-center gap-1 rounded bg-violet-500/15 px-2 py-0.5 text-violet-300">
                    <Wrench className="h-3 w-3" /> HA Tools
                  </span>
                )}
                <span className="rounded bg-sky-500/15 px-2 py-0.5 text-sky-300">
                  {t(lang, 'webSearch')}: {a.web_search_mode || 'auto'}
                </span>
              </div>
            </div>
            <div className="mt-4 flex justify-end gap-2 border-t border-slate-800 pt-3">
              <button
                onClick={() => setEditing(a)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
              >
                Edit
              </button>
              <button
                onClick={async () => {
                  await api.deleteAssistant(a.id);
                  await load();
                }}
                className="rounded-lg border border-rose-500/30 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/10"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ))}
      </div>

      {editing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <form onSubmit={handleSave} className="w-full max-w-lg space-y-4 rounded-xl border border-slate-700 bg-slate-900 p-6">
            <h3 className="text-lg font-semibold text-white">{editing.id ? 'Edit Assistant' : t(lang, 'newAssistant')}</h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Name</label>
                <input
                  required
                  value={editing.name || ''}
                  onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Slug</label>
                <input
                  required
                  disabled={Boolean(editing.id)}
                  value={editing.slug || ''}
                  onChange={(e) => setEditing({ ...editing, slug: e.target.value })}
                  placeholder="e.g. jarvis_home"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-white disabled:opacity-50"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Routing Pool / Model</label>
              <select
                value={editing.model_target || 'auto:assist_fast'}
                onChange={(e) => setEditing({ ...editing, model_target: e.target.value })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                {pools.map((p) => (
                  <option key={p.id} value={p.slug}>
                    {p.name} ({p.slug})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">System Prompt</label>
              <textarea
                rows={4}
                value={editing.system_prompt || ''}
                onChange={(e) => setEditing({ ...editing, system_prompt: e.target.value })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-white"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Temperature ({editing.temperature ?? 0.3})</label>
                <input
                  type="range"
                  min={0}
                  max={1.5}
                  step={0.1}
                  value={editing.temperature ?? 0.3}
                  onChange={(e) => setEditing({ ...editing, temperature: Number(e.target.value) })}
                  className="w-full"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Max Tokens</label>
                <input
                  type="number"
                  min={64}
                  max={16384}
                  value={editing.max_tokens ?? 512}
                  onChange={(e) => setEditing({ ...editing, max_tokens: Number(e.target.value) })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={editing.expose_ha_tools ?? true}
                  onChange={(e) => setEditing({ ...editing, expose_ha_tools: e.target.checked })}
                />
                Expose Home Assistant Assist tools
              </label>
              <div className="flex items-center gap-2 text-xs">
                <span className="text-slate-400">{t(lang, 'webSearch')}:</span>
                <select
                  value={editing.web_search_mode || 'auto'}
                  onChange={(e) => setEditing({ ...editing, web_search_mode: e.target.value as Assistant['web_search_mode'] })}
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                >
                  <option value="off">off</option>
                  <option value="auto">auto</option>
                  <option value="always">always</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300"
              >
                {t(lang, 'cancel')}
              </button>
              <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white">
                {t(lang, 'save')}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
