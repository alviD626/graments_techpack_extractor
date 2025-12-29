from fastapi import FastAPI
from app.api.v1.end_points.health_check import router as health_router
from app.api.v1.end_points.techpack_extractor import router as techpack_router

app = FastAPI(title="TechPackExtractor API")

app.include_router(health_router, prefix="/api/v1")
app.include_router(techpack_router, prefix = "/api/v1")