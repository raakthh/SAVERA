
"""
SAVERA Analytics - Revenue Forecasting API
"""

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from analytics.services.data_sources import get_revenue_data

from analytics.services.demand_forecast import forecast_demand

from analytics.services.response_adapters import (
    adapt_demand_response,
    adapt_revenue_response,
    adapt_segment_response,
)

from analytics.services.operations_analytics import (
    get_operations_analytics,
)

from analytics.services.model_performance import (
    get_model_performance,
)
from analytics.services.customer_segmentation import (
    get_customer_segmentation,
)

class RevenueForecastView(APIView):
    """
    GET /api/v1/analytics/revenue/
    GET /api/v1/analytics/revenue/?horizon=4

    Menghasilkan aktual dan forecast pendapatan mingguan
    serta bulanan sesuai kontrak respons frontend.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Validasi horizon hanya jika parameter dikirim.
        horizon_param = request.query_params.get("horizon")
        horizon = None

        if horizon_param is not None:
            try:
                horizon = int(horizon_param)
            except (TypeError, ValueError):
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Parameter horizon harus berupa bilangan bulat."
                        ),
                    },
                    status=400,
                )

            if horizon < 1 or horizon > 14:
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Horizon harus berada antara 1 sampai 14 minggu."
                        ),
                    },
                    status=400,
                )

        try:
            # Ambil data invoice dari Supabase.
            raw_revenue = get_revenue_data()

            if raw_revenue.empty:
                return Response(
                    {
                        "success": False,
                        "message": "Data invoice belum tersedia.",
                    },
                    status=404,
                )

            # Gabungkan data aktual dan hasil modeling.
            result = adapt_revenue_response(raw_revenue)

            # Potong forecast mingguan hanya jika diminta eksplisit.
            if horizon is not None:
                result["weekly"]["forecast"] = (
                    result["weekly"]["forecast"][:horizon]
                )

            # Informasi sumber data.
            data_labels = (
                sorted(
                    raw_revenue["data_label"]
                    .dropna()
                    .astype(str)
                    .unique()
                    .tolist()
                )
                if "data_label" in raw_revenue.columns
                else []
            )

            is_synthetic = any(
                "SYNTHETIC" in label.upper()
                or "DEMO" in label.upper()
                for label in data_labels
            )

            result["success"] = True
            result["data_info"] = {
                "invoice_count": len(raw_revenue),
                "data_labels": data_labels,
                "is_synthetic": is_synthetic,
            }

            if horizon is not None:
                result["requested_horizon"] = horizon

            return Response(result, status=200)

        except FileNotFoundError as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=503,
            )

        except ValueError as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=422,
            )

class DemandForecastView(APIView):
    """
    GET /api/v1/analytics/demand/?horizon=3

    Menghasilkan forecast kebutuhan sparepart bulanan
    sesuai kontrak respons frontend.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        # 1. Validasi parameter horizon.
        horizon_param = request.query_params.get(
            "horizon",
            "3",
        )

        try:
            horizon = int(horizon_param)
        except (TypeError, ValueError):
            return Response(
                {
                    "success": False,
                    "message": "Parameter horizon harus berupa bilangan bulat.",
                },
                status=400,
            )

        if not 1 <= horizon <= 12:
            return Response(
                {
                    "success": False,
                    "message": "Parameter horizon harus antara 1 dan 12 bulan.",
                },
                status=400,
            )

        # 2. Jalankan model Demand Forecast.
        try:
            service_result = forecast_demand(
                horizon=horizon,
            )

            # 3. Sesuaikan hasil model dengan kontrak frontend.
            response_data = adapt_demand_response(
                service_result,
            )

            return Response(
                response_data,
                status=200,
            )

        except ValueError as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=422,
            )

        except Exception:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Terjadi kesalahan internal saat "
                        "memproses Demand Forecast."
                    ),
                },
                status=500,
            )



class CustomerSegmentationView(APIView):
    """
    GET /api/v1/analytics/segments/

    Menghasilkan segmentasi pelanggan menggunakan metode RFM.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            service_result = get_customer_segmentation()
            response_data = adapt_segment_response(service_result)

            return Response(
                response_data,
                status=200,
            )

        except ValueError as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=422,
            )

        except Exception:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Terjadi kesalahan internal saat "
                        "memproses Customer Segmentation."
                    ),
                },
                status=500,
            )



class OperationsAnalyticsView(APIView):
    """
    GET /api/v1/analytics/ops/

    Menghasilkan ringkasan Operations Analytics:
    repair, inventory, dan procurement.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            response_data = get_operations_analytics()

            return Response(
                response_data,
                status=200,
            )

        except ValueError as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=422,
            )

        except Exception:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Terjadi kesalahan internal saat "
                        "memproses Operations Analytics."
                    ),
                },
                status=500,
            )


class ModelPerformanceView(APIView):
    """
    GET /api/v1/analytics/model-performance/

    Menampilkan evaluasi performa model SAVERA.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            result = get_model_performance()

            return Response(
                result,
                status=200,
            )

        except (ValueError, KeyError, OSError) as error:
            return Response(
                {
                    "success": False,
                    "message": str(error),
                },
                status=422,
            )

        except Exception as error:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Terjadi kesalahan saat mengambil "
                        "informasi performa model."
                    ),
                    "detail": str(error),
                },
                status=500,
            )


