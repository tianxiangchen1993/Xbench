import './styles.css';

import {Theme} from '@astryxdesign/core/theme';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';
import {StrictMode, useState} from 'react';
import {createRoot} from 'react-dom/client';

import {App} from './App';

export type ThemeMode = 'system' | 'light' | 'dark';

function readMode(): ThemeMode {
  const stored = window.localStorage.getItem('od-theme-mode');
  return stored === 'light' || stored === 'dark' || stored === 'system' ? stored : 'system';
}

function Root() {
  const [mode, setMode] = useState<ThemeMode>(readMode);
  const changeMode = (next: ThemeMode) => {
    window.localStorage.setItem('od-theme-mode', next);
    setMode(next);
  };
  return (
    <Theme theme={neutralTheme} mode={mode}>
      <App mode={mode} onModeChange={changeMode} />
    </Theme>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
