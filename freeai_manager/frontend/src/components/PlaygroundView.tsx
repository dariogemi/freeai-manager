import React, { useEffect, useState } from 'react';
import { ImagePlus, Send, X } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import type { Assistant, Lang, Pool } from '../types';

interface ChatItem {
  role: 'user' | 'assistant';
  content: string;
  meta?: { provider_id: string; model_id: string; key_label: string; latency_ms: number; attempts: number };
}

export function PlaygroundView({ lang }: { lang: Lang }) {
  const [pools, setPools] = useState<Pool[]>([]);
  const [assistants, setAssistants] = useState<Assistant[]>([]);
  const [target, setTarget] = useState('auto');
  const [prompt, setPrompt] = useState('');
  const [imageData, setImageData] = useState('');
  const [messages, setMessages] = useState<ChatItem[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    Promise.all([api.listPools(), api.listAssistants()])
      .then(([p, a]) => {
        setPools(p);
        setAssistants(a);
      })
      .catch(() => {});
  }, []);

  const handleImagePick = (file: File | null) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setImageData(reader.result);
        setTarget('auto:vision');
      }
    };
    reader.readAsDataURL(file);
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || sending) return;
    setSending(true);
    setError('');
    const nextUser: ChatItem = { role: 'user', content: prompt.trim() };
    const updated = [...messages, nextUser];
    setMessages(updated);
    setPrompt('');
    try {
      const res = await api.playgroundChat({
        model: target,
        messages: updated.map((m) => ({ role: m.role, content: m.content })),
        image_data_url: imageData,
      });
      setMessages([...updated, { role: 'assistant', content: res.reply, meta: res.meta }]);
      setImageData('');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-white">{t(lang, 'playground')}</h1>
        <select
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
        >
          <optgroup label="Pools">
            {pools.map((p) => (
              <option key={p.id} value={p.slug}>
                {p.name} ({p.slug})
              </option>
            ))}
          </optgroup>
          <optgroup label="Assistants">
            {assistants.map((a) => (
              <option key={a.id} value={`assistant:${a.slug}`}>
                {a.name} (assistant:{a.slug})
              </option>
            ))}
          </optgroup>
        </select>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm text-rose-300">{error}</div>
      )}

      <div className="flex-1 space-y-3 overflow-y-auto rounded-xl border border-slate-800 bg-slate-900/60 p-4">
        {messages.length === 0 ? (
          <p className="text-sm text-slate-500">Test text prompts or attach a camera snapshot to verify failover routing and latency.</p>
        ) : (
          messages.map((m, idx) => (
            <div key={idx} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
              <div
                className={`max-w-2xl whitespace-pre-wrap rounded-xl px-4 py-2.5 text-sm ${
                  m.role === 'user' ? 'bg-indigo-600 text-white' : 'border border-slate-700 bg-slate-950 text-slate-100'
                }`}
              >
                {m.content}
              </div>
              {m.meta && (
                <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-400">
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">
                    {m.meta.provider_id} / {m.meta.model_id}
                  </span>
                  <span>key: {m.meta.key_label || 'default'}</span>
                  <span>{Math.round(m.meta.latency_ms)} ms</span>
                  <span>{m.meta.attempts} attempt(s)</span>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {imageData && (
        <div className="flex items-center gap-3 rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-2 text-xs text-cyan-200">
          <img src={imageData} alt="preview" className="h-12 w-12 rounded object-cover" />
          <span className="flex-1">Image attached (routed via auto:vision)</span>
          <button onClick={() => setImageData('')} className="text-cyan-300 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      <form onSubmit={handleSend} className="flex gap-2">
        <label
          title={t(lang, 'attachImage')}
          className="inline-flex cursor-pointer items-center justify-center rounded-lg border border-slate-700 bg-slate-900 px-3 text-slate-300 hover:bg-slate-800"
        >
          <ImagePlus className="h-5 w-5" />
          <input type="file" accept="image/*" className="hidden" onChange={(e) => handleImagePick(e.target.files?.[0] ?? null)} />
        </label>
        <input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Ask something or describe the attached image..."
          className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={sending || !prompt.trim()}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          <Send className="h-4 w-4" />
          {t(lang, 'send')}
        </button>
      </form>
    </div>
  );
}
