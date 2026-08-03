/**
 * Sidebar 组件 - 应用侧边栏
 *
 * 显示导航菜单、Logo、主题切换等。
 */
import { Link, useLocation } from 'react-router-dom';
import { Bot, Home, Database, FileText, Moon, Stethoscope, Sun, Workflow } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useTheme } from '@/components/theme-provider';
import { cn } from '@/lib/utils';

const navigation = [
  { name: '首页', href: '/', icon: Home },
  { name: '站点管理', href: '/sites', icon: Database },
  { name: '执行日志', href: '/logs', icon: FileText },
  { name: 'Ai配置', href: '/settings', icon: Bot },
  { name: '动作管理', href: '/actions', icon: Workflow },
  { name: '诊断报告', href: '/diagnosis-reports', icon: Stethoscope },
];

export function Sidebar() {
  const location = useLocation();
  const { theme, setTheme } = useTheme();

  return (
    <div className="flex shrink-0 flex-col border-b bg-card md:h-full md:w-64 md:border-b-0 md:border-r">
      {/* Logo */}
      <div className="flex h-14 items-center border-b px-4 md:h-16 md:px-6">
        <h1 className="text-xl font-bold">Web Auto Go</h1>
      </div>

      {/* Navigation */}
      <nav className="flex gap-1 overflow-x-auto px-3 py-2 md:flex-1 md:flex-col md:space-y-1 md:overflow-x-visible md:py-4">
        {navigation.map((item) => {
          const isActive = location.pathname === item.href;
          const Icon = item.icon;

          return (
            <Link
              key={item.name}
              to={item.href}
              className={cn(
                'flex shrink-0 items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-primary text-primary-foreground'
                  : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
              )}
            >
              <Icon className="h-5 w-5" />
              {item.name}
            </Link>
          );
        })}
      </nav>

      {/* Theme Toggle */}
      <div className="hidden border-t p-4 md:block">
        <Button
          variant="outline"
          size="sm"
          className="w-full"
          onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
        >
          {theme === 'dark' ? (
            <>
              <Sun className="h-4 w-4 mr-2" />
              切换到亮色模式
            </>
          ) : (
            <>
              <Moon className="h-4 w-4 mr-2" />
              切换到暗色模式
            </>
          )}
        </Button>
      </div>
    </div>
  );
}
