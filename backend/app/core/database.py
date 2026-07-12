from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from .config import settings

engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in settings.DATABASE_URL else {}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def ensure_sqlite_schema(engine_override=None, database_url: str | None = None):
    """SQLite 轻量迁移：在不引入 Alembic 的情况下保证新增列可用。

    说明：本项目偏本机使用，迁移需求以"新增列/兼容老库"为主；后续可再演进到 Alembic。
    """
    url = database_url or settings.DATABASE_URL
    if "sqlite" not in url:
        return

    try:
        eng = engine_override or engine
        with eng.begin() as conn:
            # execution_logs 表迁移
            rows = conn.exec_driver_sql("PRAGMA table_info('execution_logs')").fetchall()
            col_names = {r[1] for r in rows}  # (cid, name, type, notnull, dflt_value, pk)
            if "execution_results" not in col_names:
                # SQLite 对 JSON 类型会当作 TEXT 处理，兼容 SQLAlchemy JSON 序列化
                conn.exec_driver_sql("ALTER TABLE execution_logs ADD COLUMN execution_results JSON")

            # sites 表迁移
            rows = conn.exec_driver_sql("PRAGMA table_info('sites')").fetchall()
            col_names = {r[1] for r in rows}
            if "loop_count" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN loop_count INTEGER DEFAULT 1")
            if "action_interval_ms" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN action_interval_ms INTEGER DEFAULT 0")
            if "keep_logged_in" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN keep_logged_in BOOLEAN DEFAULT 0")
            if "schedule_type" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN schedule_type VARCHAR(20) DEFAULT 'daily'")
            if "schedule_interval_minutes" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN schedule_interval_minutes INTEGER")
            if "schedule_date" not in col_names:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN schedule_date VARCHAR(10)")
    except Exception:
        # 迁移失败不应导致服务无法启动（但可能缺少新功能字段）
        pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
