from django.db import connection

def run_query(title, sql):
    print("\n" + "=" * 65)
    print(title)
    print("=" * 65)

    with connection.cursor() as cursor:
        cursor.execute(sql)
        for row in cursor.fetchall():
            print(row)

# 1. Pemeriksaan duplikasi ID
run_query(
    "DUPLIKASI ID",
    """
    SELECT 'invoices.invoice_id', COUNT(*) - COUNT(DISTINCT invoice_id)
    FROM invoices
    UNION ALL
    SELECT 'repair_orders.repair_order_id',
           COUNT(*) - COUNT(DISTINCT repair_order_id)
    FROM repair_orders
    UNION ALL
    SELECT 'customer_master.customer_id',
           COUNT(*) - COUNT(DISTINCT customer_id)
    FROM customer_master
    """
)

# 2. Pemeriksaan nilai invoice
run_query(
    "KUALITAS NOMINAL INVOICE",
    """
    SELECT
        payment_status,
        COUNT(*),
        COUNT(*) FILTER (WHERE total_amount IS NULL),
        COUNT(*) FILTER (WHERE total_amount <= 0),
        MIN(total_amount),
        MAX(total_amount),
        ROUND(AVG(total_amount), 2)
    FROM invoices
    GROUP BY payment_status
    """
)

# 3. Pemeriksaan urutan tanggal invoice
run_query(
    "KONSISTENSI TANGGAL INVOICE",
    """
    SELECT
        COUNT(*) FILTER (
            WHERE payment_date < invoice_date
        ) AS payment_before_invoice,
        COUNT(*) FILTER (
            WHERE payment_date IS NULL
        ) AS missing_payment_date,
        COUNT(*) FILTER (
            WHERE payment_status = 'Paid'
              AND payment_date IS NULL
        ) AS paid_without_payment_date
    FROM invoices
    """
)

# 4. Pemeriksaan tanggal repair order
run_query(
    "KONSISTENSI TANGGAL REPAIR ORDER",
    """
    SELECT
        COUNT(*) FILTER (
            WHERE completed_date < created_date
        ) AS completed_before_created,
        COUNT(*) FILTER (
            WHERE status = 'Completed'
              AND completed_date IS NULL
        ) AS completed_without_date,
        COUNT(*) FILTER (
            WHERE status = 'Cancelled'
              AND completed_date IS NOT NULL
        ) AS cancelled_with_completion_date
    FROM repair_orders
    """
)

# 5. Pemeriksaan part_id kosong dan kecocokan nama
run_query(
    "PEMETAAN REPAIR ORDER TANPA PART ID",
    """
    SELECT
        COUNT(*) AS missing_part_id,
        COUNT(*) FILTER (
            WHERE EXISTS (
                SELECT 1
                FROM sparepart_master s
                WHERE LOWER(TRIM(s.part_name))
                    = LOWER(TRIM(r.part_name))
            )
        ) AS matching_part_name
    FROM repair_orders r
    WHERE r.part_id IS NULL OR TRIM(r.part_id) = ''
    """
)

# 6. Distribusi data demand berdasarkan periode
run_query(
    "RENTANG DEMAND HISTORY",
    """
    SELECT
        MIN(period),
        MAX(period),
        COUNT(DISTINCT period),
        COUNT(DISTINCT part_id),
        COUNT(*) FILTER (WHERE quantity_demanded < 0),
        COUNT(*) FILTER (WHERE quantity_used < 0)
    FROM vehicle_demand_history
    """
)

# 7. Pemeriksaan nilai demand duplikat per part dan periode
run_query(
    "DUPLIKASI PERIODE DAN PART",
    """
    SELECT COUNT(*)
    FROM (
        SELECT period, part_id
        FROM vehicle_demand_history
        WHERE part_id IS NOT NULL
        GROUP BY period, part_id
        HAVING COUNT(*) > 1
    ) duplicates
    """
)

