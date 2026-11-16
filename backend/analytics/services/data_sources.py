
"""
SAVERA Analytics - Data Sources

Mengambil data dari tabel Supabase melalui koneksi database Django.
Semua query bersifat read-only dan menggunakan nama tabel/kolom tetap.
"""

import pandas as pd
from django.db import connection


def _read_dataframe(query, params=None):
    """
    Menjalankan SELECT dan mengembalikan hasilnya sebagai pandas DataFrame.
    Tidak menggunakan pandas.read_sql_query agar tetap memakai
    koneksi database yang dikelola Django.
    """
    with connection.cursor() as cursor:
        cursor.execute(query, params or [])

        columns = [column[0] for column in cursor.description]
        rows = cursor.fetchall()

    return pd.DataFrame.from_records(rows, columns=columns)


def get_revenue_data():
    """
    Mengambil data invoice untuk Revenue Forecasting.

    Target utama:
        total_amount berdasarkan invoice_date.

    Invoice Paid dan Unpaid tetap disertakan karena targetnya
    adalah nilai invoice, bukan uang yang sudah diterima.
    """
    query = """
        SELECT
            invoice_id,
            invoice_date,
            total_amount,
            payment_status,
            payment_date,
            customer_id,
            repair_order_id,
            data_label
        FROM invoices
        WHERE invoice_date IS NOT NULL
          AND total_amount IS NOT NULL
        ORDER BY invoice_date ASC
    """

    return _read_dataframe(query)


def get_demand_history():
    """
    Mengambil riwayat permintaan sparepart bulanan.
    Sumber utama Demand Forecasting adalah vehicle_demand_history.
    """
    query = """
        SELECT
            demand_id,
            period,
            part_id,
            part_name,
            brand,
            model,
            vehicle_part,
            quantity_demanded,
            quantity_used,
            average_repair_orders,
            stockout_days,
            data_label
        FROM vehicle_demand_history
        WHERE period IS NOT NULL
          AND part_id IS NOT NULL
        ORDER BY period ASC, part_id ASC
    """

    return _read_dataframe(query)


def get_customer_data():
    """
    Mengambil profil pelanggan untuk Customer Segmentation.
    """
    query = """
        SELECT
            customer_id,
            customer_name,
            phone,
            email,
            city,
            customer_type,
            registration_date,
            status,
            data_label
        FROM customer_master
        WHERE customer_id IS NOT NULL
    """

    return _read_dataframe(query)


def get_customer_transactions():
    """
    Mengambil transaksi Paid untuk perhitungan RFM.

    Recency   : berdasarkan payment_date terakhir.
    Frequency : jumlah invoice Paid.
    Monetary  : total_amount dari invoice Paid.
    """
    query = """
        SELECT
            invoice_id,
            customer_id,
            invoice_date,
            payment_date,
            total_amount,
            payment_status,
            data_label
        FROM invoices
        WHERE payment_status = %s
          AND payment_date IS NOT NULL
          AND customer_id IS NOT NULL
          AND total_amount IS NOT NULL
        ORDER BY payment_date ASC
    """

    return _read_dataframe(query, ["Paid"])


def get_repair_orders_data():
    """
    Mengambil data perintah perbaikan untuk Operations Summary.
    """
    query = """
        SELECT
            repair_order_id,
            brand,
            model,
            year,
            vehicle_part,
            part_name,
            damage_type,
            severity,
            damage_percentage,
            repair_action,
            quantity_required,
            estimated_repair_cost,
            estimated_repair_days,
            priority,
            status,
            created_date,
            scheduled_date,
            completed_date,
            service_request_id,
            part_id,
            vehicle_id,
            data_label
        FROM repair_orders
        WHERE repair_order_id IS NOT NULL
        ORDER BY created_date ASC
    """

    return _read_dataframe(query)


def get_inventory_data():
    """
    Mengambil kondisi stok sparepart saat ini.
    """
    query = """
        SELECT
            inventory_id,
            part_id,
            part_name,
            brand,
            model,
            vehicle_part,
            current_stock,
            reorder_point,
            safety_stock,
            max_stock,
            unit,
            unit_cost,
            lead_time_days,
            location,
            last_updated,
            data_label
        FROM inventory
        WHERE inventory_id IS NOT NULL
    """

    return _read_dataframe(query)


def get_purchase_orders_data():
    """
    Mengambil data Purchase Order untuk analisis pengadaan.
    """
    query = """
        SELECT
            po_id,
            po_date,
            part_id,
            part_name,
            supplier_id,
            quantity,
            unit,
            unit_cost,
            total_cost,
            expected_date,
            received_date,
            received_quantity,
            status,
            po_type,
            reference_repair_order,
            data_label
        FROM purchase_orders
        WHERE po_id IS NOT NULL
        ORDER BY po_date ASC
    """

    return _read_dataframe(query)


def get_external_factors_data():
    """
    Mengambil fitur kalender eksternal.
    """
    query = """
        SELECT
            week_start,
            is_lebaran_week,
            weeks_to_lebaran,
            is_pre_lebaran,
            is_post_lebaran,
            is_year_end,
            is_rainy_season,
            is_school_holiday,
            is_payday_week,
            working_days,
            data_label
        FROM external_factors
        WHERE week_start IS NOT NULL
        ORDER BY week_start ASC
    """

    return _read_dataframe(query)
