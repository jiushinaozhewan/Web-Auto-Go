/**
 * 新版 main.tsx - 使用 TailwindCSS + shadcn/ui
 */
import React from 'react';
import ReactDOM from 'react-dom/client';
import AppNew from './AppNew';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppNew />
  </React.StrictMode>,
);
