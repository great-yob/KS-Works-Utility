import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import DockApp from './widget/Dock.tsx';
import {applyInitialTheme} from './theme';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/500.css';
import '@fontsource/jetbrains-mono/600.css';
import './fonts.css';
import './index.css';

applyInitialTheme();

// 미니 위젯의 독 창은 같은 페이지를 ?view=dock으로 연다(electron-widget.ts).
const isDock = new URLSearchParams(window.location.search).get('view') === 'dock';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isDock ? <DockApp /> : <App />}
  </StrictMode>,
);
