from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Link(Base):
    __tablename__ = "links"

    # BIGSERIAL / BIGINT identity in Postgres gives us a strictly unique numeric ID per row.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Unique index makes lookup by short code O(log N) and fast, and prevents duplicates.
    short_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    click_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
