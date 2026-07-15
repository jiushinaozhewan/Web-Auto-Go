from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


AIProfileId = Literal["local", "online_light", "online_multimodal"]


class AIModelProfile(BaseModel):
    id: AIProfileId
    label: str
    description: str = ""
    enabled: bool = False
    model_name: str = ""
    api_base_url: str = ""
    api_key: str = ""
    has_api_key: bool = False
    token_limit_total: Optional[int] = Field(default=None, ge=1)
    token_used_total: int = Field(default=0, ge=0)


class AIModelProfileUpdate(BaseModel):
    id: AIProfileId
    enabled: bool = False
    model_name: str = ""
    api_base_url: str = ""
    api_key: Optional[str] = None
    token_limit_total: Optional[int] = Field(default=None, ge=1)

    @field_validator("model_name", "api_base_url")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return (value or "").strip()


class AISettingsResponse(BaseModel):
    profiles: list[AIModelProfile]


class AISettingsUpdateRequest(BaseModel):
    profiles: list[AIModelProfileUpdate]


class AIUsageResetResponse(BaseModel):
    profile_id: AIProfileId
    token_used_total: int
