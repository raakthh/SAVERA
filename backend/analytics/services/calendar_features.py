
"""
SAVERA Analytics - Calendar Features

Mengolah faktor kalender eksternal untuk kebutuhan forecasting.
"""

import pandas as pd


BOOLEAN_COLUMNS = [
    "is_lebaran_week",
    "is_pre_lebaran",
    "is_post_lebaran",
    "is_year_end",
    "is_rainy_season",
    "is_school_holiday",
    "is_payday_week",
]


def preprocess_external_factors(df):
    """
    Membersihkan data faktor eksternal.
    """
    data = df.copy()

    data["week_start"] = pd.to_datetime(
        data["week_start"],
        errors="coerce",
    )

    numeric_columns = [
        "weeks_to_lebaran",
        "working_days",
    ]

    for column in numeric_columns:
        data[column] = pd.to_numeric(
            data[column],
            errors="coerce",
        )

    for column in BOOLEAN_COLUMNS:
        data[column] = (
            data[column]
            .astype("string")
            .str.strip()
            .str.lower()
            .map({
                "true": 1,
                "false": 0,
                "1": 1,
                "0": 0,
                "yes": 1,
                "no": 0,
            })
        )

    data = data.dropna(subset=["week_start"])

    data = data.sort_values(
        "week_start"
    ).reset_index(drop=True)

    return data


def get_calendar_features(df, target_dates, frequency="W"):
    """
    Menggabungkan kalender eksternal dengan tanggal target.

    frequency:
        W = mingguan
        M = bulanan

    Jika tanggal tidak tersedia dalam external_factors,
    fitur dasar kalender tetap dibuat. Faktor eksternal
    yang tidak diketahui dibiarkan kosong, bukan diasumsikan 0.
    """
    if frequency not in {"W", "M"}:
        raise ValueError(
            "frequency harus 'W' atau 'M'."
        )

    calendar = preprocess_external_factors(df)

    dates = pd.DataFrame({
        "period": pd.to_datetime(target_dates, errors="coerce")
    })

    dates = dates.dropna(subset=["period"]).copy()

    if frequency == "W":
        dates["week_start"] = (
            dates["period"]
            .dt.to_period("W-SUN")
            .dt.start_time
        )
    else:
        dates["week_start"] = (
            dates["period"]
            .dt.to_period("M")
            .dt.start_time
        )

    # Agregasi kalender mingguan ke tingkat bulanan jika diperlukan.
    if frequency == "M":
        calendar = calendar.copy()
        calendar["period"] = (
            calendar["week_start"]
            .dt.to_period("M")
            .dt.start_time
        )

        calendar = (
            calendar.groupby("period", as_index=False)
            .agg({
                **{
                    column: "max"
                    for column in BOOLEAN_COLUMNS
                },
                "weeks_to_lebaran": "min",
                "working_days": "sum",
            })
        )

        result = dates.merge(
            calendar,
            left_on="week_start",
            right_on="period",
            how="left",
            suffixes=("", "_calendar"),
        )

        result = result.drop(
            columns=["period_calendar"],
            errors="ignore",
        )

    else:
        result = dates.merge(
            calendar,
            on="week_start",
            how="left",
        )

    result = result.drop(
        columns=["week_start"],
        errors="ignore",
    )

    result["month"] = result["period"].dt.month
    result["quarter"] = result["period"].dt.quarter
    result["year"] = result["period"].dt.year

    result["month_sin"] = (
        __import__("numpy").sin(
            2 * __import__("numpy").pi
            * result["month"] / 12
        )
    )

    result["month_cos"] = (
        __import__("numpy").cos(
            2 * __import__("numpy").pi
            * result["month"] / 12
        )
    )

    return result
