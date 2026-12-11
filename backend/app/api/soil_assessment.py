from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query

from sqlalchemy.orm import Session

from app.database.dependencies import get_db

from app.schemas.soil_assessment_schema import (
    SoilAssessmentResponse
)

from app.services.soil_assessment_service import (
    assess_soil,
    save_soil_assessment
)

from app.services.sensor_service import (
    get_latest_sensor_reading
)

router = APIRouter(
    prefix="/soil",
    tags=["Soil Assessment"]
)


@router.get(
    "/analyze",
    response_model=SoilAssessmentResponse
)
def analyze_soil(
    crop: Optional[str] = Query(
        None,
        description="Crop type for crop-specific scoring (Tomato, Onion, Maize)"
    ),
    db: Session = Depends(get_db)
):

    sensor = get_latest_sensor_reading(db)

    if sensor is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "No sensor readings available yet. "
                "Upload sensor data first."
            )
        )

    result = assess_soil(
        sensor.nitrogen,
        sensor.phosphorus,
        sensor.potassium,
        sensor.ph,
        sensor.soil_moisture,
        crop=crop,
        ec=sensor.ec if hasattr(sensor, "ec") else None,
    )

    assessment = save_soil_assessment(
        db,
        result,
        sensor.soil_moisture,
        sensor.ph,
        sensor.nitrogen,
        sensor.phosphorus,
        sensor.potassium
    )

    return assessment