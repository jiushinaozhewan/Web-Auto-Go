from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from app.core.database import SessionLocal
from app.models.site import Site, ExecutionLog
from app.core.executor import ActionExecutor
from app.core.config import settings
from app.core.credentials_crypto import decrypt_credentials
import logging
import time
import os
from datetime import datetime

logger = logging.getLogger(__name__)
SCHEDULE_MISFIRE_GRACE_SECONDS = 60 * 60


def _parse_schedule_time(schedule_time: str | None) -> tuple[int, int]:
    text = (schedule_time or "06:00").strip()
    hour_str, minute_str = text.split(":")
    hour = int(hour_str)
    minute = int(minute_str)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("schedule_time out of range")
    return hour, minute


def build_schedule_trigger(site: Site, reference_datetime: datetime | None = None):
    """根据站点定时配置构建 APScheduler trigger。"""
    schedule_type = (getattr(site, "schedule_type", None) or "daily").strip()
    hour, minute = _parse_schedule_time(getattr(site, "schedule_time", None))

    if schedule_type == "daily":
        return CronTrigger(hour=hour, minute=minute)

    if schedule_type == "interval":
        interval_minutes = getattr(site, "schedule_interval_minutes", None)
        if interval_minutes is None:
            raise ValueError("schedule_interval_minutes is required")
        interval_minutes = int(interval_minutes)
        if not (1 <= interval_minutes <= 1440):
            raise ValueError("schedule_interval_minutes out of range")

        reference = reference_datetime or datetime.now()
        start_date = reference.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return IntervalTrigger(minutes=interval_minutes, start_date=start_date)

    if schedule_type == "once":
        schedule_date = (getattr(site, "schedule_date", None) or "").strip()
        if not schedule_date:
            raise ValueError("schedule_date is required")
        run_date = datetime.strptime(f"{schedule_date} {hour:02d}:{minute:02d}", "%Y-%m-%d %H:%M")
        return DateTrigger(run_date=run_date)

    raise ValueError(f"unsupported schedule_type: {schedule_type}")


class TaskScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()

    def start(self):
        """启动调度器"""
        self.scheduler.start()
        self.reload_tasks()
        logger.info("Scheduler started")

    def stop(self):
        """停止调度器"""
        self.scheduler.shutdown()
        logger.info("Scheduler stopped")

    def reload_tasks(self):
        """重新加载所有任务"""
        self.scheduler.remove_all_jobs()

        db = SessionLocal()
        try:
            sites = db.query(Site).filter(Site.enabled.is_(True)).all()

            for site in sites:
                self.add_task(site)

            logger.info(f"Loaded {len(sites)} tasks")
        finally:
            db.close()

    def add_task(self, site: Site):
        """添加单个任务"""
        try:
            trigger = build_schedule_trigger(site)
        except Exception as e:
            logger.error(f"Invalid schedule for site {site.id} ({site.name}): {e}")
            return

        self.scheduler.add_job(
            self._execute_site_task,
            trigger,
            args=[site.id],
            id=f"site_{site.id}",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=SCHEDULE_MISFIRE_GRACE_SECONDS,
        )

        logger.info(f"Added task for site {site.name}: {getattr(site, 'schedule_type', None) or 'daily'} {site.schedule_time}")

    def remove_task(self, site_id: int):
        """移除任务"""
        try:
            self.scheduler.remove_job(f"site_{site_id}")
            logger.info(f"Removed task for site {site_id}")
        except Exception as e:
            logger.error(f"Failed to remove task: {e}")

    async def _execute_site_task(self, site_id: int):
        """执行网站任务"""
        start_time = time.time()
        site_name: str | None = None
        log_id: int | None = None
        site_config = None

        # 先读取配置并写入“running”日志，避免长时间占用 DB 连接
        db = SessionLocal()
        try:
            site = db.query(Site).filter(Site.id == site_id).first()
            if not site or not site.enabled:
                return

            site_name = site.name
            site_config = {
                "site_id": site.id,
                "url": site.url,
                "keep_logged_in": bool(getattr(site, "keep_logged_in", False)),
                "login_method": site.login_method,
                "credentials": decrypt_credentials(site.credentials),
                "actions": site.actions,
                "loop_count": site.loop_count or 1,
                "action_interval_ms": site.action_interval_ms or 0,
            }

            log = ExecutionLog(site_id=site.id, site_name=site.name, status="running")
            db.add(log)
            db.commit()
            db.refresh(log)
            log_id = log.id
        finally:
            db.close()

        executor = ActionExecutor()
        from app.core.executor import register_executor, unregister_executor
        register_executor(site_id, executor)

        try:
            artifact_dir = os.path.join(settings.ARTIFACTS_DIR, f"log_{log_id}") if log_id is not None else None
            result = await executor.execute_site(site_config, artifact_dir=artifact_dir, trace_enabled=False)
        except Exception as e:
            logger.exception(f"Task failed for site {site_id}: {e}")
            result = {
                "status": "error",
                "message": str(e),
                "duration": int(time.time() - start_time),
            }
        finally:
            unregister_executor(site_id, executor)

        # 更新执行日志（单独会话）
        if log_id is not None:
            db = SessionLocal()
            try:
                log = db.query(ExecutionLog).filter(ExecutionLog.id == log_id).first()
                if log:
                    log.status = result.get("status", "error")
                    log.message = result.get("message", "")
                    log.duration = result.get("duration", int(time.time() - start_time))
                    if isinstance(result.get("execution_results"), list):
                        log.execution_results = result.get("execution_results")
                    db.commit()
            finally:
                db.close()

        if site_name:
            logger.info(f"Task completed for site {site_name}: {result.get('status')}")

# 全局调度器实例
scheduler = TaskScheduler()
