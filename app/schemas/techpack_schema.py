from pydantic import BaseModel
from typing import List, Optional


# class Measurement(BaseModel):
#     size_name: str
#     code: str
#     desciption : str
#     spec_value : str
#     until: str = "cm" 

from pydantic import BaseModel
from typing import Optional


class TechPackSchema(BaseModel):
    market: Optional[str] = None
    category: Optional[str] = None
    fabric_type: Optional[str] = None
    buyer_design_no: Optional[str] = None

