from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models.soil_assessment_schema import SoilAssessment
from app.utils.thresholds import (
    CROP_THRESHOLDS,
    PARAMETER_WEIGHTS,
    PARAMETER_LABELS,
)


def _score_parameter(value, band):
    """
    Score a single soil parameter against its (min, opt_low, opt_high, max)
    band.  Returns a float between 0.0 and 1.0:
      - Inside the optimal band  -> 1.0
      - Between min/max and the optimal edge -> linear partial credit
      - Outside min/max          -> 0.0
    """
    p_min, opt_low, opt_high, p_max = band

    if opt_low <= value <= opt_high:
        return 1.0

    if value < opt_low:
        if value <= p_min:
            return 0.0
        return (value - p_min) / (opt_low - p_min)

    # value > opt_high
    if value >= p_max:
        return 0.0
    return (p_max - value) / (p_max - opt_high)


def assess_soil(nitrogen, phosphorus, potassium, ph, moisture,
                crop=None, ec=None):
    """
    Score the soil against crop-specific thresholds.

    If *crop* is given and exists in CROP_THRESHOLDS the scoring uses that
    crop's bands and weighted parameters (including EC when provided).
    Without a crop (or for an unknown crop name) the function falls back
    to the original simple scoring so the dashboard still works even
    before a crop is selected.
    """
    thresholds = CROP_THRESHOLDS.get(crop) if crop else None

    if thresholds is not None:
        # --- crop-aware weighted scoring ---
        readings = {
            "moisture": moisture,
            "ph": ph,
            "n": nitrogen,
            "p": phosphorus,
            "k": potassium,
        }
        if ec is not None:
            readings["ec"] = ec

        score = 0.0
        details = {}

        for param, weight in PARAMETER_WEIGHTS.items():
            if param not in readings or param not in thresholds:
                continue
            ratio = _score_parameter(readings[param], thresholds[param])
            earned = round(ratio * weight, 1)
            score += earned
            details[PARAMETER_LABELS.get(param, param)] = {
                "value": readings[param],
                "score": earned,
                "max": weight,
            }

        score = round(score)

    else:
        # --- legacy simple scoring (no crop selected) ---
        score = 0
        if 6.0 <= ph <= 7.5:
            score += 25
        if moisture >= 60:
            score += 25
        if nitrogen >= 50:
            score += 15
        if phosphorus >= 40:
            score += 15
        if potassium >= 50:
            score += 20
        details = None

    # Quality label
    if score >= 80:
        quality = "Excellent"
    elif score >= 60:
        quality = "Good"
    else:
        quality = "Poor"

    # Recommendation text
    crop_label = crop or "general"
    if score >= 80:
        recommendation = f"Highly suitable for {crop_label} cultivation"
    elif score >= 60:
        recommendation = f"Suitable for {crop_label} cultivation"
    else:
        recommendation = "Soil improvement required before irrigation"

    result = {
        "soil_quality": quality,
        "soil_score": score,
        "recommendation": recommendation,
    }
    if details is not None:
        result["details"] = details

    return result


def save_soil_assessment(db, result, moisture, ph,
                         nitrogen, phosphorus, potassium):
    assessment = SoilAssessment(
        soil_quality=result["soil_quality"],
        soil_score=result["soil_score"],
        soil_moisture=moisture,
        soil_ph=ph,
        nitrogen=nitrogen,
        phosphorus=phosphorus,
        potassium=potassium,
        recommendation=result["recommendation"],
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return assessment


def get_latest_assessment(db, max_age_hours=6):
    """
    Return the most recent SoilAssessment if it is younger than
    *max_age_hours*, otherwise None (meaning a new assessment is due).
    """
    cutoff = datetime.utcnow() - timedelta(hours=max_age_hours)
    return (
        db.query(SoilAssessment)
        .filter(SoilAssessment.created_at >= cutoff)
        .order_by(SoilAssessment.created_at.desc())
        .first()
    )