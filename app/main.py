from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import Base, engine
from app.routers import links


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables on startup. (Alembic migrations will replace create_all in a later milestone.)
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="ScaleURL",
    description="A high-throughput URL shortener and analytics service.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["ops"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


# API routers go before the catch-all "/{code}" redirect route so exact paths take priority.
app.include_router(links.router)
app.include_router(links.redirect_router)
