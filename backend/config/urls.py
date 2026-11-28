from django.contrib import admin
from django.urls import include, path

handler403 = "app.views.error_403"
handler404 = "app.views.error_404"
handler500 = "app.views.error_500"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("app.urls")),
]
