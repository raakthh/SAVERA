
"""
SAVERA Analytics - Operations Analytics

Menyediakan ringkasan operasional bengkel:
- Repair Orders
- Inventory
- Purchase Orders

Menggunakan data read-only dari data_sources.py.
Tidak melakukan perubahan database.
"""

import pandas as pd

from analytics.services.data_sources import (
    get_repair_orders_data,
    get_inventory_data,
    get_purchase_orders_data,
)


def _numeric(series):
    """Konversi kolom numerik dengan aman."""
    return pd.to_numeric(series, errors="coerce").fillna(0)


def _distribution(series):
    """Mengubah distribusi kategori menjadi dictionary."""
    counts = series.fillna("Unknown").astype(str).value_counts()
    return [
        {
            "name": str(name),
            "count": int(count),
        }
        for name, count in counts.items()
    ]


def _get_data_labels(dataframes):
    """Menggabungkan label data dari seluruh sumber."""
    labels = set()

    for df in dataframes:
        if not df.empty and "data_label" in df.columns:
            labels.update(
                df["data_label"].dropna().astype(str).unique()
            )

    return sorted(labels)


def get_operations_analytics():
    """
    Menghasilkan KPI Operations Analytics SAVERA.
    """

    # 1. Ambil data dari sumber yang sudah tersedia.
    repair = get_repair_orders_data().copy()
    inventory = get_inventory_data().copy()
    purchase = get_purchase_orders_data().copy()

    if repair.empty and inventory.empty and purchase.empty:
        raise ValueError("Data operasional belum tersedia.")

    # ==================================================
    # 2. REPAIR ORDERS
    # ==================================================

    total_repair = len(repair)

    repair_status = (
        repair["status"].fillna("").astype(str).str.strip().str.lower()
        if not repair.empty else pd.Series(dtype=str)
    )

    completed = int((repair_status == "completed").sum())
    cancelled = int((repair_status == "cancelled").sum())

    completion_rate = (
        completed / total_repair * 100
        if total_repair else 0
    )

    cancellation_rate = (
        cancelled / total_repair * 100
        if total_repair else 0
    )

    # Durasi aktual dihitung dari created_date sampai completed_date.
    if not repair.empty:
        created = pd.to_datetime(
            repair["created_date"], errors="coerce"
        )
        completed_date = pd.to_datetime(
            repair["completed_date"], errors="coerce"
        )

        actual_duration = (
            completed_date - created
        ).dt.days

        completed_duration = actual_duration[
            repair_status == "completed"
        ].dropna()
    else:
        completed_duration = pd.Series(dtype=float)

    duration_summary = {
        "count": int(completed_duration.count()),
        "average_days": (
            round(float(completed_duration.mean()), 2)
            if not completed_duration.empty else 0
        ),
        "median_days": (
            round(float(completed_duration.median()), 2)
            if not completed_duration.empty else 0
        ),
        "minimum_days": (
            int(completed_duration.min())
            if not completed_duration.empty else 0
        ),
        "maximum_days": (
            int(completed_duration.max())
            if not completed_duration.empty else 0
        ),
    }

    priority_distribution = (
        _distribution(repair["priority"])
        if not repair.empty else []
    )

    action_distribution = (
        _distribution(repair["repair_action"])
        if not repair.empty else []
    )

    repair_metrics = {
        "total_orders": total_repair,
        "completed_orders": completed,
        "cancelled_orders": cancelled,
        "completion_rate": round(completion_rate, 2),
        "cancellation_rate": round(cancellation_rate, 2),
        "duration": duration_summary,
        "priority_distribution": priority_distribution,
        "action_distribution": action_distribution,
    }

    # ==================================================
    # 3. INVENTORY
    # ==================================================

    total_inventory = len(inventory)

    if not inventory.empty:
        current_stock = _numeric(inventory["current_stock"])
        reorder_point = _numeric(inventory["reorder_point"])
        safety_stock = _numeric(inventory["safety_stock"])
        max_stock = _numeric(inventory["max_stock"])
        unit_cost = _numeric(inventory["unit_cost"])

        low_stock_mask = current_stock <= reorder_point
        out_of_stock_mask = current_stock <= 0
        safety_stock_mask = current_stock <= safety_stock

        stock_value = current_stock * unit_cost

        restock_quantity = (
            max_stock - current_stock
        ).clip(lower=0)

        low_stock_items = []

        for index in inventory.index[low_stock_mask]:
            low_stock_items.append({
                "part_id": str(inventory.at[index, "part_id"]),
                "part_name": str(inventory.at[index, "part_name"]),
                "current_stock": int(current_stock.at[index]),
                "reorder_point": int(reorder_point.at[index]),
                "safety_stock": int(safety_stock.at[index]),
                "max_stock": int(max_stock.at[index]),
                "recommended_restock_quantity": int(
                    restock_quantity.at[index]
                ),
            })

        total_stock_value = float(stock_value.sum())
        total_restock_quantity = int(
            restock_quantity[low_stock_mask].sum()
        )

        low_stock_count = int(low_stock_mask.sum())
        out_of_stock_count = int(out_of_stock_mask.sum())
        safety_stock_count = int(safety_stock_mask.sum())

        inventory_date = (
            pd.to_datetime(inventory["last_updated"], errors="coerce")
            .max()
        )
        inventory_as_of = (
            inventory_date.strftime("%Y-%m-%d")
            if pd.notna(inventory_date) else None
        )

    else:
        total_stock_value = 0
        total_restock_quantity = 0
        low_stock_count = 0
        out_of_stock_count = 0
        safety_stock_count = 0
        low_stock_items = []
        inventory_as_of = None

    inventory_metrics = {
        "total_items": total_inventory,
        "low_stock_items": low_stock_count,
        "out_of_stock_items": out_of_stock_count,
        "at_or_below_safety_stock": safety_stock_count,
        "total_stock_value": round(total_stock_value, 2),
        "recommended_restock_quantity": total_restock_quantity,
        "inventory_as_of": inventory_as_of,
        "low_stock_details": low_stock_items,
    }

    # ==================================================
    # 4. PURCHASE ORDERS
    # ==================================================

    total_po = len(purchase)

    if not purchase.empty:
        po_status = (
            purchase["status"].fillna("").astype(str).str.strip().str.lower()
        )

        received_mask = po_status == "received"
        open_mask = po_status == "open"

        received_count = int(received_mask.sum())
        open_count = int(open_mask.sum())

        total_spending = float(
            _numeric(purchase["total_cost"]).sum()
        )

        received_spending = float(
            _numeric(
                purchase.loc[received_mask, "total_cost"]
            ).sum()
        )

        open_spending = float(
            _numeric(
                purchase.loc[open_mask, "total_cost"]
            ).sum()
        )

        expected_date = pd.to_datetime(
            purchase["expected_date"], errors="coerce"
        )
        received_date = pd.to_datetime(
            purchase["received_date"], errors="coerce"
        )

        delivery_delay = (
            received_date - expected_date
        ).dt.days

        # Evaluasi ketepatan waktu hanya untuk PO yang diterima
        # dan memiliki kedua tanggal valid.
        valid_delivery = received_mask & delivery_delay.notna()
        valid_delays = delivery_delay[valid_delivery]

        delivery_count = int(valid_delays.count())
        on_time_count = int((valid_delays <= 0).sum())
        late_count = int((valid_delays > 0).sum())
        early_count = int((valid_delays < 0).sum())

        on_time_rate = (
            on_time_count / delivery_count * 100
            if delivery_count else 0
        )

        average_delay = (
            float(valid_delays.mean())
            if delivery_count else 0
        )

        average_late_days = (
            float(valid_delays[valid_delays > 0].mean())
            if late_count else 0
        )

        po_type_distribution = _distribution(
            purchase["po_type"]
        )

    else:
        received_count = 0
        open_count = 0
        total_spending = 0
        received_spending = 0
        open_spending = 0
        delivery_count = 0
        on_time_count = 0
        late_count = 0
        early_count = 0
        on_time_rate = 0
        average_delay = 0
        average_late_days = 0
        po_type_distribution = []

    procurement_metrics = {
        "total_purchase_orders": total_po,
        "received_orders": received_count,
        "open_orders": open_count,
        "total_spending": round(total_spending, 2),
        "received_spending": round(received_spending, 2),
        "open_spending": round(open_spending, 2),
        "delivery_performance": {
            "evaluated_orders": delivery_count,
            "on_time_orders": on_time_count,
            "late_orders": late_count,
            "early_orders": early_count,
            "on_time_rate": round(on_time_rate, 2),
            "average_delay_days": round(average_delay, 2),
            "average_late_days": round(average_late_days, 2),
        },
        "po_type_distribution": po_type_distribution,
    }

    # ==================================================
    # 5. DATA INFORMATION
    # ==================================================

    data_labels = _get_data_labels([
        repair,
        inventory,
        purchase,
    ])

    is_synthetic = any(
        "SYNTHETIC" in label.upper()
        or "DEMO" in label.upper()
        for label in data_labels
    )

    return {
        "success": True,
        "data_info": {
            "repair_orders_rows": total_repair,
            "inventory_rows": total_inventory,
            "purchase_orders_rows": total_po,
            "data_labels": data_labels,
            "is_synthetic": is_synthetic,
        },
        "repair_operations": repair_metrics,
        "inventory": inventory_metrics,
        "procurement": procurement_metrics,
        "warning": (
            "Data yang digunakan merupakan data demo/sintetis. "
            "Hasil analisis belum menggambarkan performa "
            "operasional bengkel aktual."
            if is_synthetic else None
        ),
    }
