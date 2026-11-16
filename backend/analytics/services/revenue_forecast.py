
"""
SAVERA Analytics - Revenue Forecasting

Model:
- StandardScaler
- HuberRegressor
- 16 fitur kalender dan trend
- Target dalam juta rupiah

Evaluasi menggunakan 102 minggu baseline da_models.
Model final dilatih menggunakan seluruh data mingguan yang tersedia.
"""

import numpy as np
import pandas as pd

from sklearn.base import clone
from sklearn.linear_model import HuberRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from analytics.services.calendar_features import get_calendar_features


# =========================================================
# KONFIGURASI MODEL
# =========================================================

CALENDAR_FLAGS = [
    "is_lebaran_week",
    "is_pre_lebaran",
    "is_post_lebaran",
    "is_year_end",
    "is_rainy_season",
    "is_school_holiday",
    "is_payday_week",
    "working_days",
]

WTL_FEATURES = [
    f"wtl_{week}" for week in range(-4, 3)
]

FEATURE_COLUMNS = CALENDAR_FLAGS + WTL_FEATURES + ["trend"]

TREND_ORIGIN = pd.Timestamp("2024-10-07")
MODEL_START = pd.Timestamp("2024-10-14")

# Batas data yang digunakan untuk mereplikasi evaluasi da_models.
REPLICATION_END = pd.Timestamp("2026-09-21")

HOLDOUT_WEEKS = 12


# =========================================================
# METRIK EVALUASI
# =========================================================

def calculate_metrics(actual, predicted):
    """
    Menghitung MAE, RMSE, dan WAPE.

    Input menggunakan satuan rupiah.
    """

    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)

    predicted = np.maximum(predicted, 0)

    mae = mean_absolute_error(actual, predicted)

    rmse = np.sqrt(
        mean_squared_error(actual, predicted)
    )

    denominator = np.sum(np.abs(actual))

    wape = (
        np.sum(np.abs(actual - predicted))
        / denominator * 100
        if denominator > 0
        else None
    )

    return {
        "mae": float(mae),
        "rmse": float(rmse),
        "wape": float(wape) if wape is not None else None,
    }


# =========================================================
# PEMBUATAN FITUR
# =========================================================

def build_revenue_features(df, external_factors):
    """
    Membentuk 16 fitur yang sama dengan da_models.

    df:
        DataFrame pendapatan mingguan dengan kolom period
        dan revenue.

    external_factors:
        DataFrame faktor kalender dari tabel external_factors.
    """

    required_columns = {"period", "revenue"}

    if not required_columns.issubset(df.columns):
        raise ValueError(
            "Data revenue harus memiliki kolom period dan revenue."
        )

    data = df[["period", "revenue"]].copy()

    data["period"] = pd.to_datetime(
        data["period"],
        errors="coerce",
    )

    data["revenue"] = pd.to_numeric(
        data["revenue"],
        errors="coerce",
    )

    data = data.dropna(
        subset=["period", "revenue"]
    )

    # Normalisasi ke awal minggu (Senin).
    data["period"] = (
        data["period"]
        .dt.to_period("W-SUN")
        .dt.start_time
    )

    # Pastikan satu baris untuk setiap minggu.
    data = (
        data.groupby("period", as_index=False)["revenue"]
        .sum()
        .sort_values("period")
        .reset_index(drop=True)
    )

    # Keluarkan minggu pertama yang merupakan periode parsial.
    data = data.loc[
        data["period"] >= MODEL_START
    ].copy()

    if data.empty:
        raise ValueError(
            "Tidak ada data revenue setelah tanggal 14 Oktober 2024."
        )

    # Ambil fitur kalender berdasarkan tanggal target.
    calendar = get_calendar_features(
        external_factors,
        data["period"],
        frequency="W",
    )

    calendar_columns = (
        ["period"] + CALENDAR_FLAGS + ["weeks_to_lebaran"]
    )

    missing_columns = [
        column
        for column in calendar_columns
        if column not in calendar.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Kolom kalender tidak tersedia: {missing_columns}"
        )

    data = data.merge(
        calendar[calendar_columns],
        on="period",
        how="left",
        validate="one_to_one",
    )

    # Buat fitur WTL -4 sampai 2.
    # weeks_to_lebaran yang kosong tetap diperlakukan sebagai
    # bukan bagian dari kategori WTL tertentu.
    for week in range(-4, 3):
        data[f"wtl_{week}"] = (
            data["weeks_to_lebaran"] == week
        ).astype(int)

    # Trend menggunakan titik awal yang sama dengan da_models.
    data["trend"] = (
        (data["period"] - TREND_ORIGIN).dt.days // 7
    ).astype(int)

    # Target dalam juta rupiah.
    data["revenue_million"] = (
        data["revenue"] / 1_000_000
    )

    # Pastikan semua fitur tersedia.
    missing_features = data[FEATURE_COLUMNS].isnull().sum()

    missing_features = missing_features[
        missing_features > 0
    ]

    if not missing_features.empty:
        raise ValueError(
            "Fitur kalender memiliki missing value: "
            f"{missing_features.to_dict()}. "
            "Periksa kelengkapan external_factors."
        )

    return data.reset_index(drop=True)


# =========================================================
# MODEL HUBER
# =========================================================

def create_model():
    """
    Pipeline sesuai arsitektur da_models.
    """

    return Pipeline([
        ("scaler", StandardScaler()),
        (
            "model",
            HuberRegressor(
                epsilon=1.35,
                max_iter=2000,
                alpha=0.0001,
            ),
        ),
    ])


# =========================================================
# CROSS-VALIDATION
# =========================================================

def evaluate_time_series_cv(X_train, y_train):
    """
    TimeSeriesSplit:
    - 5 fold
    - 8 minggu pengujian per fold

    Membandingkan Huber, Naive, dan Moving Average.
    """

    tscv = TimeSeriesSplit(
        n_splits=5,
        test_size=8,
    )

    actual_all = []
    huber_all = []
    naive_all = []
    moving_all = []

    for train_idx, test_idx in tscv.split(X_train):

        X_fold_train = X_train.iloc[train_idx]
        X_fold_test = X_train.iloc[test_idx]

        y_fold_train = y_train.iloc[train_idx]
        y_fold_test = y_train.iloc[test_idx]

        # Huber.
        fold_model = create_model()

        fold_model.fit(
            X_fold_train,
            y_fold_train,
        )

        pred_huber = np.maximum(
            fold_model.predict(X_fold_test),
            0,
        )

        # Baseline menggunakan histori sebelum minggu prediksi.
        actual_values = y_train.to_numpy()

        pred_naive = np.array([
            actual_values[index - 1]
            for index in test_idx
        ])

        pred_moving = np.array([
            actual_values[index - 4:index].mean()
            for index in test_idx
        ])

        actual_all.extend(y_fold_test.to_numpy())
        huber_all.extend(pred_huber)
        naive_all.extend(pred_naive)
        moving_all.extend(pred_moving)

    actual_all = np.asarray(actual_all) * 1_000_000

    predictions = {
        "huber": np.asarray(huber_all) * 1_000_000,
        "naive": np.asarray(naive_all) * 1_000_000,
        "moving_average": np.asarray(moving_all) * 1_000_000,
    }

    metrics = {
        name: calculate_metrics(actual_all, prediction)
        for name, prediction in predictions.items()
    }

    return {
        "metrics": metrics,
        "n_splits": 5,
        "test_size_per_fold": 8,
        "total_test_observations": len(actual_all),
    }


# =========================================================
# TRAINING DAN EVALUASI
# =========================================================

def train_revenue_model(df, external_factors):
    """
    Melakukan evaluasi holdout dan melatih model final.

    Evaluasi:
        102 minggu baseline da_models.
        90 minggu training + 12 minggu holdout.

    Model final:
        Seluruh data yang tersedia setelah MODEL_START.
    """

    features = build_revenue_features(
        df,
        external_factors,
    )

    # Dataset benchmark untuk menjaga perbandingan
    # dengan hasil eksperimen da_models.
    benchmark = features.loc[
        features["period"] <= REPLICATION_END
    ].copy()

    if len(benchmark) != 102:
        raise ValueError(
            "Dataset benchmark tidak berjumlah 102 minggu. "
            f"Ditemukan {len(benchmark)} minggu. "
            "Periksa rentang dan kelengkapan data."
        )

    X_benchmark = benchmark[FEATURE_COLUMNS]
    y_benchmark = benchmark["revenue_million"]

    split_index = len(benchmark) - HOLDOUT_WEEKS

    X_train = X_benchmark.iloc[:split_index]
    X_test = X_benchmark.iloc[split_index:]

    y_train = y_benchmark.iloc[:split_index]
    y_test = y_benchmark.iloc[split_index:]

    # Evaluasi holdout.
    evaluation_model = create_model()

    evaluation_model.fit(
        X_train,
        y_train,
    )

    predictions = np.maximum(
        evaluation_model.predict(X_test),
        0,
    )

    metrics = calculate_metrics(
        y_test.to_numpy() * 1_000_000,
        predictions * 1_000_000,
    )

    evaluation = pd.DataFrame({
        "period": benchmark["period"].iloc[split_index:].values,
        "actual_revenue": y_test.to_numpy() * 1_000_000,
        "predicted_revenue": predictions * 1_000_000,
    })

    # Cross-validation pada 90 minggu training.
    cv_result = evaluate_time_series_cv(
        X_train,
        y_train,
    )

    # Model final dilatih dengan seluruh data yang tersedia.
    X_final = features[FEATURE_COLUMNS]
    y_final = features["revenue_million"]

    final_model = create_model()

    final_model.fit(
        X_final,
        y_final,
    )

    return {
        "model": final_model,
        "features": features,
        "external_factors": external_factors.copy(),
        "metrics": metrics,
        "cv_metrics": cv_result,
        "evaluation": evaluation,
        "train_size": len(X_train),
        "test_size": len(X_test),
        "final_training_size": len(X_final),
        "frequency": "W",
    }


# =========================================================
# FORECASTING
# =========================================================

def forecast_revenue(training_result, horizon=4):
    """
    Membuat prediksi pendapatan mingguan.

    Model tidak menggunakan lag, sehingga prediksi beberapa
    minggu ke depan tidak memerlukan recursive forecasting.

    Fitur kalender masa depan diambil dari external_factors.
    """

    if not isinstance(horizon, int) or horizon < 1:
        raise ValueError(
            "Horizon harus berupa bilangan bulat minimal 1."
        )

    model = training_result["model"]
    features = training_result["features"]
    external_factors = training_result["external_factors"]

    last_period = features["period"].max()

    future_dates = pd.date_range(
        start=last_period + pd.Timedelta(days=7),
        periods=horizon,
        freq="7D",
    )

    future_calendar = get_calendar_features(
        external_factors,
        future_dates,
        frequency="W",
    )

    for week in range(-4, 3):
        future_calendar[f"wtl_{week}"] = (
            future_calendar["weeks_to_lebaran"] == week
        ).astype(int)

    future_calendar["trend"] = (
        (future_calendar["period"] - TREND_ORIGIN).dt.days // 7
    ).astype(int)

    missing_features = future_calendar[FEATURE_COLUMNS].isnull().sum()

    missing_features = missing_features[
        missing_features > 0
    ]

    if not missing_features.empty:
        raise ValueError(
            "Faktor kalender untuk periode forecast belum lengkap: "
            f"{missing_features.to_dict()}. "
            "Lengkapi external_factors terlebih dahulu."
        )

    X_future = future_calendar[FEATURE_COLUMNS]

    predictions = np.maximum(
        model.predict(X_future),
        0,
    )

    # Konversi dari juta rupiah menjadi rupiah.
    predictions = predictions * 1_000_000

    return pd.DataFrame({
        "period": future_calendar["period"],
        "predicted_revenue": predictions,
    })
