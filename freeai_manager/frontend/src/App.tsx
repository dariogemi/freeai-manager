import React, { useState } from 'react';
import {
  Activity,
  Bell,
  Bot,
  Camera,
  KeyRound,
  Layers,
  MessageSquare,
  Settings,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { detectLang, t } from './i18n';
import type { Lang } from './types';
import { DashboardView } from './components/DashboardView';
import { ProvidersView } from './components/ProvidersView';
import { ImportExportView } from './components/ImportExportView';
import { PoolsModelsView } from './components/PoolsModelsView';
import { AssistantsView } from './components/AssistantsView';
import { PlaygroundView } from './components/PlaygroundView';
import { CamerasView } from './components/CamerasView';
import { AlertsWhatsAppView } from './components/AlertsWhatsAppView';
import { SettingsView } from './components/SettingsView';

type ViewKey = 'dashboard' | 'providers' | 'import' | 'pools' | 'assistants' | 'cameras' | 'alerts' | 'playground' | 'settings';

export default function App() {
  const [view, setView] = useState<ViewKey>('dashboard');
  const [lang, setLang] = useState<Lang>(detectLang);

  const handleLangChange = (next: Lang) => {
    setLang(next);
    localStorage.setItem('freeai_lang', next);
  };

  const navItems: Array<{ key: ViewKey; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { key: 'dashboard', label: t(lang, 'dashboard'), icon: Activity },
    { key: 'providers', label: t(lang, 'providers'), icon: KeyRound },
    { key: 'import', label: t(lang, 'importExport'), icon: UploadCloud },
    { key: 'pools', label: t(lang, 'pools'), icon: Layers },
    { key: 'assistants', label: t(lang, 'assistants'), icon: Bot },
    { key: 'cameras', label: t(lang, 'cameras'), icon: Camera },
    { key: 'alerts', label: t(lang, 'alertsWhatsapp'), icon: Bell },
    { key: 'playground', label: t(lang, 'playground'), icon: MessageSquare },
    { key: 'settings', label: t(lang, 'settings'), icon: Settings },
  ];

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100 lg:flex-row">
      <aside className="flex w-full shrink-0 flex-col border-b border-slate-800 bg-slate-900/90 lg:w-64 lg:border-b-0 lg:border-r">
        <div className="flex items-center justify-between px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-500 shadow-lg shadow-indigo-500/20">
              <Sparkles className="h-5 w-5 text-white" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">FreeAI Manager</div>
              <div className="text-[11px] text-slate-400">Home Assistant AI Hub</div>
            </div>
          </div>
          <button
            onClick={() => handleLangChange(lang === 'en' ? 'es' : 'en')}
            className="rounded border border-slate-700 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-300 hover:bg-slate-800"
          >
            {lang}
          </button>
        </div>

        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 lg:flex-col lg:pb-5">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = view === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setView(item.key)}
                className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-400 hover:bg-slate-800 hover:text-slate-100'
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="mt-auto hidden border-t border-slate-800 px-5 py-3 text-[11px] text-slate-500 lg:block">
          Frigate Vision · Smart Alerts · WhatsApp Bridge
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-5 lg:p-8">
        <div className="mx-auto max-w-7xl">
          {view === 'dashboard' && <DashboardView lang={lang} />}
          {view === 'providers' && <ProvidersView lang={lang} />}
          {view === 'import' && <ImportExportView lang={lang} />}
          {view === 'pools' && <PoolsModelsView lang={lang} />}
          {view === 'assistants' && <AssistantsView lang={lang} />}
          {view === 'cameras' && <CamerasView lang={lang} />}
          {view === 'alerts' && <AlertsWhatsAppView lang={lang} />}
          {view === 'playground' && <PlaygroundView lang={lang} />}
          {view === 'settings' && <SettingsView lang={lang} onLangChange={handleLangChange} />}
        </div>
      </main>
    </div>
  );
}
