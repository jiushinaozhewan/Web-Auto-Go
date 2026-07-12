/**
 * 错误边界组件
 */
import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorInfo: ErrorInfo | null;
}

class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null,
    errorInfo: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error, errorInfo: null };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('ErrorBoundary caught an error:', error, errorInfo);
    this.setState({
      error,
      errorInfo,
    });
  }

  public render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-gray-100 dark:bg-gray-900">
          <div className="max-w-2xl w-full mx-4 p-6 bg-white dark:bg-gray-800 rounded-lg shadow-lg">
            <h1 className="text-2xl font-bold text-red-600 dark:text-red-400 mb-4">
              应用出错了 😞
            </h1>
            <div className="mb-4">
              <h2 className="text-lg font-semibold mb-2">错误信息：</h2>
              <pre className="bg-red-50 dark:bg-red-950 p-4 rounded overflow-auto text-sm">
                {this.state.error?.toString()}
              </pre>
            </div>
            {this.state.errorInfo && (
              <div className="mb-4">
                <h2 className="text-lg font-semibold mb-2">错误堆栈：</h2>
                <pre className="bg-gray-50 dark:bg-gray-950 p-4 rounded overflow-auto text-sm max-h-64">
                  {this.state.errorInfo.componentStack}
                </pre>
              </div>
            )}
            <div className="space-y-2">
              <h2 className="text-lg font-semibold">可能的解决方案：</h2>
              <ul className="list-disc list-inside space-y-1 text-sm">
                <li>检查后端服务是否正常启动（http://localhost:8000）</li>
                <li>检查浏览器控制台是否有其他错误信息</li>
                <li>清除浏览器缓存并刷新页面</li>
                <li>确认 API 接口返回的数据格式正确</li>
              </ul>
            </div>
            <button
              onClick={() => window.location.reload()}
              className="mt-6 px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700"
            >
              重新加载页面
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;
