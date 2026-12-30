from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routers import links


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="ScaleURL",
    description="High-throughput URL shortener with Redis caching, rate limiting, and async analytics.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["ops"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


# API routers go before the catch-all "/{code}" redirect route so exact paths take priority.
app.include_router(links.router)
app.include_router(links.redirect_router)
