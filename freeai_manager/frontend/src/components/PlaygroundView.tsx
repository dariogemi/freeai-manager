import React, { useEffect, useState } from 'react';
import { Globe, ImagePlus, Send, X } from 'lucide-react';
import { api } from '../api';
import { t } from '../i18n';
import { compressImageFileToDataUrl, estimateDataUrlBytes } from '../imageUtils';
import type { Assistant, Lang, Pool } from '../types';

interface ChatItem {
  role: 'user' | 'assistant';
  content: string;
  imagePreviewUrl?: string;
  meta?: {
    provider_id: string;
    model_id: string;
    key_label: string;
    latency_ms: number;
    attempts: number;
    category?: string;
    web_search_used?: boolean;
    web_sources?: Array<{ title: string; url: string; snippet?: string }>;
  };
}

export function PlaygroundView({ lang }: { lang: Lang }) {
  const [pools, setPools] = useState<Pool[]>([]);
  const [assistants, setAssistants] = useState<Assistant[]>([]);
  const [target, setTarget] = useState('auto');
  const [webMode, setWebMode] = useState<'off' | 'auto' | 'always'>('auto');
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

  const handleImagePick = async (file: File | null) => {
    if (!file) return;
    setError('');
    try {
      const dataUrl = await compressImageFileToDataUrl(file, 1280, 0.82);
      setImageData(dataUrl);
      setTarget('auto:vision');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = prompt.trim();
    if ((!trimmed && !imageData) || sending) return;
    const effectiveText = trimmed || 'Describe this image.';
    setSending(true);
    setError('');
    const prevMessages = messages;
    const nextUser: ChatItem = {
      role: 'user',
      content: effectiveText,
      imagePreviewUrl: imageData || undefined,
    };
    const updated = [...prevMessages, nextUser];
    setMessages(updated);
    setPrompt('');
    try {
      const res = await api.playgroundChat({
        model: target,
        messages: updated.map((m) => ({ role: m.role, content: m.content })),
        image_data_url: imageData,
        web_search: webMode,
      });
      setMessages([...updated, { role: 'assistant', content: res.reply, meta: res.meta }]);
      setImageData('');
    } catch (err) {
      setMessages(prevMessages);
      setPrompt(trimmed);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-white">{t(lang, 'playground')}</h1>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs">
            <Globe className="h-3.5 w-3.5 text-sky-400" />
            {(['off', 'auto', 'always'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setWebMode(mode)}
                className={`rounded px-2 py-0.5 capitalize ${
                  webMode === mode ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-white'
                }`}
              >
                {mode}
              </button>
            ))}
          </div>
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
                {m.imagePreviewUrl && (
                  <img
                    src={m.imagePreviewUrl}
                    alt="attached"
                    className="mb-2 max-h-48 rounded-lg border border-white/15 object-contain"
                  />
                )}
                {m.content}
              </div>
              {m.meta && (
                <div className="mt-1 space-y-1">
                  <div className="flex flex-wrap gap-2 text-[11px] text-slate-400">
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">
                      {m.meta.provider_id} / {m.meta.model_id}
                    </span>
                    {m.meta.category && (
                      <span className="rounded bg-fuchsia-500/15 px-1.5 py-0.5 text-fuchsia-300">{m.meta.category}</span>
                    )}
                    {m.meta.web_search_used && (
                      <span className="inline-flex items-center gap-1 rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">
                        <Globe className="h-3 w-3" /> Web grounded
                      </span>
                    )}
                    <span>key: {m.meta.key_label || 'default'}</span>
                    <span>{Math.round(m.meta.latency_ms)} ms</span>
                    <span>{m.meta.attempts} attempt(s)</span>
                  </div>
                  {m.meta.web_sources && m.meta.web_sources.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      {m.meta.web_sources.slice(0, 4).map((s, si) => (
                        <a
                          key={si}
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-sky-300 hover:border-sky-500"
                        >
                          [{si + 1}] {s.title.slice(0, 42)}
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {imageData && (
        <div className="flex items-center gap-3 rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-2 text-xs text-cyan-200">
          <img src={imageData} alt="preview" className="h-12 w-12 rounded object-cover" />
          <span className="flex-1">
            Image attached ({Math.max(1, Math.round(estimateDataUrlBytes(imageData) / 1024))} KB · routed via {target})
          </span>
          <button type="button" onClick={() => setImageData('')} className="text-cyan-300 hover:text-white">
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
          <input
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              e.target.value = '';
              void handleImagePick(f);
            }}
          />
        </label>
        <input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Ask something or describe the attached image..."
          className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={sending || (!prompt.trim() && !imageData)}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          <Send className="h-4 w-4" />
          {t(lang, 'send')}
        </button>
      </form>
    </div>
  );
}
