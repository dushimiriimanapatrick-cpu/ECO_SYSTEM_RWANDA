from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("profile/", views.profile, name="profile"),
    path("password/", views.PasswordChangeView.as_view(), name="password_change"),
    path("iot/", views.iot_monitor, name="iot"),
    path("simulator/", views.simulator, name="simulator"),
    path("map/", views.map_view, name="map"),
    path("analytics/", views.analytics, name="analytics"),
    path("reports/", views.reports_view, name="reports"),
    path("bins/<int:pk>/", views.bin_detail, name="bin_detail"),
    path("requests/<int:pk>/", views.request_detail, name="request_detail"),
    path("manage/<slug:slug>/", views.resource, name="resource"),
    path("manage/<slug:slug>/pdf/", views.resource_pdf, name="resource_pdf"),
]
