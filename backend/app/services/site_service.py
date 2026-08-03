"""
站点服务 - 站点管理业务逻辑

参考 CC-Switch 的 Service 模式，负责：
1. 业务规则校验
2. 多个 DAO 的编排
3. 事务管理
4. 副作用处理（如定时任务重载）
"""
from typing import List, Optional
from sqlalchemy.orm import Session
from app.dao.site_dao import SiteDAO
from app.dao.log_dao import LogDAO
from app.domain.site import Site
from app.schemas.requests.site import SiteCreateRequest, SiteUpdateRequest
from app.core.errors import (
    SiteNotFoundError,
    SiteNameDuplicateError,
    InvalidSiteConfigError,
)
from app.core.credentials_crypto import encrypt_credentials, decrypt_credentials
from app.models.site import ExecutionLog
from app.services.log_service import delete_artifacts_for_logs


class SiteService:
    """站点管理服务

    提供站点的业务逻辑处理。
    """

    def __init__(self, db: Session):
        self.db = db
        self.site_dao = SiteDAO(db)
        self.log_dao = LogDAO(db)

    def list_all(self) -> List[Site]:
        """获取所有站点

        Returns:
            站点列表（凭证已解密）
        """
        sites = self.site_dao.find_all()
        # 解密凭证
        for site in sites:
            site.credentials = decrypt_credentials(site.credentials)
        return sites

    def get_by_id(self, site_id: int) -> Site:
        """获取站点详情

        Args:
            site_id: 站点 ID

        Returns:
            站点对象

        Raises:
            SiteNotFoundError: 站点不存在
        """
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)

        # 解密凭证
        site.credentials = decrypt_credentials(site.credentials)
        return site

    def create(self, request: SiteCreateRequest) -> Site:
        """创建站点

        Args:
            request: 创建请求

        Returns:
            创建的站点对象

        Raises:
            SiteNameDuplicateError: 站点名称重复
            InvalidSiteConfigError: 站点配置无效
        """
        # 1. 检查名称重复
        existing = self.site_dao.find_by_name(request.name, exact=True)
        if existing:
            raise SiteNameDuplicateError(request.name)

        # 2. 验证动作配置
        self._validate_actions(request.actions)

        # 3. 加密凭证
        encrypted_creds = encrypt_credentials(request.credentials)

        # 4. 创建站点
        site = self.site_dao.create({
            "name": request.name,
            "url": request.url,
            "login_method": request.login_method,
            "credentials": encrypted_creds,
            "actions": request.actions,
            "enabled": request.enabled,
            "keep_logged_in": request.keep_logged_in,
            "schedule_type": request.schedule_type,
            "schedule_time": request.schedule_time,
            "schedule_interval_minutes": request.schedule_interval_minutes,
            "schedule_date": request.schedule_date,
            "preferred_captcha_strategy_id": request.preferred_captcha_strategy_id,
            "auth_check_url": request.auth_check_url,
            "auth_success_selector": request.auth_success_selector,
            "auth_failure_selector": request.auth_failure_selector,
        })

        self.db.commit()

        # 5. 触发定时任务重载
        self._reload_scheduler()

        # 6. 返回前解密凭证
        site.credentials = decrypt_credentials(site.credentials)
        return site

    def update(self, site_id: int, request: SiteUpdateRequest) -> Site:
        """更新站点

        Args:
            site_id: 站点 ID
            request: 更新请求

        Returns:
            更新后的站点对象

        Raises:
            SiteNotFoundError: 站点不存在
            SiteNameDuplicateError: 站点名称重复
            InvalidSiteConfigError: 站点配置无效
        """
        # 1. 检查存在性
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)

        # 2. 准备更新数据
        update_data = request.model_dump(exclude_unset=True)
        should_delete_auth_state = (
            bool(getattr(site, "keep_logged_in", False))
            and update_data.get("keep_logged_in") is False
        )

        # 3. 检查名称重复
        if "name" in update_data and update_data["name"] != site.name:
            existing = self.site_dao.find_by_name(update_data["name"], exact=True)
            if existing:
                raise SiteNameDuplicateError(update_data["name"])

        # 4. 验证动作配置
        if "actions" in update_data:
            self._validate_actions(update_data["actions"])

        # 5. 加密凭证
        if "credentials" in update_data:
            update_data["credentials"] = encrypt_credentials(update_data["credentials"])

        # 6. 更新站点
        updated_site = self.site_dao.update(site_id, update_data)
        self.db.commit()
        if should_delete_auth_state:
            try:
                from app.core.executor import delete_persistent_auth_state_for_site

                delete_persistent_auth_state_for_site(site_id)
            except Exception:
                pass

        # 7. 触发定时任务重载
        self._reload_scheduler()

        # 8. 返回前解密凭证
        if updated_site:
            updated_site.credentials = decrypt_credentials(updated_site.credentials)
        return updated_site

    def delete(self, site_id: int) -> None:
        """删除站点

        Args:
            site_id: 站点 ID

        Raises:
            SiteNotFoundError: 站点不存在
        """
        # 1. 检查存在性
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)

        # 2. 删除关联日志产物与日志（级联删除）
        log_ids = [
            row[0]
            for row in self.db.query(ExecutionLog.id)
            .filter(ExecutionLog.site_id == site_id)
            .all()
        ]
        delete_artifacts_for_logs(log_ids)
        self.log_dao.delete_by_site_id(site_id)

        # 3. 删除站点
        self.site_dao.delete(site_id)

        self.db.commit()
        try:
            from app.core.executor import delete_persistent_auth_state_for_site

            delete_persistent_auth_state_for_site(site_id)
        except Exception:
            pass

        # 4. 触发定时任务重载
        self._reload_scheduler()

    def toggle_enabled(self, site_id: int) -> Site:
        """切换站点启用状态

        Args:
            site_id: 站点 ID

        Returns:
            更新后的站点对象

        Raises:
            SiteNotFoundError: 站点不存在
        """
        site = self.site_dao.find_by_id(site_id)
        if not site:
            raise SiteNotFoundError(site_id)

        updated_site = self.site_dao.update(site_id, {"enabled": not site.enabled})
        self.db.commit()

        self._reload_scheduler()

        if updated_site:
            updated_site.credentials = decrypt_credentials(updated_site.credentials)
        return updated_site

    def search(
        self,
        keyword: Optional[str] = None,
        enabled: Optional[bool] = None
    ) -> List[Site]:
        """搜索站点

        Args:
            keyword: 搜索关键词
            enabled: 是否启用

        Returns:
            匹配的站点列表
        """
        sites = self.site_dao.search(keyword=keyword, enabled=enabled)
        for site in sites:
            site.credentials = decrypt_credentials(site.credentials)
        return sites

    def get_statistics(self) -> dict:
        """获取站点统计信息

        Returns:
            统计信息字典
        """
        enabled_count, disabled_count = self.site_dao.count_by_enabled()
        total = enabled_count + disabled_count

        return {
            "total": total,
            "enabled": enabled_count,
            "disabled": disabled_count,
        }

    # ========================================================================
    # 私有方法
    # ========================================================================

    def _validate_actions(self, actions: List[dict], path: str = "Action") -> None:
        """验证动作配置

        Args:
            actions: 动作列表

        Raises:
            InvalidSiteConfigError: 动作配置无效
        """
        if not isinstance(actions, list):
            raise InvalidSiteConfigError("Actions must be a list")

        for i, action in enumerate(actions):
            action_path = f"{path} {i}"
            if not isinstance(action, dict):
                raise InvalidSiteConfigError(f"{action_path} must be a dict")

            if "type" not in action:
                raise InvalidSiteConfigError(f"{action_path} missing 'type' field")

            action_type = str(action["type"])
            is_custom_action = action_type == "custom_action" or action_type.startswith("custom:")

            # 基础类型验证
            if not is_custom_action and action_type not in [
                "navigate", "click", "fill", "wait", "delay", "drag",
                "pick", "extract", "extract_storage", "set_header",
                "api_request", "solve_captcha", "group", "if",
                "for_each", "assert", "record_failure", "record_result",
                "find_colors", "ai_interaction", "eval",
            ]:
                raise InvalidSiteConfigError(
                    f"Invalid action type: {action_type}",
                    {"action_index": i, "action_type": action_type}
                )

            # 特定类型的字段验证
            if action_type == "navigate" and "url" not in action:
                raise InvalidSiteConfigError(f"{action_path} (navigate) missing 'url'")

            if action_type == "click" and "selector" not in action:
                raise InvalidSiteConfigError(f"{action_path} (click) missing 'selector'")

            if action_type == "fill":
                if "selector" not in action:
                    raise InvalidSiteConfigError(f"{action_path} (fill) missing 'selector'")
                if "value" not in action:
                    raise InvalidSiteConfigError(f"{action_path} (fill) missing 'value'")

            if action_type == "find_colors":
                points = action.get("points")
                if not isinstance(points, list) or len(points) == 0:
                    raise InvalidSiteConfigError(f"{action_path} (find_colors) missing 'points'")
                for point_index, point in enumerate(points):
                    if not isinstance(point, dict):
                        raise InvalidSiteConfigError(
                            f"{action_path} (find_colors) point {point_index} must be a dict"
                        )
                    for field in ("x", "y", "color"):
                        if field not in point:
                            raise InvalidSiteConfigError(
                                f"{action_path} (find_colors) point {point_index} missing '{field}'"
                            )

            if action_type == "ai_interaction":
                if not str(action.get("prompt") or "").strip():
                    raise InvalidSiteConfigError(f"{action_path} (ai_interaction) missing 'prompt'")
                if not str(action.get("save_as") or "").strip():
                    raise InvalidSiteConfigError(f"{action_path} (ai_interaction) missing 'save_as'")

            if action_type == "eval":
                if not str(action.get("script") or "").strip():
                    raise InvalidSiteConfigError(f"{action_path} (eval) missing 'script'")
                eval_mode = str(action.get("mode") or "write").strip().lower()
                if eval_mode not in ("read", "write"):
                    raise InvalidSiteConfigError(
                        f"{action_path} (eval) invalid 'mode' (expected read|write)"
                    )

            if is_custom_action:
                if "actions" not in action or not isinstance(action.get("actions"), list):
                    raise InvalidSiteConfigError(f"{action_path} ({action_type}) missing 'actions'")
                self._validate_actions(action.get("actions") or [], f"{action_path}.{action_type}")

            if action_type in ("group", "for_each"):
                child_actions = action.get("actions", [])
                if child_actions is not None and not isinstance(child_actions, list):
                    raise InvalidSiteConfigError(f"{action_path} ({action_type}) 'actions' must be a list")
                self._validate_actions(child_actions or [], f"{action_path}.{action_type}")

            if action_type == "if":
                for branch in ("then", "else"):
                    branch_actions = action.get(branch, [])
                    if branch_actions is not None and not isinstance(branch_actions, list):
                        raise InvalidSiteConfigError(f"{action_path} (if) '{branch}' must be a list")
                    self._validate_actions(branch_actions or [], f"{action_path}.{branch}")

    def _reload_scheduler(self) -> None:
        """重载定时任务

        触发定时任务系统重新加载站点配置。
        """
        try:
            from app.tasks.scheduler import scheduler
            scheduler.reload_tasks()
        except Exception:
            # 定时任务重载失败不影响主流程
            pass
