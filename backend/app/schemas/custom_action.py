from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CustomActionBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type_key: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    actions: List[Dict[str, Any]] = Field(default_factory=list)
    enabled: bool = True


class CustomActionCreate(CustomActionBase):
    pass


class CustomActionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    type_key: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    actions: Optional[List[Dict[str, Any]]] = None
    enabled: Optional[bool] = None


class CustomActionResponse(CustomActionBase):
    id: int
    type_key: str
    is_system: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CustomActionListResponse(BaseModel):
    data: List[CustomActionResponse]
    total: int
