from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl


class LinkCreate(BaseModel):
    url: HttpUrl = Field(..., description="Destination URL to shorten")
    custom_code: str | None = Field(
        default=None,
        min_length=3,
        max_length=20,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description="Optional custom alias (3-20 letters, digits, - or _)",
    )
    expires_in_hours: int | None = Field(
        default=None,
        gt=0,
        le=24 * 365,
        description="Optional link lifetime in hours",
    )


class LinkResponse(BaseModel):
    short_code: str
    short_url: str
    original_url: str
    click_count: int
    created_at: datetime
    expires_at: datetime | None = None


class AnalyticsResponse(BaseModel):
    short_code: str
    total_clicks: int
    recent_click_timestamps: list[datetime]
