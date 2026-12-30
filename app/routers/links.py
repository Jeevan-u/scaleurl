from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Link
from app.schemas import LinkCreate, LinkResponse
from app.shortener import encode_base62

router = APIRouter(prefix="/api/v1/links", tags=["links"])
redirect_router = APIRouter(tags=["redirect"])


def _to_response(link: Link) -> LinkResponse:
    return LinkResponse(
        short_code=link.short_code,
        short_url=f"{settings.base_url.rstrip('/')}/{link.short_code}",
        original_url=link.original_url,
        click_count=link.click_count,
        created_at=link.created_at,
    )


@router.post("", response_model=LinkResponse, status_code=201)
def create_link(payload: LinkCreate, db: Session = Depends(get_db)) -> LinkResponse:
    """Create a short URL by encoding the database's unique numeric ID in Base62.

    Steps:
      1. Insert the row with a temporary unique placeholder code and flush to obtain link.id.
      2. Encode link.id in Base62 to get a collision-free short code.
      3. Commit once so both the ID and final short code persist atomically.
    """
    link = Link(original_url=str(payload.url), short_code=f"tmp_{uuid4().hex[:16]}")
    db.add(link)

    try:
        db.flush()  # assigns link.id from Postgres sequence without committing yet
        link.short_code = encode_base62(link.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Short code already exists") from exc

    db.refresh(link)
    return _to_response(link)


@router.get("/{code}", response_model=LinkResponse)
def get_link_stats(code: str, db: Session = Depends(get_db)) -> LinkResponse:
    """Return link metadata and current click count without redirecting."""
    link = db.scalar(select(Link).where(Link.short_code == code))
    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")
    return _to_response(link)


@redirect_router.get("/{code}")
def redirect_to_original(code: str, db: Session = Depends(get_db)) -> RedirectResponse:
    """Resolve a short code, record the click, and redirect to the original URL."""
    link = db.scalar(select(Link).where(Link.short_code == code))
    if link is None:
        raise HTTPException(status_code=404, detail="Short link not found")

    link.click_count += 1
    db.commit()

    return RedirectResponse(
        url=link.original_url,
        status_code=settings.redirect_status_code,
    )
