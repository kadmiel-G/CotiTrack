from django.urls import path

from . import views

urlpatterns = [
    path("", views.my_subscription, name="subscription"),
    path("formules/", views.plans, name="plans"),
    path("choisir/<slug:code>/", views.choose, name="plan_choose"),
    path("arreter/", views.stop_renewal, name="subscription_stop"),
    path("reprendre/", views.resume_renewal, name="subscription_resume"),
    path("changement/annuler/", views.cancel_change, name="subscription_cancel_change"),
    path("justificatifs/<str:number>/", views.invoice, name="invoice"),
    path("administration/", views.staff_dashboard, name="billing_admin"),
    path("administration/<int:pk>/suspendre/", views.staff_suspend, name="billing_suspend"),
    path("administration/<int:pk>/reactiver/", views.staff_unsuspend, name="billing_unsuspend"),
]
