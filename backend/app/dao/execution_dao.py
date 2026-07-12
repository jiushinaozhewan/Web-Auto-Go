"""
执行器 DAO - 管理执行器注册表

虽然执行器本身在内存中运行，但 DAO 层仍负责与数据库的交互，
例如查询站点配置、创建/更新执行日志等。
"""
from collections import defaultdict
from typing import DefaultDict, List
from app.core.executor import ActionExecutor


class ExecutionDAO:
    """执行器 DAO - 管理运行中的执行器
    
    注：这是一个特殊的 DAO，不继承 BaseDAO，因为执行器是内存状态而非数据库实体。
    """
    
    # 全局执行器注册表：站点ID -> 执行器列表（支持并发执行）
    _running_executors: DefaultDict[int, List[ActionExecutor]] = defaultdict(list)
    
    @classmethod
    def register(cls, site_id: int, executor: ActionExecutor) -> None:
        """注册执行器
        
        Args:
            site_id: 站点 ID
            executor: 执行器实例
        """
        cls._running_executors[site_id].append(executor)
    
    @classmethod
    def unregister(cls, site_id: int, executor: ActionExecutor | None = None) -> None:
        """注销执行器
        
        Args:
            site_id: 站点 ID
            executor: 执行器实例（None 表示清空该站点的所有执行器）
        """
        executors = cls._running_executors.get(site_id)
        if not executors:
            return
        
        if executor is None:
            executors.clear()
        else:
            try:
                executors.remove(executor)
            except ValueError:
                pass
        
        if not executors:
            del cls._running_executors[site_id]
    
    @classmethod
    def cancel(cls, site_id: int) -> bool:
        """取消指定站点的所有执行器
        
        Args:
            site_id: 站点 ID
            
        Returns:
            是否成功取消（False 表示没有正在运行的执行器）
        """
        executors = cls._running_executors.get(site_id)
        if not executors:
            return False
        
        for executor in list(executors):
            executor.cancel()
        
        return True
    
    @classmethod
    def get_running_count(cls, site_id: int | None = None) -> int:
        """获取正在运行的执行器数量
        
        Args:
            site_id: 站点 ID（None 表示所有站点）
            
        Returns:
            执行器数量
        """
        if site_id is None:
            return sum(len(executors) for executors in cls._running_executors.values())
        
        return len(cls._running_executors.get(site_id, []))
    
    @classmethod
    def is_running(cls, site_id: int) -> bool:
        """检查指定站点是否有正在运行的执行器
        
        Args:
            site_id: 站点 ID
            
        Returns:
            是否正在运行
        """
        return cls.get_running_count(site_id) > 0
