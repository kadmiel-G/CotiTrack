from django.contrib.auth import views as auth_views
from django.urls import path

from allauth.socialaccount.providers.apple import views as apple
from allauth.socialaccount.providers.google import views as google

from . import social_views, views

urlpatterns = [
    path("", views.home, name="home"),
    path("inscription/", views.signup, name="signup"),
    path("connexion/", views.LoginView.as_view(), name="login"),
    # Google et Apple. Les adresses « retour » sont déclarées chez eux : ne pas les changer.
    # Les noms *_login, *_callback et socialaccount_* sont imposés par django-allauth.
    path("connexion/google/", google.oauth2_login, name="google_login"),
    path("connexion/google/retour/", google.oauth2_callback, name="google_callback"),
    path("connexion/apple/", apple.oauth2_login, name="apple_login"),
    path("connexion/apple/retour/", apple.oauth2_callback, name="apple_callback"),
    path("connexion/apple/fin/", apple.oauth2_finish_login, name="apple_finish_callback"),
    path("connexion/annulee/", social_views.cancelled, name="socialaccount_login_cancelled"),
    path("connexion/relier/", social_views.link_account, name="social_link"),
    path("inscription/nom/", social_views.choose_name, name="social_name"),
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
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
]
