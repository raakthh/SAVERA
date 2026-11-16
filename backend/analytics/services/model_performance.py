
"""
SAVERA Analytics - Model Performance

Menyajikan hasil evaluasi model tanpa melakukan training ulang.
"""

import json
from pathlib import Path

from django.conf import settings


# =========================================================
# PATH
# =========================================================

BACKEND_DIR = Path(settings.BASE_DIR)
PROJECT_DIR = BACKEND_DIR.parent

EVALUATION_DIR = PROJECT_DIR / "evaluation_results"
ML_MODEL_DIR = PROJECT_DIR / "ml_models"
DEMAND_MODEL_DIR = BACKEND_DIR / "ml_models"


# =========================================================
# HELPER
# =========================================================

def read_json(path):
    """Membaca file JSON jika tersedia."""

    if not path.exists():
        return None

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def to_percentage(value):
    """Mengubah nilai metrik 0-1 menjadi persentase."""

    if value is None:
        return None

    return round(float(value) * 100, 2)


def format_class_metrics(per_class):
    """Memformat metrik evaluasi setiap kelas."""

    result = {}

    for class_name, metrics in per_class.items():
        result[class_name] = {
            "precision": to_percentage(metrics.get("precision")),
            "recall": to_percentage(metrics.get("recall")),
            "f1_score": to_percentage(metrics.get("f1-score")),
            "support": int(metrics.get("support", 0)),
        }

    return result


def format_dino_evaluation(data):
    """Memformat hasil evaluasi DINOv2."""

    if not data:
        return None

    return {
        "method": data["method"],
        "total_test": data["total_test"],
        "metrics": {
            "accuracy": to_percentage(data.get("accuracy")),
            "macro_precision": to_percentage(
                data.get("macro_precision")
            ),
            "macro_recall": to_percentage(
                data.get("macro_recall")
            ),
            "macro_f1": to_percentage(data.get("macro_f1")),
            "weighted_precision": to_percentage(
                data.get("weighted_precision")
            ),
            "weighted_recall": to_percentage(
                data.get("weighted_recall")
            ),
            "weighted_f1": to_percentage(
                data.get("weighted_f1")
            ),
        },
        "per_class": format_class_metrics(
            data.get("per_class", {})
        ),
    }


# =========================================================
# DINOv2
# =========================================================

def get_dinov2_performance():
    """Membaca evaluasi DINOv2 no TTA dan TTA."""

    configurations = {
        "damage_classification": {
            "name": "DINOv2 Damage Classification",
            "no_tta": "jenis_kerusakan_no_tta_metrics.json",
            "tta": "jenis_kerusakan_tta_metrics.json",
        },
        "severity_classification": {
            "name": "DINOv2 Severity Classification",
            "no_tta": "severity_no_tta_metrics.json",
            "tta": "severity_tta_metrics.json",
        },
    }

    result = {}

    for key, config in configurations.items():
        no_tta_data = read_json(
            EVALUATION_DIR / config["no_tta"]
        )

        tta_data = read_json(
            EVALUATION_DIR / config["tta"]
        )

        no_tta = format_dino_evaluation(no_tta_data)
        tta = format_dino_evaluation(tta_data)

        if no_tta is None and tta is None:
            result[key] = {
                "name": config["name"],
                "status": "evaluation_not_found",
            }
            continue

        accuracy_improvement = None
        f1_improvement = None

        if no_tta and tta:
            accuracy_improvement = round(
                tta["metrics"]["accuracy"]
                - no_tta["metrics"]["accuracy"],
                2,
            )

            f1_improvement = round(
                tta["metrics"]["macro_f1"]
                - no_tta["metrics"]["macro_f1"],
                2,
            )

        result[key] = {
            "name": config["name"],
            "status": "evaluated",
            "production_configuration": "no_tta",
            "no_tta": no_tta,
            "tta": tta,
            "tta_improvement": {
                "accuracy_percentage_points": accuracy_improvement,
                "macro_f1_percentage_points": f1_improvement,
            },
            "evaluation_source": "evaluation_results",
        }

    return result


# =========================================================
# DEMAND FORECAST
# =========================================================

def get_demand_performance():
    """Membaca metadata model Demand Forecast."""

    metadata_path = (
        DEMAND_MODEL_DIR
        / "demand_forecast_production_metadata.json"
    )

    metadata = read_json(metadata_path)

    if metadata is None:
        return {
            "status": "metadata_not_found",
        }

    model_path = (
        DEMAND_MODEL_DIR
        / metadata.get("model_file", "")
    )

    return {
        "status": (
            "available"
            if model_path.exists()
            else "model_file_not_found"
        ),
        "model_name": metadata.get("model_name"),
        "model_type": metadata.get("model_type"),
        "training_rows": metadata.get("training_rows"),
        "feature_count": metadata.get("feature_count"),
        "frequency": metadata.get("frequency"),
        "target": metadata.get("target"),
        "training_period": metadata.get("training_period"),
        "vehicle_parts_count": len(
            metadata.get("vehicle_parts", [])
        ),
        "holdout_evaluation": {
            "status": "previous_experiment",
            "metric": "WAPE",
            "model_wape": 5.030934,
            "baseline_wape": 8.60215,
            "relative_improvement_percent": 41.515,
            "unit": "percent",
        },
        "evaluation_note": (
            "Metrik berasal dari evaluasi holdout eksperimen, "
            "bukan evaluasi ulang model produksi."
        ),
    }


# =========================================================
# REVENUE FORECAST
# =========================================================

def get_revenue_performance():
    """
    Revenue Forecast belum memiliki artefak evaluasi tersimpan.

    Tidak menjalankan training ulang di service ini.
    """

    return {
        "status": "metrics_not_persisted",
        "model_name": "Huber Regression",
        "algorithm": "HuberRegressor",
        "evaluation_method": (
            "12-week chronological holdout "
            "dan time-series cross-validation"
        ),
        "metrics_available_in_revenue_api": [
            "mae",
            "rmse",
            "wape",
        ],
        "note": (
            "Metrik tersedia pada endpoint Revenue Forecast, "
            "tetapi belum disimpan sebagai artefak evaluasi."
        ),
    }


# =========================================================
# YOLO
# =========================================================

def get_yolo_performance():
    """Memeriksa ketersediaan checkpoint YOLO."""

    model_path = ML_MODEL_DIR / "yolo_cardd_best.pt"

    return {
        "name": "YOLO CARD-D",
        "status": (
            "checkpoint_available"
            if model_path.exists()
            else "checkpoint_not_found"
        ),
        "model_file": model_path.name,
        "evaluation_metrics": None,
        "evaluation_status": "not_available",
        "note": (
            "Checkpoint model tersedia, tetapi artefak "
            "evaluasi kuantitatif belum ditemukan."
        ),
    }


# =========================================================
# MAIN SERVICE
# =========================================================

def get_model_performance():
    """Menggabungkan informasi performa seluruh model."""

    return {
        "success": True,
        "data_info": {
            "evaluation_directory": "evaluation_results",
            "model_directory": "ml_models",
            "evaluation_type": "offline_model_evaluation",
        },
        "models": {
            "dinov2": get_dinov2_performance(),
            "demand_forecast": get_demand_performance(),
            "revenue_forecast": get_revenue_performance(),
            "yolo": get_yolo_performance(),
        },
        "warning": (
            "Metrik evaluasi berasal dari dataset pengujian "
            "dan eksperimen. Hasil tersebut tidak menjamin "
            "performa pada data operasional aktual."
        ),
    }
