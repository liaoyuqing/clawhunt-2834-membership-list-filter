from fastapi import FastAPI

from app.routers.memberships import router as memberships_router

app = FastAPI(
    title="Membership Space CRM API",
    version="1.0.0",
    description="CRM membership list with expiry, tier distribution and renewal filters.",
)
app.include_router(memberships_router)


@app.get("/healthz", tags=["ops"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}