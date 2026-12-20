
"""
Disease detection service — two-stage model.

Stage 1:
    Validates whether an image contains a supported
    tomato, maize, or onion leaf.

Stage 2:
    Classifies the image into one of 18 disease or
    healthy classes.

The previous unified model is retained as a backup
but is no longer used for predictions.
"""

from pathlib import Path
from datetime import datetime

import io
import json
import numpy as np
from PIL import Image

try:
    import ai_edge_litert.interpreter as tflite
except ImportError:
    import tensorflow as tf
    tflite = tf.lite

from sqlalchemy.orm import Session
from app.models.disease import DiseaseDetection


# ------------------------------------------------------------------ paths

ML_DIR = Path(__file__).resolve().parents[1] / "ml" / "disease_models"

# Previous unified model: retained as backup.
UNIFIED_DIR = ML_DIR / "unified"

# New two-stage model directory.
TWO_STAGE_DIR = ML_DIR / "two_stage"

UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploaded_leaves"

IMG_SIZE = 224

SUPPORTED_CROPS = ["tomato", "maize", "onion"]

EXPECTED_DISEASE_CLASSES = 18
EXPECTED_LEAF_LABELS = 2


# ------------------------------------------------------- treatment lookup

TREATMENTS = {
    # ---- Maize
    "Maize_Armyworm": [
        "Remove and destroy infested leaves and egg masses by hand.",
        "Apply Bt (Bacillus thuringiensis) spray on young larvae.",
        "Use neem-based insecticide as a natural control.",
    ],
    "Maize_Cercospora_Leaf_Spot_Gray": [
        "Improve airflow; avoid dense planting.",
        "Apply fungicide at first signs if conditions are humid.",
        "Rotate crops and bury residue.",
    ],
    "Maize_Common_Rust": [
        "Remove heavily infected leaves where practical.",
        "Apply a foliar fungicide if infection is early and severe.",
        "Plant rust-resistant maize varieties next season.",
    ],
    "Maize_Healthy": [],
    "Maize_Northern_Leaf_Blight": [
        "Remove crop debris after harvest to reduce spores.",
        "Apply fungicide at early lesion stage if severe.",
        "Rotate with a non-cereal crop.",
    ],
    "Maize_Streak_Virus": [
        "Remove and destroy infected plants; no chemical cure.",
        "Control leafhoppers that transmit the virus.",
        "Plant early and use tolerant varieties.",
    ],

    # ---- Onion
    "Onion_Alternaria_D": [
        "Remove and destroy infected leaves promptly.",
        "Apply mancozeb or chlorothalonil fungicide preventively.",
        "Avoid overhead irrigation; water at the base.",
    ],
    "Onion_Botrytis_Leaf_Blight": [
        "Remove affected leaves; avoid overhead irrigation.",
        "Improve spacing for airflow.",
        "Apply a recommended fungicide preventively in wet weather.",
    ],
    "Onion_Downy_Mildew": [
        "Remove and destroy infected foliage.",
        "Apply metalaxyl or mancozeb-based fungicide early.",
        "Improve spacing and avoid overhead watering.",
    ],
    "Onion_Healthy": [],
    "Onion_Purple_Blotch": [
        "Remove infected leaves early.",
        "Avoid leaf wetness; water at the base in the morning.",
        "Apply protective fungicide on a schedule in humid periods.",
    ],
    "Onion_Stemphylium_Leaf_Blight": [
        "Remove affected foliage promptly.",
        "Reduce leaf wetness and improve drainage.",
        "Apply an appropriate fungicide when symptoms begin.",
    ],

    # ---- Tomato
    "Tomato_Bacterial_Spot": [
        "Remove infected leaves and avoid working with wet plants.",
        "Use copper-based sprays early.",
        "Rotate crops next season; use disease-free seed.",
    ],
    "Tomato_Early_Blight": [
        "Remove and destroy affected lower leaves.",
        "Avoid overhead watering; water at the base.",
        "Apply a copper-based or chlorothalonil fungicide.",
    ],
    "Tomato_Healthy": [],
    "Tomato_Mosaic_Virus": [
        "Remove and destroy infected plants; no cure.",
        "Disinfect tools and hands after handling infected plants.",
        "Use resistant varieties and disease-free seed.",
    ],
    "Tomato_Septoria_Leaf_Spot": [
        "Pick off spotted leaves promptly.",
        "Mulch to stop soil splash onto leaves.",
        "Apply a suitable fungicide if spread continues.",
    ],
    "Tomato_YelloLeaf_Curl_Virus": [
        "Remove and destroy infected plants; there is no cure.",
        "Control whiteflies, which spread the virus.",
        "Use resistant varieties and insect netting next cycle.",
    ],

    # ---- Unknown
    "Unknown": [],
}


# --------------------------------------------------------- model loading

_model = None


def _read_label_file(file_path: Path):
    """
    Reads class labels and removes numerical prefixes.

    For example:
        0 Maize_Armyworm

    Becomes:
        Maize_Armyworm

    Also supports label files without numerical prefixes.
    """

    labels = []

    with open(file_path, "r", encoding="utf-8-sig") as f:

        for line in f:

            line = line.strip()

            if not line:
                continue

            parts = line.split(maxsplit=1)

            # Remove numerical prefixes such as 0, 1, 2, etc.
            if len(parts) == 2 and parts[0].isdigit():

                label_index = int(parts[0])

                if label_index != len(labels):
                    raise ValueError(
                        f"Incorrect label index in {file_path.name}: "
                        f"expected {len(labels)}, found {label_index}."
                    )

                label = parts[1].strip()

            else:
                label = line

            labels.append(label)

    return labels


def _load_model():
    """
    Loads and caches both stages of the two-stage disease model.

    The unified model is not loaded or used for predictions.
    """

    global _model

    if _model is not None:
        return _model

    # Locate all required files.
    leaf_model_path = TWO_STAGE_DIR / "leaf_gate_model.tflite"
    disease_model_path = TWO_STAGE_DIR / "disease_model.tflite"

    leaf_labels_path = TWO_STAGE_DIR / "leaf_gate_labels.txt"
    disease_labels_path = TWO_STAGE_DIR / "disease_labels.txt"

    metadata_path = TWO_STAGE_DIR / "model_metadata.json"

    required_files = [
        leaf_model_path,
        disease_model_path,
        leaf_labels_path,
        disease_labels_path,
        metadata_path,
    ]

    # Check that all files exist.
    if not all(path.is_file() for path in required_files):
        _model = False
        return False

    # Load metadata.
    with open(metadata_path, "r", encoding="utf-8-sig") as f:
        metadata = json.load(f)

    leaf_threshold = float(
        metadata["stage_1_supported_leaf_threshold"]
    )

    disease_threshold = float(
        metadata["stage_2_confidence_threshold"]
    )

    # Validate thresholds.
    if not (
        np.isfinite(leaf_threshold)
        and np.isfinite(disease_threshold)
        and 0.0 <= leaf_threshold <= 1.0
        and 0.0 <= disease_threshold <= 1.0
    ):
        raise ValueError("Invalid model confidence thresholds.")

    # Verify model input metadata.
    if metadata.get("input_shape") != [IMG_SIZE, IMG_SIZE, 3]:
        raise ValueError("Unexpected input shape in model metadata.")

    if metadata.get("input_color") != "RGB":
        raise ValueError("Expected RGB model input.")

    if metadata.get("input_pixel_range") != [0, 255]:
        raise ValueError("Unexpected model pixel range.")

    # ------------------------------------------------------
    # Read and clean Stage 1 and Stage 2 labels.
    # This removes numerical prefixes from both files.
    # ------------------------------------------------------

    leaf_labels = _read_label_file(leaf_labels_path)

    labels = _read_label_file(disease_labels_path)

    # Verify the number of leaf validation labels.
    if len(leaf_labels) != EXPECTED_LEAF_LABELS:
        raise ValueError(
            f"Expected {EXPECTED_LEAF_LABELS} leaf labels, "
            f"but found {len(leaf_labels)}."
        )

    # Verify the number of disease labels.
    if len(labels) != EXPECTED_DISEASE_CLASSES:
        raise ValueError(
            f"Expected {EXPECTED_DISEASE_CLASSES} disease labels, "
            f"but found {len(labels)}."
        )

    # Verify disease label order against metadata.
    metadata_labels = metadata.get(
        "disease_class_names_in_output_order"
    )

    if not metadata_labels or labels != metadata_labels:
        raise ValueError(
            "Disease labels do not match the model metadata order."
        )

    # ------------------------------------------------------
    # Load Stage 1: leaf validation interpreter.
    # ------------------------------------------------------

    leaf_interpreter = tflite.Interpreter(
        model_path=str(leaf_model_path)
    )

    leaf_interpreter.allocate_tensors()

    # ------------------------------------------------------
    # Load Stage 2: disease classification interpreter.
    # ------------------------------------------------------

    disease_interpreter = tflite.Interpreter(
        model_path=str(disease_model_path)
    )

    disease_interpreter.allocate_tensors()

    # Get tensor details.
    leaf_input = leaf_interpreter.get_input_details()[0]
    leaf_output = leaf_interpreter.get_output_details()[0]

    disease_input = disease_interpreter.get_input_details()[0]
    disease_output = disease_interpreter.get_output_details()[0]

    expected_shape = (1, IMG_SIZE, IMG_SIZE, 3)

    # Validate both model inputs.
    for details in (leaf_input, disease_input):

        if tuple(details["shape"]) != expected_shape:
            raise ValueError(
                f"Unexpected model input shape: {details['shape']}"
            )

        if details["dtype"] != np.float32:
            raise ValueError(
                "The two-stage models must accept float32 inputs."
            )

    # Validate output data types.
    if leaf_output["dtype"] != np.float32:
        raise ValueError(
            "The leaf validation model must produce float32 output."
        )

    if disease_output["dtype"] != np.float32:
        raise ValueError(
            "The disease model must produce float32 output."
        )

    # Validate Stage 1 output dimensions.
    if int(np.prod(leaf_output["shape"])) != 1:
        raise ValueError(
            "The leaf validation model must produce one output score."
        )

    # Validate Stage 2 output dimensions.
    if int(disease_output["shape"][-1]) != len(labels):
        raise ValueError(
            "The disease model output size does not match "
            "the disease label count."
        )

    # Cache both interpreters and their configurations.
    _model = {
        "leaf_interpreter": leaf_interpreter,
        "disease_interpreter": disease_interpreter,

        "leaf_input": leaf_input,
        "leaf_output": leaf_output,

        "disease_input": disease_input,
        "disease_output": disease_output,

        "leaf_labels": leaf_labels,
        "labels": labels,

        "leaf_threshold": leaf_threshold,
        "disease_threshold": disease_threshold,
    }

    return _model


# ------------------------------------------------------- crop extraction

def _extract_crop(label: str) -> str:
    """Extracts the crop name from a predicted class label."""

    lower = label.lower()

    if lower.startswith("tomato"):
        return "Tomato"

    if lower.startswith("maize"):
        return "Maize"

    if lower.startswith("onion"):
        return "Onion"

    return "Unknown"


# ---------------------------------------------------------- preprocessing

def _preprocess(contents: bytes):
    """
    Prepares an uploaded image for both models.

    Processing:
        1. Convert image to RGB.
        2. Resize while preserving aspect ratio.
        3. Pad to 224 x 224.
        4. Convert pixels to float32 in the 0-255 range.

    Normalization is embedded inside the trained models.
    Do not divide pixels by 255 here.
    """

    with Image.open(io.BytesIO(contents)) as source:
        image = source.convert("RGB")

    original_width, original_height = image.size

    if original_width <= 0 or original_height <= 0:
        raise ValueError("Invalid image dimensions.")

    # Calculate scaling while preserving aspect ratio.
    scale = min(
        IMG_SIZE / original_width,
        IMG_SIZE / original_height,
    )

    new_width = min(
        IMG_SIZE,
        max(1, int(round(original_width * scale))),
    )

    new_height = min(
        IMG_SIZE,
        max(1, int(round(original_height * scale))),
    )

    # Resize the image.
    resized_image = image.resize(
        (new_width, new_height),
        Image.Resampling.BILINEAR,
    )

    # Add black padding to reach 224 x 224.
    padded_image = Image.new(
        "RGB",
        (IMG_SIZE, IMG_SIZE),
        (0, 0, 0),
    )

    left = (IMG_SIZE - new_width) // 2
    top = (IMG_SIZE - new_height) // 2

    padded_image.paste(
        resized_image,
        (left, top),
    )

    # Preserve 0-255 values as float32.
    array = np.asarray(
        padded_image,
        dtype=np.float32,
    )

    return np.expand_dims(array, axis=0)


# ------------------------------------------------------------ inference

def _run_inference(contents: bytes):
    """
    Runs the complete two-stage disease detection pipeline.

    Stage 1:
        Checks whether the image contains a supported crop leaf.

    Stage 2:
        Identifies the disease or healthy class.

    Returns None if required model files are unavailable.
    """

    bundle = _load_model()

    if not bundle:
        return None

    # Prepare the image once for both models.
    data = _preprocess(contents)

    # ==========================================================
    # STAGE 1: LEAF VALIDATION
    # ==========================================================

    leaf_interpreter = bundle["leaf_interpreter"]

    leaf_interpreter.set_tensor(
        bundle["leaf_input"]["index"],
        data,
    )

    leaf_interpreter.invoke()

    leaf_score = float(
        leaf_interpreter.get_tensor(
            bundle["leaf_output"]["index"]
        ).reshape(-1)[0]
    )

    # Validate Stage 1 probability.
    if (
        not np.isfinite(leaf_score)
        or leaf_score < 0.0
        or leaf_score > 1.0
    ):
        return {
            "label": "Unknown",
            "crop": "Unknown",
            "confidence": 0.0,
            "reason": "unsupported",
        }

    # Reject unsupported images.
    if leaf_score < bundle["leaf_threshold"]:

        return {
            "label": "Unknown",
            "crop": "Unknown",
            "confidence": round((1.0 - leaf_score) * 100.0, 1),
            "reason": "unsupported",
        }

    # ==========================================================
    # STAGE 2: DISEASE CLASSIFICATION
    # ==========================================================

    disease_interpreter = bundle["disease_interpreter"]

    disease_interpreter.set_tensor(
        bundle["disease_input"]["index"],
        data,
    )

    disease_interpreter.invoke()

    scores = disease_interpreter.get_tensor(
        bundle["disease_output"]["index"]
    )[0]

    scores = np.asarray(
        scores,
        dtype=np.float32,
    )

    # Validate Stage 2 output.
    if (
        scores.size != len(bundle["labels"])
        or not np.all(np.isfinite(scores))
        or np.any(scores < 0.0)
        or np.any(scores > 1.0)
    ):
        return {
            "label": "Unknown",
            "crop": "Unknown",
            "confidence": 0.0,
            "reason": "low_confidence",
        }

    # Get the class with the highest probability.
    top_index = int(np.argmax(scores))
    top_score = float(scores[top_index])

    predicted_label = bundle["labels"][top_index]

    confidence = round(top_score * 100.0, 1)

    predicted_crop = _extract_crop(predicted_label)

    # Reject predictions below Stage 2 threshold.
    if top_score < bundle["disease_threshold"]:

        return {
            "label": "Unknown",
            "crop": predicted_crop,
            "confidence": confidence,
            "reason": "low_confidence",
        }

    # Return accepted prediction.
    return {
        "label": predicted_label,
        "crop": predicted_crop,
        "confidence": confidence,
        "reason": "prediction",
    }


# ------------------------------------------------------------- main entry

def analyze_image(
    db: Session,
    filename: str,
    contents: bytes,
    crop: str = "tomato",
    image_source: str = "Web Upload",
):
    """
    Saves an uploaded image, runs the two-stage model,
    prepares the result, and records it in the database.

    The crop argument is retained for API compatibility.
    The model automatically identifies the crop.
    """

    # 1. Save the uploaded image.
    UPLOAD_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")

    # Use only the filename, not a supplied directory path.
    original_filename = Path(filename).name or "uploaded_image"

    safe_name = f"{timestamp}_{original_filename}"

    with open(UPLOAD_DIR / safe_name, "wb") as f:
        f.write(contents)

    # 2. Run the two-stage model.
    prediction = _run_inference(contents)

    if prediction is None:

        result = {
            "crop": (crop or "tomato").strip().capitalize(),
            "disease_detected": "Model unavailable",
            "confidence": 0.0,
            "severity": "Unknown",
            "treatment": [
                "The two-stage disease detection models are not installed."
            ],
            "status": "error",
            "image_source": f"{image_source} ({original_filename})",
            "recommended_action": (
                "Check all required model files inside "
                "backend/app/ml/disease_models/two_stage/."
            ),
        }

    else:

        label = prediction["label"]
        confidence = prediction["confidence"]
        detected_crop = prediction["crop"]
        reason = prediction["reason"]

        # ---------------- Unsupported image

        if reason == "unsupported":

            result = {
                "crop": "Unknown",
                "disease_detected": "Unknown",
                "confidence": confidence,
                "severity": "Unknown",
                "treatment": [
                    "The image could not be identified as a supported "
                    "crop leaf. Upload a clear close-up of a single "
                    "tomato, maize, or onion leaf in good light."
                ],
                "status": "unknown",
                "image_source": f"{image_source} ({original_filename})",
                "recommended_action": (
                    "Take a clear photo of a single leaf from "
                    "a supported crop."
                ),
            }

        # ---------------- Low-confidence prediction

        elif reason == "low_confidence":

            result = {
                "crop": detected_crop,
                "disease_detected": "Unknown",
                "confidence": confidence,
                "severity": "Unknown",
                "treatment": [
                    "The image passed initial leaf validation, but "
                    "the disease classification confidence was below "
                    "the required threshold. Try a clearer image."
                ],
                "status": "unknown",
                "image_source": f"{image_source} ({original_filename})",
                "recommended_action": (
                    "Upload a clearer close-up of a single "
                    "tomato, maize, or onion leaf."
                ),
            }

        # ---------------- Healthy crop

        elif "healthy" in label.lower():

            result = {
                "crop": detected_crop,
                "disease_detected": "Healthy",
                "confidence": confidence,
                "severity": "None",
                "treatment": [],
                "status": "healthy",
                "image_source": f"{image_source} ({original_filename})",
                "recommended_action": (
                    "No action needed. Keep monitoring."
                ),
            }

        # ---------------- Disease detected

        else:

            # Remove crop prefix for display.
            display = (
                label.split("_", 1)[1]
                if "_" in label
                else label
            )

            severity = "Moderate"

            if confidence >= 85:
                severity = "High"

            elif confidence < 70:
                severity = "Mild"

            result = {
                "crop": detected_crop,
                "disease_detected": display,
                "confidence": confidence,
                "severity": severity,
                "treatment": TREATMENTS.get(
                    label,
                    ["Consult a local agricultural officer."],
                ),
                "status": "disease",
                "image_source": f"{image_source} ({original_filename})",
                "recommended_action": (
                    "Begin the treatment steps and monitor closely."
                ),
            }

    # 3. Record the detection in the database.
    record = DiseaseDetection(
        crop=result["crop"],
        disease_detected=result["disease_detected"],
        confidence=result["confidence"],
        severity=result["severity"],
        treatment=(
            ". ".join(result["treatment"])
            if result["treatment"]
            else "None"
        ),
        image_source=result["image_source"],
        image_filename=safe_name,
    )

    db.add(record)
    db.commit()

    return result


# ------------------------------------------------------------ history

def get_history(
    db: Session,
    limit: int = 20,
    source: str | None = None,
):
    """Returns previous disease detection records."""

    query = db.query(DiseaseDetection)

    if source:
        query = query.filter(
            DiseaseDetection.image_source.ilike(f"{source}%")
        )

    return (
        query.order_by(DiseaseDetection.created_at.desc())
        .limit(limit)
        .all()
    )


# --------------------------------------------------------- latest capture

def get_latest_by_source(
    db: Session,
    source: str,
):
    """Returns the latest detection from a specified image source."""

    return (
        db.query(DiseaseDetection)
        .filter(
            DiseaseDetection.image_source.ilike(f"{source}%")
        )
        .order_by(DiseaseDetection.created_at.desc())
        .first()
    )
