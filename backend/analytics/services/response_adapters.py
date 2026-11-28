
"""
SAVERA Analytics - Response Adapters

Mengubah output service analytics menjadi kontrak
respons yang digunakan oleh frontend.

Tidak mengubah algoritma model atau melakukan training.
"""

import pandas as pd
import numpy as np
import json
import os
from pathlib import Path
from datetime import date, datetime

from analytics.services.data_sources import (
    get_demand_history,
    get_inventory_data,
    get_purchase_orders_data,
)

from analytics.services.preprocessing import (
    preprocess_demand,
    aggregate_demand_monthly,
    preprocess_revenue,
)


def _safe_float(value, default=0.0):
    """Mengubah nilai menjadi float yang aman untuk JSON."""
    try:
        result = float(value)
        return result if pd.notna(result) else default
    except (TypeError, ValueError):
        return default


def _date_string(value):
    """Mengubah tanggal menjadi YYYY-MM-DD."""
    if value is None or pd.isna(value):
        return None

    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _month_string(value):
    """Mengubah periode menjadi YYYY-MM."""
    if value is None or pd.isna(value):
        return None

    return pd.Timestamp(value).strftime("%Y-%m")


def adapt_demand_response(service_result):
    """
    Mengubah output forecast_demand() menjadi kontrak frontend.

    Forecast model berada pada level vehicle_part.
    Adapter mengalokasikannya ke part_id berdasarkan
    proporsi permintaan historis masing-masing sparepart.
    """

    if not service_result or not service_result.get("success"):
        raise ValueError("Hasil Demand Forecast tidak valid.")

    # -----------------------------------------------------
    # 1. Ambil data aktual per sparepart
    # -----------------------------------------------------

    demand_raw = get_demand_history()

    if demand_raw.empty:
        raise ValueError("Data demand history tidak tersedia.")

    demand = preprocess_demand(demand_raw)

    if demand.empty:
        raise ValueError("Data demand history tidak memiliki data valid.")

    monthly = aggregate_demand_monthly(demand)

    monthly["period"] = pd.to_datetime(
        monthly["period"],
        errors="coerce",
    )

    monthly = monthly.dropna(subset=["period", "part_id"])

    monthly["part_id"] = monthly["part_id"].astype(str).str.strip()

    # -----------------------------------------------------
    # 2. Ambil data inventory
    # -----------------------------------------------------

    inventory = get_inventory_data()

    if inventory.empty:
        raise ValueError("Data inventory tidak tersedia.")

    inventory = inventory.copy()
    inventory["part_id"] = inventory["part_id"].astype(str).str.strip()

    # Satu baris inventory per sparepart.
    inventory = inventory.drop_duplicates(
        subset=["part_id"],
        keep="last",
    )

    # -----------------------------------------------------
    # 3. Ambil purchase order yang masih Open
    # -----------------------------------------------------

    purchase_orders = get_purchase_orders_data()

    open_po_by_part = {}

    if not purchase_orders.empty:
        po = purchase_orders.copy()

        po["part_id"] = po["part_id"].astype(str).str.strip()
        po["status"] = po["status"].astype(str).str.strip().str.lower()

        po["quantity"] = pd.to_numeric(
            po["quantity"],
            errors="coerce",
        ).fillna(0)

        po["received_quantity"] = pd.to_numeric(
            po["received_quantity"],
            errors="coerce",
        ).fillna(0)

        po = po[po["status"] == "open"].copy()

        po["remaining_qty"] = (
            po["quantity"] - po["received_quantity"]
        ).clip(lower=0)

        po = po[po["remaining_qty"] > 0]

        for row in po.itertuples(index=False):
            part_id = str(row.part_id)

            open_po_by_part.setdefault(part_id, []).append({
                "po_id": str(row.po_id),
                "qty": _safe_float(row.remaining_qty),
                "expected_date": _date_string(row.expected_date),
            })

    # -----------------------------------------------------
    # 4. Susun data aktual per sparepart
    # -----------------------------------------------------

    actual_by_part = {}

    for part_id, group in monthly.groupby("part_id"):
        actual_by_part[part_id] = (
            group.sort_values("period")
            .to_dict("records")
        )

    all_periods = sorted({
        _month_string(value)
        for value in monthly["period"].dropna()
    })

    # -----------------------------------------------------
    # 5. Buat daftar sparepart
    # -----------------------------------------------------

    parts = []
    part_category = {}

    for row in inventory.itertuples(index=False):
        part_id = str(row.part_id)

        part_name = getattr(row, "part_name", None)
        brand = getattr(row, "brand", None)
        vehicle_part = getattr(row, "vehicle_part", None)

        part_category[part_id] = vehicle_part

        actual_rows = actual_by_part.get(part_id, [])

        actual = []

        for item in actual_rows:
            actual.append({
                "period": _month_string(item["period"]),
                "demand": _safe_float(item["quantity_demanded"]),
                "used": _safe_float(item["quantity_used"]),
            })

        open_po = open_po_by_part.get(part_id, [])

        open_po_qty = sum(
            item["qty"] for item in open_po
        )

        parts.append({
            "part_id": part_id,
            "part_name": part_name,
            "brand": brand,
            "vehicle_part": vehicle_part,
            "actual": actual,
            "current_stock": _safe_float(
                getattr(row, "current_stock", 0)
            ),
            "reorder_point": _safe_float(
                getattr(row, "reorder_point", 0)
            ),
            "safety_stock": _safe_float(
                getattr(row, "safety_stock", 0)
            ),
            "stock_as_of": _date_string(
                getattr(row, "last_updated", None)
            ),
            "open_po_qty": open_po_qty,
            "open_po": open_po,
            "lead_time_days": _safe_float(
                getattr(row, "lead_time_days", 0)
            ),
        })

    # -----------------------------------------------------
    # 6. Alokasikan forecast kategori ke sparepart
    # -----------------------------------------------------

    forecast_items = (
        service_result.get("forecast", {}).get("items", [])
    )

    forecast_by_part = {}

    forecast_periods = sorted({
        _month_string(item["period"])
        for item in forecast_items
        if item.get("period")
    })

    # Kelompokkan sparepart berdasarkan kategori.
    parts_by_category = {}

    for part in parts:
        category = part["vehicle_part"]

        if category:
            parts_by_category.setdefault(category, []).append(
                part["part_id"]
            )

    # Data historis untuk menghitung proporsi.
    latest_period = monthly["period"].max()

    recent_start = latest_period - pd.DateOffset(months=11)

    recent = monthly[
        monthly["period"] >= recent_start
    ].copy()

    for forecast in forecast_items:
        category = forecast.get("vehicle_part")

        category_parts = parts_by_category.get(category, [])

        if not category_parts:
            continue

        # Prioritas bobot: 12 bulan terakhir.
        recent_category = recent[
            recent["part_id"].isin(category_parts)
        ]

        weights = (
            recent_category.groupby("part_id")["quantity_demanded"]
            .sum()
            .to_dict()
        )

        total_weight = sum(
            max(0, _safe_float(weights.get(pid)))
            for pid in category_parts
        )

        # Fallback ke seluruh histori jika 12 bulan terakhir
        # tidak memiliki permintaan.
        if total_weight <= 0:
            historical_category = monthly[
                monthly["part_id"].isin(category_parts)
            ]

            weights = (
                historical_category.groupby("part_id")[
                    "quantity_demanded"
                ].sum().to_dict()
            )

            total_weight = sum(
                max(0, _safe_float(weights.get(pid)))
                for pid in category_parts
            )

        # Jika semua histori nol, distribusikan merata.
        if total_weight <= 0:
            weights = {
                pid: 1.0 for pid in category_parts
            }
            total_weight = float(len(category_parts))

        period = _month_string(forecast["period"])

        category_forecast = _safe_float(
            forecast.get("predicted_quantity")
        )

        category_lower = _safe_float(
            forecast.get("lower_bound")
        )

        category_upper = _safe_float(
            forecast.get("upper_bound")
        )

        for part_id in category_parts:
            share = (
                max(0, _safe_float(weights.get(part_id)))
                / total_weight
            )

            forecast_by_part.setdefault(part_id, []).append({
                "period": period,
                "forecast": round(category_forecast * share, 4),
                "lower_80": round(category_lower * share, 4),
                "upper_80": round(category_upper * share, 4),
            })

    # -----------------------------------------------------
    # 7. Susun respons akhir
    # -----------------------------------------------------

    return {
        "success": True,
        "unit": "quantity",
        "model": service_result.get("model", {}),
        "data_info": service_result.get("data_info", {}),
        "warning": service_result.get("warning"),
        "periods": all_periods,
        "forecast_periods": forecast_periods,
        "parts": parts,
        "forecast_by_part": forecast_by_part,
        "backtest_by_part": {},
    }



def adapt_revenue_response(raw_revenue):
    """
    Menggabungkan aktual invoice Supabase dengan hasil modeling Revenue
    untuk menghasilkan struktur respons yang sesuai kontrak frontend.

    Forecast dan interval dibaca langsung dari CSV modeling.
    Tidak ada training ulang atau perhitungan ulang forecast.
    """

    if raw_revenue is None or raw_revenue.empty:
        raise ValueError("Data invoice belum tersedia.")

    # Lokasi frontend/modeling, dengan opsi override untuk deployment.
    project_root = Path(__file__).resolve().parents[3]
    default_model_dir = project_root / "frontend" / "modeling"
    model_dir = Path(os.getenv("SAVERA_MODELING_DIR", str(default_model_dir)))

    weekly_path = model_dir / "forecast_pendapatan_mingguan.csv"
    monthly_path = model_dir / "forecast_pendapatan_bulanan.csv"
    metrics_path = model_dir / "metrik_utama.csv"
    result_path = model_dir / "_hasil_pendapatan.json"

    required_files = [weekly_path, monthly_path, metrics_path]
    missing_files = [str(path) for path in required_files if not path.exists()]

    if missing_files:
        raise FileNotFoundError(
            "File hasil modeling Revenue tidak ditemukan: "
            + ", ".join(missing_files)
        )

    # ---------------------------------------------------------
    # Helper lokal agar pembulatan sama dengan build_data.py
    # ---------------------------------------------------------
    def r4(value):
        return None if value is None else round(float(value), 4)

    def to_date(value):
        return pd.Timestamp(value).date()

    def month_key(value):
        return f"{value.year}-{value.month:02d}"

    def monday(value):
        return value - pd.Timedelta(days=value.weekday())

    def month_after(value):
        year, month = value.year, value.month
        if month == 12:
            return f"{year + 1}-01"
        return f"{year}-{month + 1:02d}"

    def months_between(start, end):
        result = []
        year, month = map(int, start.split("-"))

        while f"{year}-{month:02d}" <= end:
            result.append(f"{year}-{month:02d}")
            month += 1
            if month > 12:
                month = 1
                year += 1

        return result

    def moving_average(values, window):
        result = []

        for index in range(len(values)):
            current_window = values[max(0, index - window + 1): index + 1]

            if len(current_window) == window:
                result.append(r4(sum(current_window) / window))
            else:
                result.append(None)

        return result

    def metric(level):
        matched = metrics[
            (metrics["level"] == level)
            & metrics["cakupan"].astype(str).str.startswith("walk-forward")
        ]

        if matched.empty:
            return None

        row = matched.iloc[0]

        return {
            "wape_pct": round(float(row["WAPE"]), 2),
            "mape_pct": round(float(row["MAPE"]), 2),
            "bias_pct": round(float(row["Bias_pct"]), 2),
            "scope": str(row["cakupan"]),
            "n": int(float(row["n"])),
        }

    # ---------------------------------------------------------
    # Baca hasil forecast dari CSV modeling
    # ---------------------------------------------------------
    weekly_forecast_df = pd.read_csv(weekly_path)
    monthly_forecast_df = pd.read_csv(monthly_path)
    metrics = pd.read_csv(metrics_path)

    weekly_required = {
        "week_start", "forecast", "lower_80", "upper_80"
    }
    monthly_required = {
        "periode", "forecast", "lower_80", "upper_80"
    }

    if not weekly_required.issubset(weekly_forecast_df.columns):
        raise ValueError("Kolom CSV forecast mingguan tidak sesuai.")

    if not monthly_required.issubset(monthly_forecast_df.columns):
        raise ValueError("Kolom CSV forecast bulanan tidak sesuai.")

    if weekly_forecast_df.empty or monthly_forecast_df.empty:
        raise ValueError("CSV forecast Revenue kosong.")

    weekly_forecast_df = weekly_forecast_df.sort_values("week_start")
    monthly_forecast_df = monthly_forecast_df.sort_values("periode")

    weekly_forecast = [
        {
            "week_start": str(row["week_start"])[:10],
            "forecast": r4(row["forecast"]),
            "lower_80": r4(row["lower_80"]),
            "upper_80": r4(row["upper_80"]),
        }
        for _, row in weekly_forecast_df.iterrows()
    ]

    monthly_forecast = [
        {
            "period": str(row["periode"])[:7],
            "forecast": r4(row["forecast"]),
            "lower_80": r4(row["lower_80"]),
            "upper_80": r4(row["upper_80"]),
        }
        for _, row in monthly_forecast_df.iterrows()
    ]

    # ---------------------------------------------------------
    # Baca data invoice dan samakan preprocessing frontend
    # ---------------------------------------------------------
    invoice_data = preprocess_revenue(raw_revenue)

    if invoice_data.empty:
        raise ValueError("Tidak ada invoice valid untuk Revenue Forecast.")

    invoice_data = invoice_data.copy()
    invoice_data["invoice_date"] = pd.to_datetime(
        invoice_data["invoice_date"]
    )

    invoice_rows = [
        (timestamp.date(), float(amount))
        for timestamp, amount in zip(
            invoice_data["invoice_date"],
            invoice_data["total_amount"],
        )
    ]

    first_invoice, last_invoice = (
        min(date for date, _ in invoice_rows),
        max(date for date, _ in invoice_rows),
    )

    first_forecast_week = to_date(
        min(row["week_start"] for row in weekly_forecast)
    )
    first_forecast_month = min(
        row["period"] for row in monthly_forecast
    )

    # ---------------------------------------------------------
    # Aktual mingguan: hanya minggu penuh sebelum forecast
    # ---------------------------------------------------------
    weekly_totals = {}

    for invoice_date, amount in invoice_rows:
        week_start = monday(pd.Timestamp(invoice_date)).date()
        weekly_totals[week_start] = (
            weekly_totals.get(week_start, 0.0) + amount
        )

    first_week = monday(pd.Timestamp(first_invoice)).date()

    if first_invoice.weekday() != 0:
        first_week += pd.Timedelta(days=7)

    actual_weeks = []
    current_week = first_week

    while (
        current_week < first_forecast_week
        and current_week + pd.Timedelta(days=6) <= last_invoice
    ):
        actual_weeks.append(current_week)
        current_week += pd.Timedelta(days=7)

    weekly_values = [
        weekly_totals.get(week, 0.0) / 1_000_000
        for week in actual_weeks
    ]

    weekly_actual = [
        {
            "week_start": week.isoformat(),
            "value": r4(value),
        }
        for week, value in zip(actual_weeks, weekly_values)
    ]

    # ---------------------------------------------------------
    # Aktual bulanan: bulan kalender penuh sebelum forecast
    # ---------------------------------------------------------
    monthly_totals = {}

    for invoice_date, amount in invoice_rows:
        period = month_key(invoice_date)
        monthly_totals[period] = (
            monthly_totals.get(period, 0.0) + amount
        )

    if first_invoice.day == 1:
        first_full_month = month_key(first_invoice)
    else:
        first_full_month = month_after(first_invoice)

    forecast_year, forecast_month = map(
        int, first_forecast_month.split("-")
    )

    if forecast_month == 1:
        previous_forecast_month = f"{forecast_year - 1}-12"
    else:
        previous_forecast_month = (
            f"{forecast_year}-{forecast_month - 1:02d}"
        )

    actual_months = months_between(
        first_full_month,
        previous_forecast_month,
    )

    monthly_values = [
        monthly_totals.get(period, 0.0) / 1_000_000
        for period in actual_months
    ]

    monthly_actual = [
        {
            "period": period,
            "value": r4(value),
        }
        for period, value in zip(actual_months, monthly_values)
    ]

    # ---------------------------------------------------------
    # Month-to-date: tetap dalam Rupiah, bukan Rp juta
    # ---------------------------------------------------------
    mtd_period = month_key(last_invoice)

    mtd_rows = [
        (date, amount)
        for date, amount in invoice_rows
        if month_key(date) == mtd_period
    ]

    month_to_date = {
        "period": mtd_period,
        "as_of": last_invoice.isoformat(),
        "value_rp": round(sum(amount for _, amount in mtd_rows)),
        "n_invoices": len(mtd_rows),
        "complete": (
            (last_invoice + pd.Timedelta(days=1)).month
            != last_invoice.month
        ),
    }

    # ---------------------------------------------------------
    # Metadata model
    # ---------------------------------------------------------
    model_name = None
    model_params = {}

    if result_path.exists():
        with open(result_path, "r", encoding="utf-8") as file:
            model_result = json.load(file)

        model_name = model_result.get("final")
        model_params = model_result.get("final_params", {})

    if not model_name and "model" in weekly_forecast_df.columns:
        model_name = str(weekly_forecast_df.iloc[0]["model"])

    return {
        "unit": "Rp juta",
        "model": model_name,
        "model_params": model_params,
        "weekly": {
            "actual": weekly_actual,
            "moving_avg": {
                "window": 4,
                "values": moving_average(weekly_values, 4),
            },
            "forecast": weekly_forecast,
            "backtest": [],
            "error": metric("pendapatan_mingguan"),
        },
        "monthly": {
            "actual": monthly_actual,
            "moving_avg": {
                "window": 3,
                "values": moving_average(monthly_values, 3),
            },
            "forecast": monthly_forecast,
            "backtest": [],
            "error": metric("pendapatan_bulanan"),
        },
        "month_to_date": month_to_date,
        "notes": (
            "Aktual = jumlah total_amount invoice per minggu "
            "(Senin) atau bulan kalender. Aktual hanya mencakup "
            "periode penuh sebelum forecast pertama."
        ),
        "warning": (
            "Data dan hasil modeling Revenue Forecast menggunakan "
            "dataset demo/sintetis, bukan catatan pendapatan aktual "
            "operasional bengkel."
        ),
    }



def adapt_segment_response(service_result):
    """
    Mengubah hasil Customer Segmentation menjadi kontrak frontend.
    Tidak mengubah perhitungan RFM.
    """

    if not service_result or not service_result.get("success"):
        raise ValueError("Hasil Customer Segmentation tidak valid.")

    raw_customers = (
        service_result.get("customers", {}).get("items", [])
    )

    if not raw_customers:
        raise ValueError("Data pelanggan untuk segmentasi kosong.")

    df = pd.DataFrame(raw_customers)

    required = {
        "customer_id",
        "customer_name",
        "customer_type",
        "city",
        "segment",
        "frequency",
        "monetary",
        "recency_days",
    }

    if not required.issubset(df.columns):
        raise ValueError(
            "Kolom hasil RFM tidak lengkap untuk adapter segmentasi."
        )

    # ID numerik yang konsisten untuk setiap nama segmen.
    segment_order = [
        "Champions",
        "Loyal Customers",
        "Potential Loyalists",
        "Recent Customers",
        "Needs Attention",
        "At Risk",
        "Can't Lose Them",
        "Hibernating",
        "No Transaction",
    ]

    existing_segments = set(df["segment"].dropna().astype(str))

    ordered_segments = [
        name for name in segment_order
        if name in existing_segments
    ]

    ordered_segments += sorted(
        existing_segments - set(ordered_segments)
    )

    segment_ids = {
        name: index
        for index, name in enumerate(ordered_segments, start=1)
    }

    descriptions = {
        "Champions": "Pelanggan dengan frekuensi dan nilai transaksi tinggi serta transaksi terbaru.",
        "Loyal Customers": "Pelanggan dengan frekuensi transaksi tinggi dan hubungan yang konsisten.",
        "Potential Loyalists": "Pelanggan yang relatif baru dan berpotensi menjadi pelanggan loyal.",
        "Recent Customers": "Pelanggan yang baru melakukan transaksi.",
        "Needs Attention": "Pelanggan yang perlu diperhatikan agar tetap aktif.",
        "At Risk": "Pelanggan yang mulai lama tidak melakukan transaksi.",
        "Can't Lose Them": "Pelanggan bernilai tinggi yang sudah lama tidak bertransaksi.",
        "Hibernating": "Pelanggan yang sudah lama tidak aktif dengan frekuensi transaksi rendah.",
        "No Transaction": "Pelanggan yang belum memiliki transaksi berhasil dibayar.",
    }

    def optional_number(value, integer=False):
        if pd.isna(value):
            return None

        number = float(value)
        return int(number) if integer else round(number, 2)

    def optional_text(value):
        if value is None or pd.isna(value):
            return None

        return str(value)

    # Susun daftar pelanggan sesuai kontrak frontend.
    customers = []

    for row in df.to_dict(orient="records"):
        segment_name = str(row["segment"])

        customers.append({
            "customer_id": str(row["customer_id"]),
            "name": row.get("customer_name"),
            "city": row.get("city"),
            "customer_type": row.get("customer_type"),
            "segment_id": segment_ids[segment_name],
            "R": optional_number(row.get("recency_days"), integer=True),
            "F": optional_number(row.get("frequency"), integer=True),
            "M": optional_number(row.get("monetary")),
            "last_transaction": optional_text(row.get("last_transaction")),
            "rfm_score": optional_text(row.get("rfm_score")),
            "r_score": optional_number(row.get("r_score"), integer=True),
            "f_score": optional_number(row.get("f_score"), integer=True),
            "m_score": optional_number(row.get("m_score"), integer=True),
            "data_label": row.get("data_label"),
        })

    # Susun profil dan statistik median RFM.
    profiles = []

    for segment_name in ordered_segments:
        group = df[df["segment"].astype(str) == segment_name]

        profiles.append({
            "segment_id": segment_ids[segment_name],
            "segment_name": segment_name,
            "count": int(len(group)),
            "kind": "rule",
            "R_median": optional_number(
                pd.to_numeric(group["recency_days"], errors="coerce").median()
            ),
            "F_median": optional_number(
                pd.to_numeric(group["frequency"], errors="coerce").median()
            ),
            "M_median": optional_number(
                pd.to_numeric(group["monetary"], errors="coerce").median()
            ),
            "description": descriptions.get(
                segment_name,
                "Segmen pelanggan berdasarkan hasil analisis RFM."
            ),
        })

    data_info = service_result.get("data_info", {})

    return {
        "success": True,
        "method": service_result.get("method", "RFM"),
        "reference_date": service_result.get("reference_date"),
        "data_info": data_info,
        "meta": data_info,
        "profiles": profiles,
        "customers": customers,

        # Mempertahankan ringkasan lama untuk kompatibilitas.
        "segment_summary": service_result.get("segment_summary", {}),
        "customer_details": {
            "items": [
                {
                    key: (
                        _date_string(value)
                        if isinstance(value, (date, datetime))
                        else optional_text(value)
                        if isinstance(value, (float, np.floating))
                        and not np.isfinite(value)
                        else value
                    )
                    for key, value in row.items()
                }
                for row in raw_customers
            ],
        },
    }
