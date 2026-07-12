from fastapi import APIRouter
from app.core.templates import get_all_templates, get_template

router = APIRouter()

@router.get("/")
def list_templates():
    """获取所有网站模板"""
    return get_all_templates()

@router.get("/{template_id}")
def get_template_detail(template_id: str):
    """获取模板详情"""
    template = get_template(template_id)
    if not template:
        return {"error": "Template not found"}
    return template
