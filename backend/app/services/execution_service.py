"""
执行服务 - 站点执行业务逻辑

负责站点任务的执行、日志记录、执行器管理等。
"""
import asyncio
import os
from typing import Dict, Any, Optional, Callable
from sqlalchemy.orm import Session

from app.dao.site_dao import SiteDAO
from app.dao.log_dao import LogDAO
from app.dao.execution_dao import ExecutionDAO
from app.core.executor import ActionExecutor
from app.core.credentials_crypto import decrypt_credentials
from app.core.errors import SiteNotFoundError
from app.core.config import settings


class ExecutionService:
    """执行服务
    
    提供站点任务执行的业务逻辑处理。
    """
    
    def __init__(self, db: Session):
        self.db = db
        self.site_dao = SiteDAO(db)
        self.log_dao = LogDAO(db)
    
    async def execute_site(
        self,
        site_id: int,
        test_mode: bool = False
    ) -> Dict[str, Any]:
        """执行站点任务
        
        Args:
            site_id: 站点 ID
            test_mode: 测试模式（显示浏览器、启用 trace）
            
        Returns:
            执行结果字典
            
        Raises:
            SiteNotFoundError: 站点不存在
        """
        # 1. 获取站点配置
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)
        
        # 2. 创建执行日志
        log = self.log_dao.create({
            "site_id": site.id,
            "site_name": site.name,
            "status": "running",
        })
        self.db.commit()
        self.db.refresh(log)
        
        # 3. 执行任务
        executor = ActionExecutor()
        ExecutionDAO.register(site_id, executor)
        
        try:
            site_config = {
                "id": site.id,
                "site_id": site.id,
                "url": site.url,
                "keep_logged_in": bool(getattr(site, "keep_logged_in", False)),
                "login_method": site.login_method,
                "credentials": decrypt_credentials(site.credentials),
                "actions": site.actions,
                "loop_count": site.loop_count or 1,
                "action_interval_ms": site.action_interval_ms or 0,
            }
            
            artifact_dir = self._get_artifact_dir(log.id)
            result = await executor.execute_site(
                site_config,
                headless=not test_mode,
                artifact_dir=artifact_dir,
                trace_enabled=test_mode,
            )
            
            # 4. 更新日志
            self._update_log_from_result(log, result)
            self.db.commit()
            
            # 5. 添加产物链接
            result["log_id"] = log.id
            result["artifacts"] = self._get_artifact_urls(log.id)
            
            return result
        
        finally:
            ExecutionDAO.unregister(site_id, executor)
    
    async def execute_site_stream(
        self,
        site_id: int,
        test_mode: bool = True,
        log_callback: Optional[Callable[[str], None]] = None,
        pick_callback: Optional[Callable[[Dict[str, Any]], None]] = None
    ):
        """流式执行站点任务（用于 SSE）
        
        Args:
            site_id: 站点 ID
            test_mode: 测试模式
            log_callback: 日志回调函数
            pick_callback: 拾取结果回调函数
            
        Yields:
            执行日志和结果
            
        Raises:
            SiteNotFoundError: 站点不存在
        """
        # 1. 获取站点配置
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)
        
        # 2. 创建执行日志
        log = self.log_dao.create({
            "site_id": site.id,
            "site_name": site.name,
            "status": "running",
        })
        self.db.commit()
        self.db.refresh(log)
        
        # 3. 准备执行配置
        site_config = {
            "id": site.id,
            "site_id": site.id,
            "url": site.url,
            "keep_logged_in": bool(getattr(site, "keep_logged_in", False)),
            "login_method": site.login_method,
            "credentials": decrypt_credentials(site.credentials),
            "actions": site.actions,
            "loop_count": site.loop_count or 1,
            "action_interval_ms": site.action_interval_ms or 0,
        }
        
        artifact_dir = self._get_artifact_dir(log.id)
        executor = ActionExecutor()
        ExecutionDAO.register(site_id, executor)
        
        # 4. 创建消息队列
        queue: asyncio.Queue = asyncio.Queue()
        done_sentinel = object()
        loop = asyncio.get_running_loop()
        
        def callback(message: str):
            """日志回调"""
            def enqueue():
                try:
                    queue.put_nowait(message)
                except Exception:
                    pass
            
            try:
                loop.call_soon_threadsafe(enqueue)
            except Exception:
                enqueue()
            
            # 同时调用外部回调
            if log_callback:
                try:
                    log_callback(message)
                except Exception:
                    pass
        
        def pick_result_callback(pick_data: dict):
            """拾取结果回调"""
            def enqueue():
                try:
                    queue.put_nowait({"__pick_result__": pick_data})
                except Exception:
                    pass
            
            try:
                loop.call_soon_threadsafe(enqueue)
            except Exception:
                enqueue()
            
            # 同时调用外部回调
            if pick_callback:
                try:
                    pick_callback(pick_data)
                except Exception:
                    pass
        
        # 5. 异步执行任务
        async def run():
            try:
                result = await executor.execute_site(
                    site_config,
                    headless=not test_mode,
                    callback=callback,
                    pick_callback=pick_result_callback,
                    artifact_dir=artifact_dir,
                    trace_enabled=test_mode,
                )
            except Exception as e:
                result = {
                    "status": "error",
                    "message": str(e),
                    "duration": 0,
                    "logs": [],
                }
            finally:
                ExecutionDAO.unregister(site_id, executor)
            
            # 更新执行日志（使用新的 DB session）
            from app.core.database import SessionLocal
            db2 = SessionLocal()
            try:
                log2 = db2.query(type(log)).filter_by(id=log.id).first()
                if log2:
                    self._update_log_from_result(log2, result)
                    db2.commit()
            finally:
                db2.close()
            
            # 发送最终结果
            final_payload = {
                **result,
                "log_id": log.id,
                "artifacts": self._get_artifact_urls(log.id),
            }
            await queue.put(final_payload)
            await queue.put(done_sentinel)
        
        asyncio.create_task(run())
        
        # 6. 生成事件流
        yield {"type": "meta", "data": {"log_id": log.id}}
        yield {"type": "log", "data": {"message": "🔗 已建立实时日志连接，准备开始执行…"}}
        
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=10)
            except asyncio.TimeoutError:
                # 心跳
                yield {"type": "ping", "data": {}}
                continue
            
            if item is done_sentinel:
                break
            
            if isinstance(item, str):
                yield {"type": "log", "data": {"message": item}}
            elif isinstance(item, dict) and "__pick_result__" in item:
                yield {"type": "pick_result", "data": item["__pick_result__"]}
            else:
                yield {"type": "done", "data": item}
    
    async def pick_site_stream(
        self,
        site_id: int,
        duration_ms: int = 10 * 60 * 1000,
        log_callback: Optional[Callable[[str], None]] = None,
        pick_callback: Optional[Callable[[Dict[str, Any]], None]] = None
    ):
        """元素拾取（流式）
        
        Args:
            site_id: 站点 ID
            duration_ms: 拾取持续时间（毫秒）
            log_callback: 日志回调函数
            pick_callback: 拾取结果回调函数
            
        Yields:
            拾取日志和结果
            
        Raises:
            SiteNotFoundError: 站点不存在
        """
        # 1. 获取站点配置
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)
        
        # 2. 创建执行日志
        log = self.log_dao.create({
            "site_id": site.id,
            "site_name": site.name,
            "status": "running",
        })
        self.db.commit()
        self.db.refresh(log)
        
        # 3. 拾取模式配置：仅打开页面 + pick 动作
        site_config = {
            "site_id": site.id,
            "url": site.url,
            "keep_logged_in": bool(getattr(site, "keep_logged_in", False)),
            "login_method": site.login_method,
            "credentials": decrypt_credentials(site.credentials),
            "actions": [
                {"type": "navigate", "url": site.url, "wait_until": "domcontentloaded", "timeout": 30000},
                {"type": "pick", "duration": duration_ms},
            ],
        }
        
        # 4. 执行拾取（复用 execute_site_stream 逻辑）
        async for event in self.execute_site_stream(
            site_id=site_id,
            test_mode=True,  # 拾取模式总是显示浏览器
            log_callback=log_callback,
            pick_callback=pick_callback
        ):
            # 修改第一条日志的提示文本
            if event["type"] == "log" and "准备开始执行" in event["data"].get("message", ""):
                event["data"]["message"] = "🔗 已进入元素拾取模式：按住 Alt 单击页面元素"
            
            yield event
    
    def cancel_execution(self, site_id: int) -> bool:
        """取消站点执行
        
        Args:
            site_id: 站点 ID
            
        Returns:
            是否成功取消
        """
        return ExecutionDAO.cancel(site_id)
    
    def is_running(self, site_id: int) -> bool:
        """检查站点是否正在执行
        
        Args:
            site_id: 站点 ID
            
        Returns:
            是否正在执行
        """
        return ExecutionDAO.is_running(site_id)
    
    # ========================================================================
    # 私有方法
    # ========================================================================
    
    def _get_artifact_dir(self, log_id: int) -> str:
        """获取日志产物目录路径
        
        Args:
            log_id: 日志 ID
            
        Returns:
            产物目录路径
        """
        artifact_dir = os.path.join(settings.ARTIFACTS_DIR, f"log_{log_id}")
        os.makedirs(artifact_dir, exist_ok=True)
        return artifact_dir
    
    def _get_artifact_urls(self, log_id: int) -> Dict[str, str]:
        """获取日志产物下载链接
        
        Args:
            log_id: 日志 ID
            
        Returns:
            产物链接字典
        """
        artifact_dir = self._get_artifact_dir(log_id)
        artifacts = {}
        
        if os.path.isfile(os.path.join(artifact_dir, "trace.zip")):
            artifacts["trace"] = f"{settings.API_PREFIX}/execution/logs/{log_id}/artifacts/trace"
        
        if os.path.isfile(os.path.join(artifact_dir, "screenshot.png")):
            artifacts["screenshot"] = f"{settings.API_PREFIX}/execution/logs/{log_id}/artifacts/screenshot"
        
        return artifacts
    
    def _update_log_from_result(self, log, result: Dict[str, Any]) -> None:
        """从执行结果更新日志记录
        
        Args:
            log: 日志对象
            result: 执行结果
        """
        log.status = result.get("status", "unknown")
        log.message = result.get("message", "")
        log.duration = result.get("duration", 0)
        log.logs = result.get("logs", [])
        
        # 提取执行结果
        if "execution_result" in result:
            log.execution_result = result["execution_result"]
        
        if "execution_results" in result:
            log.execution_results = result["execution_results"]
