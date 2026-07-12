/**
 * AppLayout 组件 - 应用主布局
 *
 * 包含侧边栏和主内容区域。
 */
import { ReactNode } from 'react';
import { Sidebar } from './Sidebar';

interface AppLayoutProps {
  children: ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  return (
    <div className="flex min-h-screen flex-col overflow-hidden md:h-screen md:flex-row">
      <Sidebar />
      <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
    </div>
  );
}
