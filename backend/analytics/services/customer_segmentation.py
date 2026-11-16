
"""
SAVERA Analytics - Customer Segmentation

Menghitung segmentasi pelanggan menggunakan metode RFM:
Recency, Frequency, Monetary.
"""

import pandas as pd

from django.utils import timezone

from analytics.services.data_sources import (
    get_customer_data,
    get_customer_transactions,
)


def _assign_segment(row):
    """Menentukan segmen berdasarkan skor RFM."""

    r = row["r_score"]
    f = row["f_score"]
    m = row["m_score"]

    if r >= 4 and f >= 4 and m >= 4:
        return "Champions"
    if r <= 2 and f >= 4 and m >= 4:
        return "Can't Lose Them"
    if r >= 3 and f >= 4:
        return "Loyal Customers"
    if r >= 4 and f >= 2:
        return "Potential Loyalists"
    if r >= 4:
        return "Recent Customers"
    if r <= 2 and f >= 3:
        return "At Risk"
    if r == 3:
        return "Needs Attention"

    return "Hibernating"


def _calculate_rfm_scores(rfm):
    """Mengubah nilai RFM menjadi skor 1-5."""

    # Rank digunakan agar pembagian kuantil tetap berjalan
    # meskipun banyak pelanggan memiliki nilai yang sama.
    r_rank = rfm["recency_days"].rank(method="first")
    f_rank = rfm["frequency"].rank(method="first")
    m_rank = rfm["monetary"].rank(method="first")

    rfm["r_score"] = pd.qcut(
        r_rank,
        q=5,
        labels=[5, 4, 3, 2, 1],
    ).astype(int)

    rfm["f_score"] = pd.qcut(
        f_rank,
        q=5,
        labels=[1, 2, 3, 4, 5],
    ).astype(int)

    rfm["m_score"] = pd.qcut(
        m_rank,
        q=5,
        labels=[1, 2, 3, 4, 5],
    ).astype(int)

    rfm["rfm_score"] = (
        rfm["r_score"].astype(str)
        + rfm["f_score"].astype(str)
        + rfm["m_score"].astype(str)
    )

    rfm["segment"] = rfm.apply(_assign_segment, axis=1)

    return rfm


def get_customer_segmentation():
    """
    Menghasilkan segmentasi seluruh pelanggan berdasarkan RFM.
    Pelanggan tanpa transaksi tetap disertakan.
    """

    customers = get_customer_data()
    transactions = get_customer_transactions()

    if customers.empty:
        raise ValueError("Data pelanggan tidak tersedia.")

    if transactions.empty:
        raise ValueError("Data transaksi tidak tersedia.")

    required_customer_columns = [
        "customer_id",
        "customer_name",
        "customer_type",
        "city",
    ]

    required_transaction_columns = [
        "invoice_id",
        "customer_id",
        "payment_date",
        "invoice_date",
        "total_amount",
        "payment_status",
    ]

    if not set(required_customer_columns).issubset(customers.columns):
        raise ValueError("Kolom data pelanggan tidak lengkap.")

    if not set(required_transaction_columns).issubset(transactions.columns):
        raise ValueError("Kolom data transaksi tidak lengkap.")

    # Hanya transaksi yang sudah dibayar.
    tx = transactions[
        transactions["payment_status"].astype(str).str.strip().str.lower()
        == "paid"
    ].copy()

    tx["total_amount"] = pd.to_numeric(
        tx["total_amount"],
        errors="coerce",
    )

    tx["payment_date"] = pd.to_datetime(
        tx["payment_date"],
        errors="coerce",
    )

    tx["invoice_date"] = pd.to_datetime(
        tx["invoice_date"],
        errors="coerce",
    )

    # Gunakan payment_date; jika kosong, gunakan invoice_date.
    tx["activity_date"] = tx["payment_date"].fillna(tx["invoice_date"])

    tx = tx.dropna(
        subset=["customer_id", "activity_date", "total_amount"]
    )

    tx = tx[
        (tx["total_amount"] > 0)
        & (tx["activity_date"] <= pd.Timestamp(timezone.localdate()))
    ].copy()

    if tx.empty:
        raise ValueError("Tidak ditemukan transaksi Paid yang valid.")

    # Tanggal analisis menggunakan tanggal lokal server.
    reference_date = pd.Timestamp(timezone.localdate())

    # Hitung RFM per pelanggan.
    rfm = tx.groupby("customer_id").agg(
        last_transaction=("activity_date", "max"),
        frequency=("invoice_id", "nunique"),
        monetary=("total_amount", "sum"),
    ).reset_index()

    rfm["recency_days"] = (
        reference_date - rfm["last_transaction"].dt.normalize()
    ).dt.days

    # Skor hanya dihitung untuk pelanggan yang memiliki transaksi.
    rfm = _calculate_rfm_scores(rfm)

    # Gabungkan dengan seluruh data pelanggan.
    result = customers.merge(
        rfm,
        on="customer_id",
        how="left",
    )

    # Pelanggan tanpa transaksi.
    no_transaction = result["frequency"].isna()

    result.loc[no_transaction, "frequency"] = 0
    result.loc[no_transaction, "monetary"] = 0
    result.loc[no_transaction, "segment"] = "No Transaction"
    result.loc[no_transaction, "rfm_score"] = None

    # Konversi nilai numerik agar hasil JSON konsisten.
    result["frequency"] = result["frequency"].astype(int)
    result["monetary"] = result["monetary"].round(2)

    result["recency_days"] = result["recency_days"].astype("Int64")
    result["r_score"] = result["r_score"].astype("Int64")
    result["f_score"] = result["f_score"].astype("Int64")
    result["m_score"] = result["m_score"].astype("Int64")

    result["last_transaction"] = (
        pd.to_datetime(result["last_transaction"], errors="coerce")
        .dt.strftime("%Y-%m-%d")
    )

    # Ringkasan segmen.
    segment_summary = (
        result.groupby("segment", dropna=False)
        .agg(
            customer_count=("customer_id", "count"),
            total_monetary=("monetary", "sum"),
            average_monetary=("monetary", "mean"),
        )
        .reset_index()
    )

    total_customers = len(result)

    segment_summary["percentage"] = (
        segment_summary["customer_count"]
        / total_customers
        * 100
    ).round(2)

    segment_summary["total_monetary"] = (
        segment_summary["total_monetary"].round(2)
    )

    segment_summary["average_monetary"] = (
        segment_summary["average_monetary"].round(2)
    )

    # Informasi sumber data.
    data_labels = sorted(
        set(customers["data_label"].dropna().astype(str))
        | set(transactions["data_label"].dropna().astype(str))
    )

    customer_items = result.replace(
        {float("nan"): None}
    ).to_dict(orient="records")

    summary_items = segment_summary.to_dict(orient="records")

    return {
        "success": True,
        "method": "RFM",
        "reference_date": reference_date.strftime("%Y-%m-%d"),
        "data_info": {
            "total_customers": total_customers,
            "customers_with_transactions": int(
                (result["frequency"] > 0).sum()
            ),
            "customers_without_transactions": int(
                no_transaction.sum()
            ),
            "total_transactions": int(tx["invoice_id"].nunique()),
            "total_monetary": round(float(tx["total_amount"].sum()), 2),
            "data_labels": data_labels,
            "is_synthetic": any(
                "synthetic" in label.lower()
                or "demo" in label.lower()
                for label in data_labels
            ),
        },
        "segment_summary": {
            "items": summary_items,
        },
        "customers": {
            "items": customer_items,
        },
    }
