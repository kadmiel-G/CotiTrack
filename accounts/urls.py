from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("decouvrir/", views.discover, name="discover"),
    path("inscription/", views.signup, name="signup"),
    path("connexion/", views.LoginView.as_view(), name="login"),
    path("mot-de-passe-oublie/", views.PasswordResetView.as_view(), name="password_reset"),
    path("mot-de-passe-oublie/code/", views.recover, name="recover"),
    path("compte/code-de-secours/", views.recovery_code, name="recovery_code"),
    path("mot-de-passe-oublie/envoye/", views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path(
        "reinitialiser/<uidb64>/<token>/",
        views.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("reinitialiser/termine/", views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("profil/", views.profile, name="profile"),
    path("parametres/", views.account_settings, name="settings"),
    path("aide/", views.help_page, name="help"),
    path("portrait/", views.portrait, name="portrait"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
]
