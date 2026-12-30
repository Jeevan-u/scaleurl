from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analytics import publish_click
from app.cache import (
    EXPIRED,
    HIT,
    NOT_FOUND,
    get_cached_url,
    invalidate_cache,
    set_cached_url,
    set_negative_cache,
)
from app.config import settings
from app.database import get_db
from app.models import ClickEvent, Link
from app.rate_limit import check_rate_limit
from app.schemas import AnalyticsResponse, LinkCreate, LinkResponse
from app.shortener import RESERVED_CODES, encode_base62, random_code

router = APIRouter(prefix="/api/v1/links", tags=["links"])
redirect_router = APIRouter(tags=["redirect"])


def _is_expired(link: Link) -> bool:
    if link.expires_at is None:
        return False
    exp = link.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return exp <= datetime.now(timezone.utc)


def _to_response(link: Link) -> LinkResponse:
    return LinkResponse(
        short_code=link.short_code,
        short_url=f"{settings.base_url.rstrip('/')}/{link.short_code}",
        original_url=link.original_url,
        click_count=link.click_count,
        created_at=link.created_at,
        expires_at=link.expires_at,
    )


@router.post(
    "",
    response_model=LinkResponse,
    status_code=201,
    dependencies=[Depends(check_rate_limit)],
)
def create_link(payload: LinkCreate, db: Session = Depends(get_db)) -> LinkResponse:
    """Create a short link (auto-generated Base62 code or a custom alias)."""
    expires_at = (
        datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours)
        if payload.expires_in_hours
        else None
    )

    if payload.custom_code:
        if payload.custom_code.lower() in RESERVED_CODES:
            raise HTTPException(status_code=400, detail="This code is reserved")

        existing = db.scalar(select(Link).where(Link.short_code == payload.custom_code))
        if existing is not None:
            raise HTTPException(status_code=409, detail="Custom code already in use")

        link = Link(
            original_url=str(payload.url),
            short_code=payload.custom_code,
            is_custom=True,
            expires_at=expires_at,
        )
        db.add(link)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Custom code already in use") from exc
    else:
        link = Link(
            original_url=str(payload.url),
            short_code=f"t_{uuid4().hex[:20]}",
            is_custom=False,
            expires_at=expires_at,
        )
        db.add(link)
        try:
            db.flush()
            link.short_code = encode_base62(link.id)
            # A custom alias may already own encode_base62(id); retry with random code if so.
            conflict = db.scalar(
                select(Link.id).where(Link.short_code == link.short_code, Link.id != link.id)
            )
            if conflict is not None:
                for _ in range(5):
                    candidate = random_code(6)
                    if not db.scalar(select(Link.id).where(Link.short_code == candidate)):
                        link.short_code = candidate
                        break
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Could not generate unique code") from exc

    db.refresh(link)
    return _to_response(link)


@router.get("/{code}/analytics", response_model=AnalyticsResponse)
def get_link_analytics(code: str, db: Session = Depends(get_db)) -> AnalyticsResponse:
    link = db.scalar(select(Link).where(Link.short_code == code))
    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")

    recent = db.scalars(
        select(ClickEvent.clicked_at)
        .where(ClickEvent.short_code == code)
        .order_by(ClickEvent.clicked_at.desc())
        .limit(10)
    ).all()
    return AnalyticsResponse(
        short_code=link.short_code,
        total_clicks=link.click_count,
        recent_click_timestamps=list(recent),
    )


@router.get("/{code}", response_model=LinkResponse)
def get_link_stats(code: str, db: Session = Depends(get_db)) -> LinkResponse:
    link = db.scalar(select(Link).where(Link.short_code == code))
    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")
    return _to_response(link)


@redirect_router.get("/{code}")
def redirect_to_original(code: str, db: Session = Depends(get_db)) -> RedirectResponse:
    """Resolve a short code. Uses Redis cache-aside first, falls back to PostgreSQL on miss."""
    status, cached_url = get_cached_url(code)
    if status == HIT:
        publish_click(code)
        return RedirectResponse(url=cached_url, status_code=settings.redirect_status_code)
    if status == NOT_FOUND:
        raise HTTPException(status_code=404, detail="Short link not found")
    if status == EXPIRED:
        raise HTTPException(status_code=410, detail="This short link has expired")

    link = db.scalar(select(Link).where(Link.short_code == code))
    if link is None:
        set_negative_cache(code)
        raise HTTPException(status_code=404, detail="Short link not found")
    if _is_expired(link):
        invalidate_cache(code)
        raise HTTPException(status_code=410, detail="This short link has expired")

    exp_epoch = None
    if link.expires_at is not None:
        exp = link.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        exp_epoch = exp.timestamp()

    set_cached_url(code, link.original_url, expires_at_epoch=exp_epoch)
    publish_click(code)

    return RedirectResponse(url=link.original_url, status_code=settings.redirect_status_code)
