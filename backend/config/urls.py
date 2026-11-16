from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),

    # Analytics API
    path(
        "api/v1/analytics/",
        include("analytics.urls"),
    ),

    # Existing Core API
    path("api/v1/", include("core.urls")),
    path("api/", include("core.urls")),
]