
"""
SAVERA Analytics - Monthly Demand Forecast

Menggunakan model Linear Regression produksi yang telah dilatih
dan disimpan sebagai joblib. Model tidak dilatih ulang saat API dipanggil.

Pembentukan fitur kalender mengikuti eksperimen da_models:
weekly features -> daily expansion -> monthly aggregation.
"""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from django.conf import settings

from analytics.services.data_sources import (
    get_repair_orders_data,
    get_external_factors_data,
)
from analytics.services.calendar_features import (
    preprocess_external_factors,
)


# =========================================================
# 1. KONFIGURASI MODEL
# =========================================================

MODEL_DIR = Path(settings.BASE_DIR) / "ml_models"

MODEL_FILENAME = "demand_forecast_production.joblib"
METADATA_FILENAME = "demand_forecast_production_metadata.json"

CALENDAR_FLAGS = [
    "is_lebaran_week",
    "is_pre_lebaran",
    "is_post_lebaran",
    "is_year_end",
    "is_rainy_season",
    "is_school_holiday",
    "is_payday_week",
]

WTL_FEATURES = [
    f"wtl_{k}" for k in range(-4, 3)
]

FLAG_FEATURES = CALENDAR_FLAGS + WTL_FEATURES

CALENDAR_FEATURES = (
    FLAG_FEATURES
    + ["working_days", "trend"]
)


# =========================================================
# 2. MEMUAT MODEL DAN METADATA
# =========================================================

def load_demand_model():
    """
    Memuat model produksi dan metadata.

    Tidak melakukan training ulang.
    """

    metadata_path = MODEL_DIR / METADATA_FILENAME
    model_path = MODEL_DIR / MODEL_FILENAME

    if not metadata_path.exists():
        raise ValueError(
            f"Metadata model tidak ditemukan: {metadata_path}"
        )

    if not model_path.exists():
        raise ValueError(
            f"File model tidak ditemukan: {model_path}"
        )

    with metadata_path.open("r", encoding="utf-8") as file:
        metadata = json.load(file)

    model = joblib.load(model_path)

    feature_columns = metadata["feature_columns"]

    if model.n_features_in_ != len(feature_columns):
        raise ValueError(
            "Jumlah fitur model tidak sesuai metadata."
        )

    if len(feature_columns) != 24:
        raise ValueError(
            "Model Demand Forecast seharusnya menggunakan 24 fitur."
        )

    return model, metadata


# =========================================================
# 3. MEMBENTUK KALENDER BULANAN
# =========================================================

def build_monthly_calendar(external_data):
    """
    Mereplikasi metode kalender bulanan dari da_models.

    Setiap baris mingguan dikembangkan menjadi 7 hari.
    working_days mingguan dibagi 7.
    Fitur kalender diagregasi menggunakan mean.
    working_days diagregasi menggunakan sum.
    """

    if external_data.empty:
        raise ValueError(
            "Data faktor kalender belum tersedia."
        )

    required_columns = [
        "week_start",
        "weeks_to_lebaran",
        "working_days",
        *CALENDAR_FLAGS,
    ]

    missing = [
        column
        for column in required_columns
        if column not in external_data.columns
    ]

    if missing:
        raise ValueError(
            f"Kolom kalender tidak lengkap: {missing}"
        )

    external = preprocess_external_factors(external_data)

    if external.empty:
        raise ValueError(
            "Data faktor kalender tidak memiliki tanggal valid."
        )

    calendar_required = [
        "week_start",
        *CALENDAR_FLAGS,
        "working_days",
    ]

    if external[calendar_required].isna().any().any():
        raise ValueError(
            "Terdapat nilai kosong pada fitur kalender utama. "
            "Periksa external_factors."
        )

    # Membuat tujuh baris harian untuk setiap minggu.
    daily = external.loc[
        :,
        ["week_start", *CALENDAR_FLAGS,
         "weeks_to_lebaran", "working_days"],
    ].copy()

    daily = daily.loc[
        daily.index.repeat(7)
    ].copy()

    daily["day"] = (
        daily["week_start"].values
        + pd.to_timedelta(
            np.tile(np.arange(7), len(external)),
            unit="D",
        )
    )

    daily["working_days"] = (
        daily["working_days"] / 7.0
    )

    # Dummy weeks_to_lebaran.
    for k in range(-4, 3):
        daily[f"wtl_{k}"] = (
            daily["weeks_to_lebaran"] == k
        ).astype(int)

    daily["t"] = (
        daily["day"]
        .dt.to_period("M")
        .dt.to_timestamp()
    )

    # Agregasi mengikuti eksperimen asli.
    monthly = (
        daily.groupby("t")
        .agg({
            **{
                column: "mean"
                for column in FLAG_FEATURES
            },
            "working_days": "sum",
            "day": "count",
        })
    )

    monthly = monthly.drop(columns=["day"])

    monthly["trend"] = (
        (monthly.index.year - 2024) * 12
        + monthly.index.month
        - 10
    )

    return monthly


# =========================================================
# 4. MEMBERSIHKAN DAN MENGAGREGASI DEMAND
# =========================================================

def prepare_demand_history(repair_data, metadata):
    """
    Mengagregasi quantity_required per bulan dan kategori.

    Filter mengikuti eksperimen da_models:
    - status bukan Cancelled
    - quantity_required > 0
    - scheduled_date valid
    """

    if repair_data.empty:
        raise ValueError(
            "Data repair orders belum tersedia."
        )

    required_columns = [
        "scheduled_date",
        "vehicle_part",
        "quantity_required",
        "status",
    ]

    missing = [
        column
        for column in required_columns
        if column not in repair_data.columns
    ]

    if missing:
        raise ValueError(
            f"Kolom repair orders tidak lengkap: {missing}"
        )

    data = repair_data.copy()

    data["scheduled_date"] = pd.to_datetime(
        data["scheduled_date"],
        errors="coerce",
    )

    data["quantity_required"] = pd.to_numeric(
        data["quantity_required"],
        errors="coerce",
    )

    data = data[
        (data["status"] != "Cancelled")
        & (data["quantity_required"] > 0)
        & data["scheduled_date"].notna()
    ].copy()

    categories = metadata["vehicle_parts"]

    # Hanya menggunakan kategori yang dikenal model.
    data = data[
        data["vehicle_part"].isin(categories)
    ].copy()

    if data.empty:
        raise ValueError(
            "Tidak ada data permintaan yang sesuai kategori model."
        )

    data["t"] = (
        data["scheduled_date"]
        .dt.to_period("M")
        .dt.to_timestamp()
    )

    first_month = pd.Timestamp(
        metadata["training_period"]["start"]
    )

    last_month = data["t"].max()

    if last_month < first_month:
        raise ValueError(
            "Data permintaan belum mencapai periode training model."
        )

    months = pd.date_range(
        start=first_month,
        end=last_month,
        freq="MS",
    )

    # Agregasi bulanan per kategori.
    grouped = (
        data.groupby(["t", "vehicle_part"])
        ["quantity_required"]
        .sum()
    )

    grouped.index.names = ["t", "part"]

    full_index = pd.MultiIndex.from_product(
        [months, categories],
        names=["t", "part"],
    )

    history = (
        grouped.reindex(full_index, fill_value=0)
        .rename("y")
        .reset_index()
    )

    return history, data, months, last_month


# =========================================================
# 5. MEMBANGUN INPUT FORECAST
# =========================================================

def build_forecast_matrix(
    forecast_months,
    categories,
    monthly_calendar,
    feature_columns,
):
    """
    Membentuk matriks prediksi dengan urutan fitur
    persis seperti metadata model.
    """

    missing_months = [
        month
        for month in forecast_months
        if month not in monthly_calendar.index
    ]

    if missing_months:
        raise ValueError(
            "Fitur kalender belum tersedia untuk bulan: "
            + ", ".join(
                month.strftime("%Y-%m")
                for month in missing_months
            )
        )

    calendar = monthly_calendar.loc[
        forecast_months,
        CALENDAR_FEATURES,
    ].copy()

    records = []

    for month in forecast_months:
        for category in categories:
            row = calendar.loc[month].to_dict()

            row["t"] = month
            row["part"] = category

            records.append(row)

    forecast_data = pd.DataFrame(records)

    # Membuat dummy kategori secara eksplisit.
    for category in categories:
        forecast_data[f"part_{category}"] = (
            forecast_data["part"] == category
        ).astype(int)

    missing_features = [
        column
        for column in feature_columns
        if column not in forecast_data.columns
    ]

    if missing_features:
        raise ValueError(
            f"Fitur model tidak terbentuk: {missing_features}"
        )

    X_forecast = forecast_data.loc[
        :, feature_columns
    ].copy()

    X_forecast = X_forecast.astype(float)

    if X_forecast.isna().any().any():
        raise ValueError(
            "Input forecast mengandung nilai kosong."
        )

    if X_forecast.shape[1] != 24:
        raise ValueError(
            "Input forecast tidak memiliki 24 fitur."
        )

    return forecast_data, X_forecast


# =========================================================
# 6. MENGHITUNG INTERVAL PREDIKSI
# =========================================================

def add_prediction_intervals(
    forecast_result,
    metadata,
):
    """
    Menghitung interval empiris per kategori
    dan interval total bulanan.
    """

    interval = metadata["interval"]

    qz_low, qz_high = (
        interval["per_part_z_q10_q90"]
    )

    result = forecast_result.copy()

    scale = np.sqrt(
        np.maximum(
            result["predicted_quantity"],
            1,
        )
    )

    result["lower_bound"] = np.maximum(
        0,
        result["predicted_quantity"] + qz_low * scale,
    )

    result["upper_bound"] = (
        result["predicted_quantity"] + qz_high * scale
    )

    qt_low, qt_high = (
        interval["total_rel_q10_q90"]
    )

    monthly = (
        result.groupby("t")["predicted_quantity"]
        .sum()
        .reset_index()
    )

    monthly["lower_bound"] = (
        monthly["predicted_quantity"] * (1 + qt_low)
    )

    monthly["upper_bound"] = (
        monthly["predicted_quantity"] * (1 + qt_high)
    )

    return result, monthly


# =========================================================
# 7. FUNGSI UTAMA DEMAND FORECAST
# =========================================================

def forecast_demand(horizon=3):
    """
    Menjalankan Demand Forecast bulanan.

    Model produksi dimuat dari file joblib.
    Tidak ada proses training ulang.
    """

    if not isinstance(horizon, int) or not 1 <= horizon <= 12:
        raise ValueError(
            "horizon harus berupa bilangan bulat antara 1 dan 12."
        )

    model, metadata = load_demand_model()

    repair_data = get_repair_orders_data()
    external_data = get_external_factors_data()

    history, filtered_data, months, last_month = (
        prepare_demand_history(
            repair_data,
            metadata,
        )
    )

    monthly_calendar = build_monthly_calendar(
        external_data
    )

    # Bulan forecast dimulai setelah data aktual terakhir.
    forecast_months = pd.date_range(
        start=last_month + pd.offsets.MonthBegin(1),
        periods=horizon,
        freq="MS",
    )

    forecast_data, X_forecast = build_forecast_matrix(
        forecast_months,
        metadata["vehicle_parts"],
        monthly_calendar,
        metadata["feature_columns"],
    )

    predictions = model.predict(X_forecast)

    if not np.isfinite(predictions).all():
        raise ValueError(
            "Model menghasilkan prediksi yang tidak valid."
        )

    if (predictions < 0).any():
        raise ValueError(
            "Model menghasilkan prediksi negatif."
        )

    forecast_result = pd.DataFrame({
        "t": forecast_data["t"].values,
        "part": forecast_data["part"].values,
        "predicted_quantity": predictions,
    })

    forecast_result, monthly_summary = (
        add_prediction_intervals(
            forecast_result,
            metadata,
        )
    )

    # Informasi label data.
    data_labels = []

    for source in [repair_data, external_data]:
        if "data_label" in source.columns:
            data_labels.extend(
                source["data_label"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )

    data_labels = sorted(set(data_labels))

    is_synthetic = any(
        "SYNTHETIC" in label.upper()
        or "DEMO" in label.upper()
        for label in data_labels
    )

    # Format prediksi per kategori.
    forecast_items = [
        {
            "period": row.t.strftime("%Y-%m-%d"),
            "vehicle_part": row.part,
            "predicted_quantity": round(
                float(row.predicted_quantity), 2
            ),
            "lower_bound": round(
                float(row.lower_bound), 2
            ),
            "upper_bound": round(
                float(row.upper_bound), 2
            ),
        }
        for row in forecast_result.itertuples(index=False)
    ]

    # Format total bulanan.
    monthly_items = [
        {
            "period": row.t.strftime("%Y-%m-%d"),
            "predicted_quantity": round(
                float(row.predicted_quantity), 2
            ),
            "lower_bound": round(
                float(row.lower_bound), 2
            ),
            "upper_bound": round(
                float(row.upper_bound), 2
            ),
        }
        for row in monthly_summary.itertuples(index=False)
    ]

    return {
        "success": True,
        "model": {
            "name": metadata["model_name"],
            "algorithm": "LinearRegression",
            "model_type": metadata["model_type"],
            "features_count": metadata["feature_count"],
            "frequency": metadata["frequency"],
            "target": metadata["target"],
            "parameters": metadata["parameters"],
        },
        "data_info": {
            "training_observations": metadata["training_rows"],
            "source_observations": len(filtered_data),
            "first_period": months.min().strftime("%Y-%m-%d"),
            "last_period": last_month.strftime("%Y-%m-%d"),
            "categories_count": len(metadata["vehicle_parts"]),
            "data_labels": data_labels,
            "is_synthetic": is_synthetic,
        },
        "forecast": {
            "horizon": horizon,
            "unit": "quantity",
            "items": forecast_items,
        },
        "monthly_summary": {
            "unit": "quantity",
            "items": monthly_items,
        },
        "warning": (
            "Data yang digunakan merupakan data demo/sintetis. "
            "Hasil prediksi belum divalidasi menggunakan "
            "data operasional bengkel aktual."
            if is_synthetic
            else None
        ),
    }
