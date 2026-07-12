"""
领域模型 - 站点

领域模型是业务核心对象，独立于持久化框架。
当前阶段：暂时复用 ORM 模型，后续可以解耦。
"""

# 当前阶段暂时复用 ORM 模型
# 未来可以定义纯领域对象，与数据库模型解耦
from app.models.site import Site, ExecutionLog

__all__ = ["Site", "ExecutionLog"]
