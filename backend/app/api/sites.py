from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List
from app.core.database import get_db
from app.models.site import Site, ExecutionLog
from app.schemas.site import (
    ExecutionLogResponse,
    SiteCreate,
    SiteResponse,
    SiteScriptData,
    SiteScriptExport,
    SiteScriptImportRequest,
    SiteUpdate,
)
from app.core.executor import (
    ActionExecutor,
    format_exception,
    persistent_auth_state_summary,
    verify_persistent_auth_state_for_site,
)
from app.tasks.scheduler import scheduler
from app.core.config import settings
from app.core.credentials_crypto import (
    credentials_need_rotation,
    decrypt_credentials,
    encrypt_credentials,
)
import os
import json
import asyncio
import time
from datetime import datetime
from app.repos.log_repo import LogRepo
from app.services.log_service import delete_artifacts_for_log, delete_artifacts_for_logs, log_to_response_dict, artifact_dir_for_log

router = APIRouter()

SITE_SCRIPT_EXPORT_TYPE = "auto-login-v2.site-script"
SITE_SCRIPT_EXPORT_VERSION = 1


class AuthCapabilityProbeRequest(BaseModel):
    url: str
    keep_logged_in: bool = True


class AuthStateVerifyRequest(BaseModel):
    check_url: str | None = None


def _ensure_credentials_encrypted(db: Session, site: Site) -> bool:
    """兼容历史明文/旧密钥：读取时就地用当前密钥加密落库。"""
    try:
        if credentials_need_rotation(site.credentials):
            site.credentials = encrypt_credentials(decrypt_credentials(site.credentials))
            db.add(site)
            return True
    except Exception:
        pass
    return False

def _site_to_response(site: Site) -> dict:
    data = SiteResponse.model_validate(site).model_dump()
    credentials = decrypt_credentials(site.credentials)
    data["has_credentials"] = bool(credentials)
    data["credentials"] = {}
    if bool(getattr(site, "keep_logged_in", False)) and getattr(site, "id", None):
        data["auth_state_status"] = _auth_state_status_payload(
            persistent_auth_state_summary(site.id, expected_url=site.url)
        )
    else:
        data["auth_state_status"] = _auth_state_status_payload(False)
    return data


def _normalize_script_schedule_time(schedule_time: str | None) -> str:
    text = (schedule_time or "").strip()
    if len(text) == 5 and text[2] == ":":
        try:
            datetime.strptime(text, "%H:%M")
            return text
        except ValueError:
            pass
    return "06:00"


def _site_to_script_data(site: Site) -> SiteScriptData:
    return SiteScriptData(
        name=site.name,
        url=site.url,
        enabled=bool(site.enabled),
        keep_logged_in=bool(getattr(site, "keep_logged_in", False)),
        login_method=site.login_method,
        schedule_type=getattr(site, "schedule_type", None) or "daily",
        schedule_time=_normalize_script_schedule_time(site.schedule_time),
        schedule_interval_minutes=getattr(site, "schedule_interval_minutes", None),
        schedule_date=getattr(site, "schedule_date", None),
        preferred_captcha_strategy_id=getattr(site, "preferred_captcha_strategy_id", None),
        auth_check_url=getattr(site, "auth_check_url", None),
        auth_success_selector=getattr(site, "auth_success_selector", None),
        auth_failure_selector=getattr(site, "auth_failure_selector", None),
        actions=site.actions or [],
        loop_count=site.loop_count or 1,
        action_interval_ms=site.action_interval_ms or 0,
    )


def _suggest_imported_site_name(db: Session, base_name: str) -> str:
    names = {
        row[0]
        for row in db.query(Site.name).all()
        if isinstance(row[0], str)
    }
    first = f"{base_name}（导入）"
    if first not in names:
        return first
    for index in range(2, 1000):
        candidate = f"{base_name}（导入{index}）"
        if candidate not in names:
            return candidate
    return first

def _artifact_dir_for_log(log_id: int) -> str:
    # 兼容：对外仍保留该方法，但实现委托给 service，便于后续迁移/重构
    return artifact_dir_for_log(log_id)

def _artifact_urls_for_log(log_id: int) -> dict:
    base = _artifact_dir_for_log(log_id)
    artifacts: dict[str, str] = {}
    if os.path.isfile(os.path.join(base, "trace.zip")):
        artifacts["trace"] = f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/trace"
    if os.path.isfile(os.path.join(base, "screenshot.png")):
        artifacts["screenshot"] = f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/screenshot"
    downloads_dir = os.path.join(base, "downloads")
    download_items: list[dict[str, object]] = []
    if os.path.isdir(downloads_dir):
        for name in sorted(os.listdir(downloads_dir)):
            path = os.path.join(downloads_dir, name)
            if not os.path.isfile(path) or not name.lower().endswith(".pdf"):
                continue
            download_items.append(
                {
                    "filename": name,
                    "url": f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/downloads/{name}",
                    "size": os.path.getsize(path),
                }
            )
    if download_items:
        artifacts["downloads"] = download_items
    return artifacts


def _download_artifact_url_for_path(log_id: int, path: str | None) -> str | None:
    if not path:
        return None
    base = os.path.abspath(os.path.join(_artifact_dir_for_log(log_id), "downloads"))
    resolved_path = os.path.abspath(path)
    try:
        if os.path.commonpath([base, resolved_path]) != base:
            return None
    except Exception:
        return None
    if not os.path.isfile(resolved_path):
        return None
    filename = os.path.basename(resolved_path)
    if not filename.lower().endswith(".pdf"):
        return None
    return f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/downloads/{filename}"


def _attach_download_urls(payload: dict, log_id: int) -> dict:
    if not isinstance(payload, dict):
        return payload
    candidates: list[dict] = []
    for key in ("download", "execution_result"):
        value = payload.get(key)
        if isinstance(value, dict):
            candidates.append(value)
    results = payload.get("execution_results")
    if isinstance(results, list):
        candidates.extend(item for item in results if isinstance(item, dict))

    for item in candidates:
        url = _download_artifact_url_for_path(log_id, item.get("path"))
        if not url:
            continue
        item["url"] = url
        if "download" not in payload:
            payload["download"] = item
    return payload


def _auth_state_status_payload(summary: dict | bool) -> dict:
    if isinstance(summary, bool):
        summary = {
            "has_state": summary,
            "has_auth_signal": summary,
            "cookie_count": 0,
            "matching_cookie_count": 0,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "session_storage_count": 0,
            "auth_like_session_storage_count": 0,
            "verification_status": "unknown",
            "warnings": [],
        }

    has_state_file = bool(summary.get("has_state"))
    has_auth_signal = bool(summary.get("has_auth_signal"))
    verification_status = str(summary.get("verification_status") or "unknown").lower()
    verification_has_reusable_auth = bool(summary.get("verification_has_reusable_auth"))
    verification_checked_at = str(summary.get("verification_checked_at") or "")
    warnings = list(summary.get("warnings") or [])

    if (
        has_state_file
        and has_auth_signal
        and verification_status == "verified"
        and verification_has_reusable_auth
    ):
        return {
            "has_state": True,
            "has_state_file": has_state_file,
            "has_auth_signal": has_auth_signal,
            "state_status": "verified",
            "verification_checked_at": verification_checked_at,
            "method": "storage_state",
            "confidence": "high",
            "summary": summary,
            "warnings": warnings,
            "evidence": ["已验证可复用登录态，认证方式确认为 Storage State。"],
        }

    method = "no_persistence"
    confidence = "low"

    if verification_status == "failed":
        warnings = warnings + [str(summary.get("verification_reason") or "复用后未通过验证。")]
        state_status = "failed"
        evidence = warnings or ["已保存的登录态复用失败，需要重新登录验证。"]
    elif verification_status == "needs_manual_verification":
        warnings = warnings + [
            str(
                summary.get("verification_reason")
                or "第三方登录/headless 复验无法确认登录态是否真实失效。"
            )
        ]
        state_status = "needs_manual_verification"
        evidence = warnings or ["检测到登录态信号，但第三方登录复验需要人工确认。"]
        if has_state_file and has_auth_signal:
            method = "storage_state"
            confidence = "medium"
    elif has_state_file and has_auth_signal:
        state_status = "unverified"
        evidence = ["检测到登录态信号，但尚未通过复用验证。"]
    elif has_state_file:
        state_status = "unsupported"
        evidence = warnings or ["Storage State 存在，但未检测到可复用登录态信号。"]
    else:
        state_status = "missing"
        evidence = warnings or ["未检测到可复用登录态。"]

    return {
        "has_state": False,
        "has_state_file": has_state_file,
        "has_auth_signal": has_auth_signal,
        "state_status": state_status,
        "verification_checked_at": verification_checked_at,
        "method": method,
        "confidence": confidence,
        "summary": summary,
        "warnings": warnings,
        "evidence": evidence,
    }

@router.get("/", response_model=List[SiteResponse])
def get_sites(db: Session = Depends(get_db)):
    """获取所有网站配置"""
    sites = db.query(Site).all()
    dirty = False
    for s in sites:
        dirty = _ensure_credentials_encrypted(db, s) or dirty
    if dirty:
        try:
            db.commit()
        except Exception:
            db.rollback()

    return [_site_to_response(s) for s in sites]


@router.post("/import", response_model=SiteResponse)
def import_site_script(payload: SiteScriptImportRequest, db: Session = Depends(get_db)):
    """导入站点脚本配置。

    导入包只迁移动作和站点脚本信息，不迁移账号密码等私密凭据。
    """
    if payload.type != SITE_SCRIPT_EXPORT_TYPE or payload.version != SITE_SCRIPT_EXPORT_VERSION:
        raise HTTPException(status_code=400, detail="不支持的站点脚本格式或版本")

    script_site = payload.site
    db_site = Site(
        name=_suggest_imported_site_name(db, script_site.name),
        url=script_site.url,
        enabled=script_site.enabled,
        keep_logged_in=script_site.keep_logged_in,
        login_method=script_site.login_method,
        schedule_type=script_site.schedule_type,
        schedule_time=script_site.schedule_time,
        schedule_interval_minutes=script_site.schedule_interval_minutes,
        schedule_date=script_site.schedule_date,
        preferred_captcha_strategy_id=script_site.preferred_captcha_strategy_id,
        auth_check_url=script_site.auth_check_url,
        auth_success_selector=script_site.auth_success_selector,
        auth_failure_selector=script_site.auth_failure_selector,
        credentials=encrypt_credentials({}),
        actions=script_site.actions,
        loop_count=script_site.loop_count,
        action_interval_ms=script_site.action_interval_ms,
    )
    db.add(db_site)
    db.commit()
    db.refresh(db_site)

    scheduler.reload_tasks()
    return _site_to_response(db_site)


@router.post("/auth-capabilities/probe")
def probe_site_auth_capabilities(payload: AuthCapabilityProbeRequest):
    """轻量探测站点认证能力，不打开浏览器、不保存登录态。"""
    if not payload.keep_logged_in:
        return {
            "url": payload.url,
            "has_official_api": False,
            "supports_oauth2": False,
            "supports_api_key": False,
            "supports_browser_profile": False,
            "supports_storage_state": False,
            "needs_user_login": False,
            "confidence": "high",
            "evidence": ["未勾选保持登录，跳过真实认证能力探测。"],
            "recommended_method": "no_persistence",
        }

    from app.core.auth_probe import probe_auth_capabilities

    return probe_auth_capabilities(payload.url)


@router.get("/{site_id}/export", response_model=SiteScriptExport)
def export_site_script(site_id: int, db: Session = Depends(get_db)):
    """导出可跨用户复用的站点脚本配置。"""
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    return SiteScriptExport(
        type=SITE_SCRIPT_EXPORT_TYPE,
        version=SITE_SCRIPT_EXPORT_VERSION,
        exported_at=datetime.now(),
        site=_site_to_script_data(site),
    )


@router.get("/{site_id}/auth-state/status")
def get_site_auth_state_status(site_id: int, db: Session = Depends(get_db)):
    """检查站点是否有有效登录态，不返回任何敏感内容。"""
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    return _auth_state_status_payload(
        persistent_auth_state_summary(site_id, expected_url=site.url)
    )


@router.post("/{site_id}/auth-state/verify")
async def verify_site_auth_state(
    site_id: int,
    payload: AuthStateVerifyRequest | None = None,
    db: Session = Depends(get_db),
):
    """真实复验站点登录态，不返回任何敏感内容。"""
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    if not bool(getattr(site, "keep_logged_in", False)):
        return _auth_state_status_payload(False)

    summary = await verify_persistent_auth_state_for_site(
        site_id,
        site.url,
        check_url=(payload.check_url if payload and payload.check_url else None)
        or getattr(site, "auth_check_url", None),
        success_selector=getattr(site, "auth_success_selector", None),
        failure_selector=getattr(site, "auth_failure_selector", None),
    )
    return _auth_state_status_payload(summary)


@router.get("/{site_id}", response_model=SiteResponse)
def get_site(site_id: int, db: Session = Depends(get_db)):
    """获取单个网站配置"""
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    if _ensure_credentials_encrypted(db, site):
        try:
            db.commit()
        except Exception:
            db.rollback()
    return _site_to_response(site)

@router.post("/", response_model=SiteResponse)
def create_site(site: SiteCreate, db: Session = Depends(get_db)):
    """创建网站配置"""
    payload = site.model_dump()
    payload["credentials"] = encrypt_credentials(payload.get("credentials") or {})
    db_site = Site(**payload)
    db.add(db_site)
    db.commit()
    db.refresh(db_site)

    # 个人使用场景下，直接全量刷新最稳妥（避免“改了配置但定时不生效”）
    scheduler.reload_tasks()
    return _site_to_response(db_site)

@router.put("/{site_id}", response_model=SiteResponse)
def update_site(site_id: int, site: SiteUpdate, db: Session = Depends(get_db)):
    """更新网站配置"""
    db_site = db.query(Site).filter(Site.id == site_id).first()
    if not db_site:
        raise HTTPException(status_code=404, detail="Site not found")

    update_data = site.model_dump(exclude_unset=True)
    should_delete_auth_state = (
        bool(getattr(db_site, "keep_logged_in", False))
        and update_data.get("keep_logged_in") is False
    )
    if "credentials" in update_data:
        update_data["credentials"] = encrypt_credentials(update_data.get("credentials") or {})
    for key, value in update_data.items():
        setattr(db_site, key, value)

    db.commit()
    if should_delete_auth_state:
        try:
            from app.core.executor import delete_persistent_auth_state_for_site

            delete_persistent_auth_state_for_site(site_id)
        except Exception:
            pass
    db.refresh(db_site)
    scheduler.reload_tasks()
    return _site_to_response(db_site)

@router.post("/{site_id}/toggle", response_model=SiteResponse)
def toggle_site(site_id: int, db: Session = Depends(get_db)):
    """切换站点启用状态"""
    db_site = db.query(Site).filter(Site.id == site_id).first()
    if not db_site:
        raise HTTPException(status_code=404, detail="Site not found")
    
    db_site.enabled = not db_site.enabled
    db.commit()
    db.refresh(db_site)
    scheduler.reload_tasks()
    return _site_to_response(db_site)

@router.delete("/{site_id}")
def delete_site(site_id: int, db: Session = Depends(get_db)):
    """删除网站配置"""
    db_site = db.query(Site).filter(Site.id == site_id).first()
    if not db_site:
        raise HTTPException(status_code=404, detail="Site not found")

    log_ids = [
        row[0]
        for row in db.query(ExecutionLog.id)
        .filter(ExecutionLog.site_id == site_id)
        .all()
    ]
    delete_artifacts_for_logs(log_ids)
    db.query(ExecutionLog).filter(ExecutionLog.site_id == site_id).delete(
        synchronize_session=False
    )
    db.delete(db_site)
    db.commit()
    try:
        from app.core.executor import delete_persistent_auth_state_for_site

        delete_persistent_auth_state_for_site(site_id)
    except Exception:
        pass
    scheduler.reload_tasks()
    return {"message": "Site deleted successfully"}

@router.post("/{site_id}/execute")
async def execute_site(site_id: int, test_mode: bool = False, db: Session = Depends(get_db)):
    """立即执行网站任务

    Args:
        site_id: 网站ID
        test_mode: 测试模式（显示浏览器窗口）
    """
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    # 创建执行日志
    log = LogRepo.create(db, site_id=site.id, site_name=site.name, status="running")
    LogRepo.commit(db)
    LogRepo.refresh(db, log)

    # 执行任务
    executor = ActionExecutor()
    from app.core.executor import register_executor, unregister_executor
    register_executor(site_id, executor)

    try:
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

        # 测试模式：显示浏览器，正常模式：无头浏览器
        artifact_dir = _artifact_dir_for_log(log.id)
        result = await executor.execute_site(
            site_config,
            headless=not test_mode,
            artifact_dir=artifact_dir,
            trace_enabled=test_mode,
        )

        # 更新日志
        LogRepo.set_result_fields(log, result)
        LogRepo.commit(db)

        # 返回 log_id + 可下载产物链接（便于调试）
        return {
            **result,
            "log_id": log.id,
            "artifacts": _artifact_urls_for_log(log.id),
        }
    finally:
        unregister_executor(site_id, executor)

@router.get("/{site_id}/execute/stream")
async def execute_site_stream(site_id: int, request: Request, test_mode: bool = True, db: Session = Depends(get_db)):
    """流式执行（SSE）：用于可视化调试时实时看到每一步日志。

    前端通过 EventSource 订阅：
    - event: meta  -> { log_id }
    - event: log   -> { message }
    - event: done  -> { ...result, log_id, artifacts }
    """
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    # 创建执行日志
    log = LogRepo.create(db, site_id=site.id, site_name=site.name, status="running")
    LogRepo.commit(db)
    LogRepo.refresh(db, log)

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

    artifact_dir = _artifact_dir_for_log(log.id)
    executor = ActionExecutor()
    executor.context_vars["__log_id__"] = log.id
    from app.core.executor import register_executor, unregister_executor
    register_executor(site_id, executor)

    queue: asyncio.Queue = asyncio.Queue()
    done_sentinel = object()

    loop = asyncio.get_running_loop()

    def callback(message: str):
        # 执行器可能在线程中运行（Windows 事件循环兼容性回退），这里需要线程安全入队
        def enqueue():
            try:
                queue.put_nowait(message)
            except Exception:
                pass

        try:
            loop.call_soon_threadsafe(enqueue)
        except Exception:
            enqueue()

    async def run():
        try:
            result = await executor.execute_site(
                site_config,
                headless=not test_mode,
                callback=callback,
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
            unregister_executor(site_id, executor)

        # 更新执行日志（单独会话，避免长连接占用）
        from app.core.database import SessionLocal
        db2 = SessionLocal()
        try:
            log2 = db2.query(ExecutionLog).filter(ExecutionLog.id == log.id).first()
            if log2:
                LogRepo.set_result_fields(log2, result)
                LogRepo.commit(db2)
        finally:
            db2.close()

        final_payload = {
            **result,
            "log_id": log.id,
            "artifacts": _artifact_urls_for_log(log.id),
        }
        await queue.put(final_payload)
        await queue.put(done_sentinel)

    asyncio.create_task(run())

    # SSE 是长连接：避免占用依赖注入的 DB session
    try:
        db.close()
    except Exception:
        pass

    async def event_stream():
        # 先发 meta，再发一条“已连接”日志，避免前端一直“等待日志中”
        request_id = getattr(getattr(request, "state", None), "request_id", None)
        meta = {"log_id": log.id}
        if request_id:
            meta["request_id"] = request_id
        yield f"event: meta\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n"
        yield f"event: log\ndata: {json.dumps({'message': '🔗 已建立实时日志连接，准备开始执行…'}, ensure_ascii=False)}\n\n"

        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=10)
            except asyncio.TimeoutError:
                # 心跳：避免代理/浏览器误判连接空闲断开；也方便前端确认“连接还活着”
                yield "event: ping\ndata: {}\n\n"
                continue

            if item is done_sentinel:
                break
            if isinstance(item, str):
                yield f"event: log\ndata: {json.dumps({'message': item}, ensure_ascii=False)}\n\n"
            else:
                yield f"event: done\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 兼容 Nginx（防止 SSE 被缓冲）
        },
    )

@router.get("/{site_id}/pick/stream")
async def pick_site_stream(
    site_id: int,
    request: Request,
    duration_ms: int = 10 * 60 * 1000,
    db: Session = Depends(get_db),
):
    """元素拾取（SSE）：打开浏览器并进入拾取模式，帮助用户生成 selector 与动作建议。

    使用方式：前端用 EventSource 订阅，然后按住 Alt 单击页面元素。
    """
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    # 创建执行日志
    log = LogRepo.create(db, site_id=site.id, site_name=site.name, status="running")
    LogRepo.commit(db)
    LogRepo.refresh(db, log)

    # 拾取模式只需要打开登录页 + pick 动作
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
    artifact_dir = _artifact_dir_for_log(log.id)
    executor = ActionExecutor()
    from app.core.executor import register_executor, unregister_executor
    register_executor(site_id, executor)

    queue: asyncio.Queue = asyncio.Queue()
    done_sentinel = object()
    loop = asyncio.get_running_loop()

    def callback(message: str):
        def enqueue():
            try:
                queue.put_nowait(message)
            except Exception:
                pass

        try:
            loop.call_soon_threadsafe(enqueue)
        except Exception:
            enqueue()
    
    def pick_callback(pick_data: dict):
        """拾取结果回调：发送 pick_result 事件到 SSE"""
        def enqueue():
            try:
                queue.put_nowait({"__pick_result__": pick_data})
            except Exception:
                pass
        
        try:
            loop.call_soon_threadsafe(enqueue)
        except Exception:
            enqueue()

    async def run():
        try:
            result = await executor.execute_site(
                site_config,
                headless=False,
                callback=callback,
                pick_callback=pick_callback,
                artifact_dir=artifact_dir,
                trace_enabled=True,
            )
        except Exception as e:
            result = {
                "status": "error",
                "message": str(e),
                "duration": 0,
                "logs": [],
            }
        finally:
            unregister_executor(site_id, executor)

        # 更新执行日志（单独会话）
        from app.core.database import SessionLocal
        db2 = SessionLocal()
        try:
            log2 = db2.query(ExecutionLog).filter(ExecutionLog.id == log.id).first()
            if log2:
                LogRepo.set_result_fields(log2, result)
                LogRepo.commit(db2)
        finally:
            db2.close()

        final_payload = {
            **result,
            "log_id": log.id,
            "artifacts": _artifact_urls_for_log(log.id),
        }
        await queue.put(final_payload)
        await queue.put(done_sentinel)

    run_task = asyncio.create_task(run())

    # SSE 是长连接：避免占用依赖注入的 DB session
    try:
        db.close()
    except Exception:
        pass

    async def event_stream():
        request_id = getattr(getattr(request, "state", None), "request_id", None)
        meta = {"log_id": log.id}
        if request_id:
            meta["request_id"] = request_id
        yield f"event: meta\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n"
        intro = '🔗 已进入元素拾取模式：请在后端本机打开的浏览器窗口中按住 Alt 单击页面元素'
        yield f"event: log\ndata: {json.dumps({'message': intro}, ensure_ascii=False)}\n\n"

        try:
            last_ping_at = time.time()
            while True:
                try:
                    if await request.is_disconnected():
                        callback("⛔ 拾取连接已断开，正在停止后台拾取任务")
                        break
                except Exception:
                    pass

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=1)
                except asyncio.TimeoutError:
                    now = time.time()
                    if now - last_ping_at >= 10:
                        last_ping_at = now
                        yield "event: ping\ndata: {}\n\n"
                    continue

                if item is done_sentinel:
                    break
                if isinstance(item, str):
                    yield f"event: log\ndata: {json.dumps({'message': item}, ensure_ascii=False)}\n\n"
                elif isinstance(item, dict) and "__pick_result__" in item:
                    # 发送拾取结果事件
                    yield f"event: pick_result\ndata: {json.dumps(item['__pick_result__'], ensure_ascii=False)}\n\n"
                else:
                    yield f"event: done\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            if not run_task.done():
                executor.cancel()
                run_task.cancel()
                try:
                    await asyncio.wait_for(run_task, timeout=5)
                except asyncio.CancelledError:
                    pass
                except asyncio.TimeoutError:
                    callback("⚠️ 后台拾取任务停止超时，将由执行器清理流程继续回收")
                except Exception:
                    pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@router.post("/{site_id}/pick/test-action")
async def test_picked_action(site_id: int, payload: dict, db: Session = Depends(get_db)):
    """即时测试当前拾取出的候选动作。"""
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    action = payload.get("action") if isinstance(payload, dict) else None
    if not isinstance(action, dict):
        raise HTTPException(status_code=400, detail="action must be an object")

    from app.core.executor import get_pick_test_executor

    executor = get_pick_test_executor(site_id)
    if executor is None:
        raise HTTPException(status_code=409, detail="当前没有正在进行的拾取会话")

    try:
        result = await executor.test_picked_action(action)
        try:
            log_id = int(executor.context_vars.get("__log_id__") or 0)
        except Exception:
            log_id = 0
        if log_id > 0:
            _attach_download_urls(result, log_id)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"动作测试失败: {format_exception(exc)}")

@router.post("/{site_id}/pick/diagnose")
async def generate_pick_diagnosis(site_id: int, db: Session = Depends(get_db)):
    """在当前拾取会话上按需生成一份结构化诊断报告（方案 §6 按钮触发）。

    复用拾取会话的活 page 采证；需有正在进行的拾取会话（否则 409）。
    返回报告 id/archetype，前端据此跳转诊断报告查看页。
    """
    site = db.query(Site).filter(Site.id == site_id).first()
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    from app.core.executor import get_pick_test_executor

    executor = get_pick_test_executor(site_id)
    if executor is None:
        raise HTTPException(status_code=409, detail="当前没有正在进行的拾取会话")

    try:
        report = await executor.generate_diagnosis_report_now(db)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"生成诊断报告失败: {format_exception(exc)}")
    return {
        "status": "success",
        "report_id": report.id,
        "site_id": report.site_id,
        "archetype": report.archetype,
        "page_url": report.page_url,
    }

@router.get("/{site_id}/logs", response_model=List[ExecutionLogResponse])
def get_site_logs(site_id: int, limit: int = 50, db: Session = Depends(get_db)):
    """获取网站执行日志"""
    logs = LogRepo.list_by_site(db, site_id=site_id, limit=limit)
    return [log_to_response_dict(log, _artifact_urls_for_log) for log in logs]

@router.get("/logs/all", response_model=List[ExecutionLogResponse])
def get_all_logs(
    limit: int = 100,
    site_name: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    db: Session = Depends(get_db),
):
    """获取所有执行日志（支持按网站名称/时间过滤）"""
    logs = LogRepo.list_all(db, limit=limit, site_name=site_name, date_from=date_from, date_to=date_to)
    return [log_to_response_dict(log, _artifact_urls_for_log) for log in logs]

@router.delete("/logs/{log_id:int}")
def delete_log(log_id: int, db: Session = Depends(get_db)):
    """删除执行日志，并同步删除相关调试产物（trace/截图等）"""
    log = LogRepo.get(db, log_id)
    if not log:
        raise HTTPException(status_code=404, detail="Log not found")

    # 先删产物，再删 DB 记录（避免删除记录后 log_id 找不到产物目录）
    delete_artifacts_for_log(log_id)
    LogRepo.delete(db, log)
    LogRepo.commit(db)
    return {"message": "deleted"}


@router.delete("/logs/all")
def delete_all_logs(db: Session = Depends(get_db)):
    """清空所有执行日志，并同步删除相关调试产物目录。"""
    log_ids = LogRepo.ids(db)
    deleted_artifacts = delete_artifacts_for_logs(log_ids)
    deleted_logs = LogRepo.delete_all(db)
    LogRepo.commit(db)
    return {"deleted_logs": int(deleted_logs), "deleted_artifacts": int(deleted_artifacts)}

@router.get("/logs/{log_id}/artifacts/{kind}")
@router.get("/logs/{log_id}/artifacts/{kind}/{filename:path}")
def download_artifact(log_id: int, kind: str, filename: str | None = None):
    """下载调试产物：trace.zip / screenshot.png"""
    base = _artifact_dir_for_log(log_id)
    if kind == "trace":
        path = os.path.join(base, "trace.zip")
        filename = f"trace-log-{log_id}.zip"
    elif kind == "screenshot":
        path = os.path.join(base, "screenshot.png")
        filename = f"screenshot-log-{log_id}.png"
    elif kind == "downloads" and filename:
        safe_name = os.path.basename(filename)
        if safe_name != filename or not safe_name.lower().endswith(".pdf"):
            raise HTTPException(status_code=404, detail="Artifact not found")
        downloads_dir = os.path.abspath(os.path.join(base, "downloads"))
        path = os.path.abspath(os.path.join(downloads_dir, safe_name))
        if os.path.commonpath([downloads_dir, path]) != downloads_dir:
            raise HTTPException(status_code=404, detail="Artifact not found")
        filename = safe_name
    else:
        raise HTTPException(status_code=404, detail="Artifact not found")

    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Artifact not found")

    return FileResponse(path, filename=filename)

@router.post("/{site_id}/cancel")
def cancel_site_execution(site_id: int):
    """取消正在执行的任务"""
    from app.core.executor import cancel_execution
    success = cancel_execution(site_id)
    if success:
        return {"message": "取消成功"}
    else:
        raise HTTPException(status_code=404, detail="没有正在运行的任务")
