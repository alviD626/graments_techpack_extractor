from fastapi import APIRouter, UploadFile, File
from app.services.techpack_service import extract_techpack_data
from app.schemas.techpack_schema import TechPackSchema

router = APIRouter(tags=["Techpack"])


@router.post("/extract", response_model=TechPackSchema)
async def extract(pdf: UploadFile = File(...)):
    """
    Receive a techpack PDF and return:
    market, category, fabric_type, buyer_design_no.
    """
    raw = await extract_techpack_data(pdf)
    return TechPackSchema(**raw)
