"""
站点 DAO - 站点数据访问对象
"""
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_
from app.dao.base_dao import BaseDAO
from app.models.site import Site


class SiteDAO(BaseDAO[Site]):
    """站点数据访问对象

    提供站点的数据库操作方法。
    """

    def __init__(self, db: Session):
        super().__init__(db, Site)

    def find_enabled(self) -> List[Site]:
        """查询所有已启用的站点

        Returns:
            已启用的站点列表
        """
        return self.db.query(Site).filter(Site.enabled == True).all()

    def find_by_name(self, name: str, exact: bool = True) -> Optional[Site]:
        """根据名称查询站点

        Args:
            name: 站点名称
            exact: 是否精确匹配（True）还是模糊匹配（False）

        Returns:
            站点对象或 None
        """
        if exact:
            return self.db.query(Site).filter(Site.name == name).first()
        else:
            return self.db.query(Site).filter(Site.name.contains(name)).first()

    def search_by_name(self, name: str) -> List[Site]:
        """根据名称模糊搜索站点

        Args:
            name: 搜索关键词

        Returns:
            匹配的站点列表
        """
        return self.db.query(Site).filter(Site.name.contains(name)).all()

    def find_by_url(self, url: str) -> List[Site]:
        """根据 URL 查询站点

        Args:
            url: 站点 URL

        Returns:
            匹配的站点列表
        """
        return self.db.query(Site).filter(Site.url.contains(url)).all()

    def find_by_login_method(self, login_method: str) -> List[Site]:
        """根据认证方式查询站点

        Args:
            login_method: 认证方式（credentials, custom 等）

        Returns:
            匹配的站点列表
        """
        return self.db.query(Site).filter(Site.login_method == login_method).all()

    def find_with_schedule(self) -> List[Site]:
        """查询有定时任务的站点

        Returns:
            配置了 schedule_time 的站点列表
        """
        return self.db.query(Site).filter(
            Site.schedule_time.isnot(None),
            Site.schedule_time != ""
        ).all()

    def search(
        self,
        keyword: Optional[str] = None,
        enabled: Optional[bool] = None,
        login_method: Optional[str] = None
    ) -> List[Site]:
        """综合搜索站点

        Args:
            keyword: 关键词（匹配名称或 URL）
            enabled: 是否启用
            login_method: 认证方式

        Returns:
            匹配的站点列表
        """
        query = self.db.query(Site)

        if keyword:
            query = query.filter(
                or_(
                    Site.name.contains(keyword),
                    Site.url.contains(keyword)
                )
            )

        if enabled is not None:
            query = query.filter(Site.enabled == enabled)

        if login_method:
            query = query.filter(Site.login_method == login_method)

        return query.all()

    def count_by_enabled(self) -> tuple[int, int]:
        """统计启用和禁用的站点数量

        Returns:
            (已启用数量, 已禁用数量)
        """
        enabled_count = self.db.query(Site).filter(Site.enabled == True).count()
        disabled_count = self.db.query(Site).filter(Site.enabled == False).count()
        return (enabled_count, disabled_count)
