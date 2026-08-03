from sqlalchemy import Column, Integer, String, Boolean, Text, DateTime, JSON
from sqlalchemy.sql import func
from app.core.database import Base

class Site(Base):
    __tablename__ = "sites"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    url = Column(String(500), nullable=False)
    enabled = Column(Boolean, default=True)
    keep_logged_in = Column(Boolean, default=False)
    login_method = Column(String(50), nullable=False)
    schedule_type = Column(String(20), default="daily")
    schedule_time = Column(String(10), default="06:00")
    schedule_interval_minutes = Column(Integer, nullable=True)
    schedule_date = Column(String(10), nullable=True)
    preferred_captcha_strategy_id = Column(String(100), nullable=True)
    auth_check_url = Column(String(500), nullable=True)
    auth_success_selector = Column(String(1000), nullable=True)
    auth_failure_selector = Column(String(1000), nullable=True)
    credentials = Column(JSON, default=dict)
    actions = Column(JSON, default=list)
    loop_count = Column(Integer, default=1)  # 动作循环次数
    action_interval_ms = Column(Integer, default=0)  # 动作执行间隔（毫秒）
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

class ExecutionLog(Base):
    __tablename__ = "execution_logs"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(Integer, nullable=False)
    site_name = Column(String(100))
    status = Column(String(20))  # success, error, running
    message = Column(Text)
    # 结构化执行结果（支持多条），便于前端展示与后续导出/诊断
    execution_results = Column(JSON, default=list)
    duration = Column(Integer)  # seconds
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class CaptchaStrategyStat(Base):
    __tablename__ = "captcha_strategy_stats"

    id = Column(Integer, primary_key=True, index=True)
    strategy_id = Column(String(100), unique=True, nullable=False)
    success_count = Column(Integer, default=0)
    failure_count = Column(Integer, default=0)
    avg_latency_ms = Column(Integer, default=0)
    last_error = Column(String(500), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class CaptchaManualTask(Base):
    __tablename__ = "captcha_manual_tasks"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(Integer, nullable=False)
    strategies = Column(JSON, default=list)
    status = Column(String(20), default="pending")
    image_base64 = Column(Text, nullable=True)
    image_url = Column(String(1000), nullable=True)
    result_text = Column(String(500), nullable=True)
    error_message = Column(String(500), nullable=True)
    payload = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)

class AppSetting(Base):
    __tablename__ = "app_settings"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, nullable=False, index=True)
    value = Column(JSON, default=dict)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class CustomAction(Base):
    __tablename__ = "custom_actions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    type_key = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(String(500), nullable=True)
    scope = Column(String(20), nullable=False, default="global", index=True)
    site_id = Column(Integer, nullable=True, index=True)
    source = Column(String(100), nullable=True, index=True)
    origin_report_id = Column(Integer, nullable=True, index=True)
    actions = Column(JSON, default=list)
    params_schema = Column(JSON, nullable=True)  # 变量占位定义（可选，引用时渲染变量输入）
    enabled = Column(Boolean, default=True)
    is_system = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class DiagnosisReport(Base):
    """结构化诊断报告（Phase 1 · §6）。

    存储：表存元数据 + 证据包 JSON（可查询/列表）；截图等二进制走
    ARTIFACTS_DIR/report_{id}/ 并在 screenshot_path 存相对路径。
    site_id / execution_log_id 均可空——报告可由按钮独立触发（无关联执行）。
    纯新增表，由启动期 Base.metadata.create_all 建出，旧库零影响。
    """

    __tablename__ = "diagnosis_reports"

    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(Integer, nullable=True, index=True)
    execution_log_id = Column(Integer, nullable=True, index=True)
    page_url = Column(String(1000), nullable=True)
    archetype = Column(String(30), nullable=True, index=True)
    evidence = Column(JSON, default=dict)  # 完整证据包（皇冠资产）
    screenshot_path = Column(String(1000), nullable=True)  # 相对 ARTIFACTS_DIR 的截图路径
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class AISuggestion(Base):
    """AI 建议候选集（Phase 2 · §7）。

    一次"报告 → AI → 候选"生成的落库结果。candidates 存规整后的候选数组
    （已带派生 risk_tier，见 core/ai_suggestion.py）；raw_text 留存 AI 原文供审计/复现。
    report_id 裸 Integer 索引引用 diagnosis_reports（与本库既有约定一致，不加 FK 约束）。
    纯新增表，由启动期 Base.metadata.create_all 建出，旧库零影响。
    """

    __tablename__ = "ai_suggestions"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(Integer, nullable=True, index=True)
    profile_id = Column(String(50), nullable=True)
    model_name = Column(String(200), nullable=True)
    candidates = Column(JSON, default=list)  # List[AICandidate] 序列化（含派生 risk_tier）
    raw_text = Column(Text, nullable=True)  # AI 原始响应（审计/复现）
    used_tokens = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
