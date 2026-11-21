from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("management-dashboard/", admin.site.urls),
    path("", include("classroom.urls")),
]
