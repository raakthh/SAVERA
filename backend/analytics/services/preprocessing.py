
"""
SAVERA Analytics - Data Preprocessing

Fungsi pembersihan dan transformasi data sebelum digunakan
oleh model forecasting dan customer segmentation.
"""

from datetime import date

import pandas as pd


# =========================================================
# REVENUE
# =========================================================

def preprocess_revenue(df):
    """
    Membersihkan data invoice untuk Revenue Forecasting.

    Invoice Paid dan Unpaid tetap dipertahankan.
    Target forecasting adalah nilai invoice (total_amount).
    """
    data = df.copy()

    data["invoice_date"] = pd.to_datetime(
        data["invoice_date"],
        errors="coerce",
    )

    data["total_amount"] = pd.to_numeric(
        data["total_amount"],
        errors="coerce",
    )

    data = data.dropna(
        subset=["invoice_date", "total_amount"]
    )

    data = data[data["total_amount"] > 0]

    data["payment_status"] = (
        data["payment_status"]
        .astype("string")
        .str.strip()
        .str.title()
    )

    data = data.sort_values("invoice_date").reset_index(drop=True)

    return data


def aggregate_revenue(df, frequency="W"):
    """
    Mengagregasikan nilai invoice berdasarkan periode.

    frequency:
        W = mingguan (periode berakhir hari Minggu)
        M = bulanan

    Output:
        period
        revenue
        invoice_count
        paid_invoice_count
        unpaid_invoice_count
    """
    if frequency not in {"W", "M"}:
        raise ValueError(
            "frequency harus 'W' (mingguan) atau 'M' (bulanan)."
        )

    data = preprocess_revenue(df)

    if data.empty:
        return pd.DataFrame(
            columns=[
                "period",
                "revenue",
                "invoice_count",
                "paid_invoice_count",
                "unpaid_invoice_count",
            ]
        )

    if frequency == "W":
        data["period"] = (
            data["invoice_date"]
            .dt.to_period("W-SUN")
            .dt.start_time
        )
    else:
        data["period"] = (
            data["invoice_date"]
            .dt.to_period("M")
            .dt.start_time
        )

    result = (
        data.groupby("period")
        .agg(
            revenue=("total_amount", "sum"),
            invoice_count=("invoice_id", "nunique"),
            paid_invoice_count=(
                "payment_status",
                lambda x: (x == "Paid").sum(),
            ),
            unpaid_invoice_count=(
                "payment_status",
                lambda x: (x == "Unpaid").sum(),
            ),
        )
        .reset_index()
        .sort_values("period")
        .reset_index(drop=True)
    )

    return result


# =========================================================
# SPAREPART DEMAND
# =========================================================

def preprocess_demand(df):
    """
    Membersihkan riwayat permintaan sparepart.

    Pengelompokan tetap menggunakan part_id.
    Data dengan part_id kosong tidak digunakan.
    """
    data = df.copy()

    data["period"] = (
        data["period"]
        .astype("string")
        .str.strip()
    )

    data["period"] = pd.to_datetime(
        data["period"],
        format="%Y-%m",
        errors="coerce",
    )

    numeric_columns = [
        "quantity_demanded",
        "quantity_used",
        "average_repair_orders",
        "stockout_days",
    ]

    for column in numeric_columns:
        data[column] = pd.to_numeric(
            data[column],
            errors="coerce",
        )

    data = data.dropna(
        subset=["period", "part_id", "quantity_demanded"]
    )

    # Data negatif tidak valid untuk jumlah permintaan/pemakaian.
    data = data[
        (data["quantity_demanded"] >= 0)
        & (data["quantity_used"].isna()
           | (data["quantity_used"] >= 0))
        & (data["stockout_days"].isna()
           | (data["stockout_days"] >= 0))
    ]

    data["part_id"] = data["part_id"].astype("string").str.strip()

    data = data[data["part_id"] != ""]

    return data.sort_values(
        ["period", "part_id"]
    ).reset_index(drop=True)



def aggregate_demand_monthly(df):
    """
    Mengagregasikan demand per bulan dan part_id.

    Dapat menerima data mentah maupun data yang sudah
    melalui preprocess_demand().
    """

    if df is None or df.empty:
        return pd.DataFrame(
            columns=[
                "period",
                "part_id",
                "part_name",
                "brand",
                "model",
                "vehicle_part",
                "quantity_demanded",
                "quantity_used",
                "average_repair_orders",
                "stockout_days",
            ]
        )

    data = df.copy()

    # Hindari preprocessing berulang jika data sudah bersih.
    required_columns = {
        "period",
        "part_id",
        "quantity_demanded",
        "quantity_used",
        "average_repair_orders",
        "stockout_days",
    }

    if not required_columns.issubset(data.columns):
        raise ValueError("Kolom demand history tidak lengkap.")

    if not pd.api.types.is_datetime64_any_dtype(data["period"]):
        data = preprocess_demand(data)

    if data.empty:
        return pd.DataFrame(
            columns=[
                "period",
                "part_id",
                "part_name",
                "brand",
                "model",
                "vehicle_part",
                "quantity_demanded",
                "quantity_used",
                "average_repair_orders",
                "stockout_days",
            ]
        )

    result = (
        data.groupby(
            ["period", "part_id"],
            as_index=False,
        )
        .agg(
            part_name=("part_name", "first"),
            brand=("brand", "first"),
            model=("model", "first"),
            vehicle_part=("vehicle_part", "first"),
            quantity_demanded=("quantity_demanded", "sum"),
            quantity_used=("quantity_used", "sum"),
            average_repair_orders=("average_repair_orders", "mean"),
            stockout_days=("stockout_days", "sum"),
        )
        .sort_values(["period", "part_id"])
        .reset_index(drop=True)
    )

    return result


# =========================================================
# CUSTOMER SEGMENTATION - RFM
# =========================================================

def preprocess_customer_transactions(df):
    """
    Membersihkan transaksi Paid untuk perhitungan RFM.
    """
    data = df.copy()

    data["payment_date"] = pd.to_datetime(
        data["payment_date"],
        errors="coerce",
    )

    data["total_amount"] = pd.to_numeric(
        data["total_amount"],
        errors="coerce",
    )

    data = data.dropna(
        subset=[
            "invoice_id",
            "customer_id",
            "payment_date",
            "total_amount",
        ]
    )

    data = data[data["total_amount"] > 0]

    data = data[
        data["payment_status"]
        .astype("string")
        .str.strip()
        .str.casefold()
        == "paid"
    ]

    return data.reset_index(drop=True)


def build_rfm(
    transactions,
    customers=None,
    as_of_date=None,
):
    """
    Membentuk fitur Recency, Frequency, Monetary.

    Recency:
        Jumlah hari sejak pembayaran terakhir.

    Frequency:
        Jumlah invoice Paid yang berbeda.

    Monetary:
        Total nilai invoice Paid.

    as_of_date:
        Tanggal acuan perhitungan Recency.
        Jika tidak diberikan, menggunakan tanggal hari ini.
    """
    data = preprocess_customer_transactions(transactions)

    columns = [
        "customer_id",
        "recency",
        "frequency",
        "monetary",
        "last_payment_date",
    ]

    if data.empty:
        return pd.DataFrame(columns=columns)

    if as_of_date is None:
        reference_date = pd.Timestamp(date.today())
    else:
        reference_date = pd.Timestamp(as_of_date)

    reference_date = reference_date.normalize()

    if reference_date.tz is not None:
        reference_date = reference_date.tz_localize(None)

    # Pastikan tanggal transaksi sebanding dengan tanggal acuan.
    if data["payment_date"].dt.tz is not None:
        data["payment_date"] = (
            data["payment_date"].dt.tz_localize(None)
        )

    data["payment_date"] = data["payment_date"].dt.normalize()

    result = (
        data.groupby("customer_id")
        .agg(
            last_payment_date=("payment_date", "max"),
            frequency=("invoice_id", "nunique"),
            monetary=("total_amount", "sum"),
        )
        .reset_index()
    )

    result["recency"] = (
        reference_date - result["last_payment_date"]
    ).dt.days

    if customers is not None and not customers.empty:
        customer_info = customers[
            ["customer_id", "customer_name", "city", "customer_type"]
        ].drop_duplicates("customer_id")

        result = result.merge(
            customer_info,
            on="customer_id",
            how="left",
        )

    result = result.sort_values(
        "customer_id"
    ).reset_index(drop=True)

    return result
