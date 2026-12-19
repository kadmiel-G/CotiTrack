from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Administration CotiTrack"
admin.site.site_title = "CotiTrack"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("tontines.urls")),
    path("abonnement/", include("billing.urls")),
]
