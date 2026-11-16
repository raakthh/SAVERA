
from django.urls import path

from analytics.views import (
    RevenueForecastView,
    DemandForecastView,
    CustomerSegmentationView,
    OperationsAnalyticsView,
    ModelPerformanceView,
)

app_name = "analytics"

urlpatterns = [
    path(
        "revenue/",
        RevenueForecastView.as_view(),
        name="revenue-forecast",
    ),
    path(
        "demand/",
        DemandForecastView.as_view(),
        name="demand-forecast",
    ),
    path(
        "segments/",
        CustomerSegmentationView.as_view(),
        name="customer-segmentation",
    ),
    path(
    "ops/",
    OperationsAnalyticsView.as_view(),
    name="operations-analytics",
    ),
    path(
    "model-performance/",
    ModelPerformanceView.as_view(),
    name="model-performance",
    ),
]
