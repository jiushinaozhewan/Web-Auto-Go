/**
 * 新版日志页面
 *
 * 使用 shadcn/ui + TanStack Query 重构的执行日志页面。
 */
import { useState } from 'react';
import { Trash2, Download, Search } from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useLogs, useDeleteLog, useDeleteAllLogs } from '@/hooks/use-logs';
import { cn } from '@/lib/utils';
import { formatBackendDateTime } from '@/lib/datetime';
import { toast } from 'sonner';

export function LogsPageNew() {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const { data: logsData, isLoading, error } = useLogs();
  const deleteLog = useDeleteLog();
  const deleteAllLogs = useDeleteAllLogs();

  const handleDelete = (logId: number) => {
    if (confirm('确定要删除这条日志吗？')) {
      deleteLog.mutate(logId, {
        onSuccess: () => toast.success('日志删除成功'),
        onError: () => toast.error('删除失败'),
      });
    }
  };

  const handleDeleteAll = () => {
    if (confirm('确定要清空所有日志吗？此操作不可恢复！')) {
      deleteAllLogs.mutate(undefined, {
        onSuccess: () => toast.success('所有日志已清空'),
        onError: () => toast.error('清空失败'),
      });
    }
  };

  const filteredLogs =
    logsData?.data?.filter((log) => {
      const matchesSearch = log.site_name.toLowerCase().includes(searchTerm.toLowerCase());
      const matchesStatus = statusFilter === 'all' || log.status === statusFilter;
      return matchesSearch && matchesStatus;
    }) || [];

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'success':
        return 'text-green-600 bg-green-50 dark:bg-green-950';
      case 'error':
        return 'text-red-600 bg-red-50 dark:bg-red-950';
      case 'cancelled':
        return 'text-gray-600 bg-gray-50 dark:bg-gray-950';
      default:
        return 'text-blue-600 bg-blue-50 dark:bg-blue-950';
    }
  };

  const getStatusText = (status: string) => {
    switch (status) {
      case 'success':
        return '成功';
      case 'error':
        return '失败';
      case 'cancelled':
        return '已取消';
      case 'running':
        return '运行中';
      default:
        return status;
    }
  };

  const getExecutionResults = (log: any) => {
    if (Array.isArray(log.execution_results)) return log.execution_results;
    if (log.execution_result) return [log.execution_result];
    return [];
  };

  return (
    <div>
      <Header
        title="执行日志"
        description="查看所有站点的执行历史记录"
        actions={
          <Button
            variant="destructive"
            onClick={handleDeleteAll}
            disabled={!logsData?.data || logsData.data.length === 0}
          >
            <Trash2 className="h-4 w-4 mr-2" />
            清空日志
          </Button>
        }
      />

      <div className="p-6">
        {/* 搜索栏 */}
        <div className="mb-6 flex items-center gap-4">
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="搜索站点名称..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-9"
            />
          </div>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="flex h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
          >
            <option value="all">全部状态</option>
            <option value="success">成功</option>
            <option value="error">失败</option>
            <option value="running">运行中</option>
            <option value="cancelled">已取消</option>
          </select>
        </div>

        {!isLoading && !error && (
          <div className="mb-4 text-sm text-muted-foreground">共 {filteredLogs.length} 条</div>
        )}

        {isLoading && (
          <div className="text-center py-12">
            <p className="text-muted-foreground">加载中...</p>
          </div>
        )}

        {error && (
          <Card className="border-destructive">
            <CardHeader>
              <CardTitle className="text-destructive">加载失败</CardTitle>
              <CardDescription>
                {error instanceof Error ? error.message : '未知错误'}
              </CardDescription>
            </CardHeader>
          </Card>
        )}

        {!isLoading && !error && filteredLogs.length === 0 && (
          <Card>
            <CardContent className="pt-6 text-center text-muted-foreground">
              {searchTerm ? '没有找到匹配的日志' : '暂无执行日志'}
            </CardContent>
          </Card>
        )}

        {filteredLogs.length > 0 && (
          <div className="space-y-4">
            {filteredLogs.map((log) => (
              <Card key={log.id}>
                <CardHeader>
                  <div className="flex items-start justify-between">
                    <div className="flex-1">
                      <div className="flex items-center gap-3">
                        <CardTitle className="text-base">{log.site_name}</CardTitle>
                        <span
                          className={cn(
                            'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium',
                            getStatusColor(log.status),
                          )}
                        >
                          {getStatusText(log.status)}
                        </span>
                      </div>
                      <CardDescription className="mt-1">
                        {formatBackendDateTime(log.created_at)} · 耗时 {log.duration} 秒
                      </CardDescription>
                    </div>
                    <div className="flex items-center gap-2">
                      {log.artifacts?.trace && (
                        <Button size="sm" variant="outline" asChild>
                          <a href={log.artifacts.trace} target="_blank" rel="noreferrer">
                            <Download className="h-3 w-3 mr-1" />
                            下载 Trace
                          </a>
                        </Button>
                      )}
                      {log.artifacts?.screenshot && (
                        <Button size="sm" variant="outline" asChild>
                          <a href={log.artifacts.screenshot} target="_blank" rel="noreferrer">
                            <Download className="h-3 w-3 mr-1" />
                            下载 截图
                          </a>
                        </Button>
                      )}
                      {Array.isArray((log.artifacts as any)?.downloads)
                        ? (log.artifacts as any).downloads.map((item: any) => (
                            <Button size="sm" variant="outline" asChild key={item.url || item.filename}>
                              <a href={item.url} target="_blank" rel="noreferrer">
                                <Download className="h-3 w-3 mr-1" />
                                下载 PDF
                              </a>
                            </Button>
                          ))
                        : null}
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive"
                        onClick={() => handleDelete(log.id)}
                        aria-label="删除日志"
                      >
                        <Trash2 className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                {(log.message || getExecutionResults(log).length > 0) && (
                  <CardContent>
                    {log.message && (
                      <div className="rounded-md bg-muted p-3 text-sm">{log.message}</div>
                    )}
                    {getExecutionResults(log).length > 0 && (
                      <div className={cn('text-sm', log.message && 'mt-3')}>
                        <span className="font-medium">执行结果：</span>
                        <div className="mt-2 space-y-2">
                          {getExecutionResults(log).map((item: any, index: number) => (
                            <div
                              key={`${log.id}-${index}`}
                              className="rounded-md border bg-muted/30 p-2 text-muted-foreground"
                            >
                              {item.label ? (
                                <span className="font-medium text-foreground">{item.label}: </span>
                              ) : null}
                              <span>{item.value ?? JSON.stringify(item)}</span>
                              {item.extracted_at ? (
                                <span className="ml-2 text-xs">({item.extracted_at})</span>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </CardContent>
                )}
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
