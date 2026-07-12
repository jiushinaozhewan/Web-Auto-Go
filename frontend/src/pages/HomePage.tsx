/**
 * 首页
 */
import { Link } from 'react-router-dom';
import { Database, FileText, Play } from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { useSites } from '@/hooks/use-sites';
import { useLogs } from '@/hooks/use-logs';
import { formatBackendDateTime } from '@/lib/datetime';

export function HomePage() {
  const { data: sitesData, isLoading: sitesLoading } = useSites();
  const { data: logsData, isLoading: logsLoading } = useLogs({ limit: 10 });

  const enabledSites = sitesData?.data?.filter((s) => s.enabled) || [];
  const recentLogs = logsData?.data?.slice(0, 5) || [];

  // 加载状态
  if (sitesLoading || logsLoading) {
    return (
      <div>
        <Header title="欢迎使用 Web Auto Go" description="网页自动化管理系统" />
        <div className="p-6">
          <div className="text-center py-12 text-muted-foreground">加载中...</div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <Header title="欢迎使用 Web Auto Go" description="网页自动化管理系统" />

      <div className="p-6">
        {/* 统计卡片 */}
        <div className="grid gap-4 md:grid-cols-3 mb-6">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">总站点数</CardTitle>
              <Database className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{sitesData?.total || 0}</div>
              <p className="text-xs text-muted-foreground">启用中：{enabledSites.length}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">执行日志</CardTitle>
              <FileText className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{logsData?.total || 0}</div>
              <p className="text-xs text-muted-foreground">总执行次数</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">成功率</CardTitle>
              <Play className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {logsData?.data?.length
                  ? Math.round(
                      (logsData.data.filter((l) => l.status === 'success').length /
                        logsData.data.length) *
                        100,
                    )
                  : 0}
                %
              </div>
              <p className="text-xs text-muted-foreground">最近执行</p>
            </CardContent>
          </Card>
        </div>

        {/* 最近日志 */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle>最近执行</CardTitle>
                <CardDescription>最近 5 条执行日志</CardDescription>
              </div>
              <Link to="/logs">
                <Button variant="outline" size="sm">
                  查看全部
                </Button>
              </Link>
            </div>
          </CardHeader>
          <CardContent>
            {recentLogs.length > 0 ? (
              <div className="space-y-3">
                {recentLogs.map((log) => (
                  <div
                    key={log.id}
                    className="flex items-center justify-between border-b pb-3 last:border-0"
                  >
                    <div>
                      <p className="font-medium">{log.site_name}</p>
                      <p className="text-sm text-muted-foreground">
                        {formatBackendDateTime(log.created_at)}
                      </p>
                    </div>
                    <div>
                      <span
                        className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          log.status === 'success'
                            ? 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300'
                            : 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300'
                        }`}
                      >
                        {log.status === 'success' ? '成功' : '失败'}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-center py-8 text-muted-foreground">暂无执行记录</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
