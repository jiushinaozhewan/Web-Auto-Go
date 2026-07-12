"""
统一错误处理模块

参考 CC-Switch 的 thiserror 风格，定义应用级错误体系。
"""
from typing import Optional, Dict, Any
from enum import Enum


class ErrorCode(str, Enum):
    """错误码定义"""
    # 通用错误
    INTERNAL_ERROR = "INTERNAL_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"

    # 业务错误 - 站点
    SITE_NOT_FOUND = "SITE_NOT_FOUND"
    SITE_NAME_DUPLICATE = "SITE_NAME_DUPLICATE"
    INVALID_SITE_CONFIG = "INVALID_SITE_CONFIG"

    # 业务错误 - 执行
    EXECUTION_FAILED = "EXECUTION_FAILED"
    EXECUTION_TIMEOUT = "EXECUTION_TIMEOUT"
    EXECUTION_CANCELLED = "EXECUTION_CANCELLED"
    NO_RUNNING_EXECUTION = "NO_RUNNING_EXECUTION"

    # 业务错误 - 动作
    INVALID_ACTIONS = "INVALID_ACTIONS"
    INVALID_ACTION_TYPE = "INVALID_ACTION_TYPE"
    INVALID_SELECTOR = "INVALID_SELECTOR"

    # 业务错误 - 凭证
    CREDENTIAL_DECRYPT_FAILED = "CREDENTIAL_DECRYPT_FAILED"
    CREDENTIAL_ENCRYPT_FAILED = "CREDENTIAL_ENCRYPT_FAILED"

    # 业务错误 - 日志
    LOG_NOT_FOUND = "LOG_NOT_FOUND"
    ARTIFACT_NOT_FOUND = "ARTIFACT_NOT_FOUND"


class AppError(Exception):
    """应用统一异常基类

    所有业务异常都应该继承此类，提供统一的错误响应格式。
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        status_code: int = 500
    ):
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code
        super().__init__(message)

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式，用于 API 响应"""
        return {
            "error": {
                "code": self.code.value,
                "message": self.message,
                "details": self.details
            }
        }

    def __str__(self) -> str:
        return f"[{self.code.value}] {self.message}"

    def __repr__(self) -> str:
        return f"AppError(code={self.code.value}, message={self.message}, status_code={self.status_code})"


# ============================================================================
# 通用异常
# ============================================================================

class NotFoundError(AppError):
    """资源未找到（404）"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(ErrorCode.NOT_FOUND, message, details, 404)


class ValidationError(AppError):
    """验证错误（400）"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(ErrorCode.VALIDATION_ERROR, message, details, 400)


class UnauthorizedError(AppError):
    """未授权（401）"""
    def __init__(self, message: str = "Unauthorized", details: Optional[Dict] = None):
        super().__init__(ErrorCode.UNAUTHORIZED, message, details, 401)


class ForbiddenError(AppError):
    """禁止访问（403）"""
    def __init__(self, message: str = "Forbidden", details: Optional[Dict] = None):
        super().__init__(ErrorCode.FORBIDDEN, message, details, 403)


class InternalError(AppError):
    """内部错误（500）"""
    def __init__(self, message: str = "Internal server error", details: Optional[Dict] = None):
        super().__init__(ErrorCode.INTERNAL_ERROR, message, details, 500)


# ============================================================================
# 业务异常 - 站点
# ============================================================================

class SiteNotFoundError(AppError):
    """站点未找到"""
    def __init__(self, site_id: int):
        super().__init__(
            ErrorCode.SITE_NOT_FOUND,
            f"Site {site_id} not found",
            {"site_id": site_id},
            404
        )


class SiteNameDuplicateError(AppError):
    """站点名称重复"""
    def __init__(self, name: str):
        super().__init__(
            ErrorCode.SITE_NAME_DUPLICATE,
            f"Site name '{name}' already exists",
            {"name": name},
            400
        )


class InvalidSiteConfigError(AppError):
    """站点配置无效"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(ErrorCode.INVALID_SITE_CONFIG, message, details, 400)


# ============================================================================
# 业务异常 - 执行
# ============================================================================

class ExecutionError(AppError):
    """执行失败"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(ErrorCode.EXECUTION_FAILED, message, details, 500)


class ExecutionTimeoutError(AppError):
    """执行超时"""
    def __init__(self, timeout: int):
        super().__init__(
            ErrorCode.EXECUTION_TIMEOUT,
            f"Execution timeout after {timeout} seconds",
            {"timeout": timeout},
            500
        )


class ExecutionCancelledError(AppError):
    """执行已取消"""
    def __init__(self):
        super().__init__(
            ErrorCode.EXECUTION_CANCELLED,
            "Execution was cancelled by user",
            {},
            400
        )


class NoRunningExecutionError(AppError):
    """没有正在运行的执行任务"""
    def __init__(self, site_id: int):
        super().__init__(
            ErrorCode.NO_RUNNING_EXECUTION,
            f"No running execution for site {site_id}",
            {"site_id": site_id},
            404
        )


# ============================================================================
# 业务异常 - 动作
# ============================================================================

class InvalidActionsError(AppError):
    """动作配置无效"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(ErrorCode.INVALID_ACTIONS, message, details, 400)


class InvalidActionTypeError(AppError):
    """动作类型无效"""
    def __init__(self, action_type: str):
        super().__init__(
            ErrorCode.INVALID_ACTION_TYPE,
            f"Invalid action type: {action_type}",
            {"action_type": action_type},
            400
        )


class InvalidSelectorError(AppError):
    """选择器无效"""
    def __init__(self, selector: str):
        super().__init__(
            ErrorCode.INVALID_SELECTOR,
            f"Invalid selector: {selector}",
            {"selector": selector},
            400
        )


# ============================================================================
# 业务异常 - 凭证
# ============================================================================

class CredentialDecryptFailedError(AppError):
    """凭证解密失败"""
    def __init__(self):
        super().__init__(
            ErrorCode.CREDENTIAL_DECRYPT_FAILED,
            "Failed to decrypt credentials",
            {},
            500
        )


class CredentialEncryptFailedError(AppError):
    """凭证加密失败"""
    def __init__(self):
        super().__init__(
            ErrorCode.CREDENTIAL_ENCRYPT_FAILED,
            "Failed to encrypt credentials",
            {},
            500
        )


# ============================================================================
# 业务异常 - 日志
# ============================================================================

class LogNotFoundError(AppError):
    """日志未找到"""
    def __init__(self, log_id: int):
        super().__init__(
            ErrorCode.LOG_NOT_FOUND,
            f"Log {log_id} not found",
            {"log_id": log_id},
            404
        )


class ArtifactNotFoundError(AppError):
    """产物未找到"""
    def __init__(self, artifact_type: str):
        super().__init__(
            ErrorCode.ARTIFACT_NOT_FOUND,
            f"Artifact '{artifact_type}' not found",
            {"artifact_type": artifact_type},
            404
        )
