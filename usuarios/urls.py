from django.urls import path
from . import views

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("post-login/", views.post_login_redirect, name="post_login_redirect"),
    path("logout/", views.logout_view, name="logout"),
    path("acceso-denegado/", views.acceso_denegado, name="acceso_denegado"),
]
