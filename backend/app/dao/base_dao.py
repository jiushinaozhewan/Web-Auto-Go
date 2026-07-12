"""
DAO 基类 - 通用数据访问对象

参考 CC-Switch 的 DAO 模式，提供可复用的数据库操作。
"""
from typing import TypeVar, Generic, Type, List, Optional, Dict, Any
from sqlalchemy.orm import Session
from app.core.database import Base

T = TypeVar('T', bound=Base)


class BaseDAO(Generic[T]):
    """通用 DAO 基类

    提供 CRUD 基础操作，具体 DAO 可继承并扩展。

    Example:
        class SiteDAO(BaseDAO[Site]):
            def __init__(self, db: Session):
                super().__init__(db, Site)

            def find_enabled(self) -> List[Site]:
                return self.db.query(Site).filter(Site.enabled == True).all()
    """

    def __init__(self, db: Session, model: Type[T]):
        """初始化 DAO

        Args:
            db: 数据库会话
            model: ORM 模型类
        """
        self.db = db
        self.model = model

    def find_all(
        self,
        limit: Optional[int] = None,
        offset: int = 0,
        order_by: Optional[Any] = None
    ) -> List[T]:
        """查询所有记录

        Args:
            limit: 限制返回数量
            offset: 偏移量
            order_by: 排序字段（如 Model.created_at.desc()）

        Returns:
            记录列表
        """
        query = self.db.query(self.model)

        if order_by is not None:
            query = query.order_by(order_by)

        if offset > 0:
            query = query.offset(offset)

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def find_by_id(self, id: int) -> Optional[T]:
        """根据 ID 查询单条记录

        Args:
            id: 记录 ID

        Returns:
            记录对象或 None
        """
        return self.db.query(self.model).filter(self.model.id == id).first()

    def find_by_ids(self, ids: List[int]) -> List[T]:
        """根据 ID 列表批量查询

        Args:
            ids: ID 列表

        Returns:
            记录列表
        """
        if not ids:
            return []
        return self.db.query(self.model).filter(self.model.id.in_(ids)).all()

    def create(self, data: Dict[str, Any]) -> T:
        """创建记录

        Args:
            data: 字段数据字典

        Returns:
            创建的记录对象
        """
        obj = self.model(**data)
        self.db.add(obj)
        self.db.flush()  # 使用 flush 而不是 commit，由外层控制事务
        self.db.refresh(obj)
        return obj

    def create_batch(self, data_list: List[Dict[str, Any]]) -> List[T]:
        """批量创建记录

        Args:
            data_list: 数据字典列表

        Returns:
            创建的记录列表
        """
        objects = [self.model(**data) for data in data_list]
        self.db.add_all(objects)
        self.db.flush()
        for obj in objects:
            self.db.refresh(obj)
        return objects

    def update(self, id: int, data: Dict[str, Any]) -> Optional[T]:
        """更新记录

        Args:
            id: 记录 ID
            data: 要更新的字段数据

        Returns:
            更新后的记录对象或 None
        """
        obj = self.find_by_id(id)
        if not obj:
            return None

        for key, value in data.items():
            if hasattr(obj, key):
                setattr(obj, key, value)

        self.db.flush()
        self.db.refresh(obj)
        return obj

    def update_batch(self, updates: List[Dict[str, Any]]) -> List[T]:
        """批量更新记录

        Args:
            updates: 更新数据列表，每项需包含 'id' 字段

        Returns:
            更新后的记录列表
        """
        updated_objects = []
        for update_data in updates:
            obj_id = update_data.pop('id')
            obj = self.update(obj_id, update_data)
            if obj:
                updated_objects.append(obj)
        return updated_objects

    def delete(self, id: int) -> bool:
        """删除记录

        Args:
            id: 记录 ID

        Returns:
            是否删除成功
        """
        obj = self.find_by_id(id)
        if not obj:
            return False

        self.db.delete(obj)
        self.db.flush()
        return True

    def delete_by_ids(self, ids: List[int]) -> int:
        """批量删除记录

        Args:
            ids: ID 列表

        Returns:
            删除的记录数量
        """
        if not ids:
            return 0

        count = self.db.query(self.model).filter(self.model.id.in_(ids)).delete(
            synchronize_session=False
        )
        self.db.flush()
        return count

    def delete_all(self) -> int:
        """删除所有记录（慎用）

        Returns:
            删除的记录数量
        """
        count = self.db.query(self.model).delete(synchronize_session=False)
        self.db.flush()
        return count

    def count(self) -> int:
        """统计记录总数

        Returns:
            记录数量
        """
        return self.db.query(self.model).count()

    def exists(self, id: int) -> bool:
        """检查记录是否存在

        Args:
            id: 记录 ID

        Returns:
            是否存在
        """
        return self.db.query(self.model.id).filter(self.model.id == id).first() is not None

    def commit(self) -> None:
        """提交事务

        注意：通常由 Service 层统一管理事务，DAO 层使用 flush。
        此方法仅在特殊场景使用。
        """
        self.db.commit()

    def rollback(self) -> None:
        """回滚事务

        注意：通常由 Service 层统一管理事务。
        """
        self.db.rollback()

    def refresh(self, obj: T) -> None:
        """刷新对象状态

        Args:
            obj: 要刷新的对象
        """
        self.db.refresh(obj)
