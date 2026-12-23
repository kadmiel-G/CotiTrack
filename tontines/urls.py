from django.urls import path

from . import views

urlpatterns = [
    path("tableau-de-bord/", views.dashboard, name="dashboard"),
    path("entreprise/", views.business, name="business"),
    path("notifications/", views.notification_list, name="notifications"),
    path("tontines/", views.tontine_list, name="tontine_list"),
    path("tontines/nouvelle/", views.tontine_create, name="tontine_create"),
    path("tontines/rejoindre/", views.tontine_join, name="tontine_join"),
    path("tontines/<int:pk>/", views.tontine_detail, name="tontine_detail"),
    path("tontines/<int:pk>/modifier/", views.tontine_edit, name="tontine_edit"),
    path("tontines/<int:pk>/lancer/", views.tontine_activate, name="tontine_activate"),
    path("tontines/<int:pk>/suspendre/", views.tontine_suspend, name="tontine_suspend"),
    path("tontines/<int:pk>/archiver/", views.tontine_archive, name="tontine_archive"),
    path("tontines/<int:pk>/journal/", views.tontine_audit, name="tontine_audit"),
    path("tontines/<int:pk>/projet/", views.goal_update, name="goal_update"),
    path("tontines/<int:pk>/membres/ajouter/", views.member_add, name="member_add"),
    path("tontines/<int:pk>/membres/sans-compte/", views.guest_add, name="guest_add"),
    path("tontines/<int:pk>/membres/<int:participation_pk>/retirer/", views.member_remove, name="member_remove"),
    path("tontines/<int:pk>/membres/<int:participation_pk>/remplacer/", views.member_replace, name="member_replace"),
    path("tontines/<int:pk>/membres/<int:participation_pk>/role/", views.member_role, name="member_role"),
    path("tontines/<int:pk>/membres/<int:participation_pk>/deplacer/", views.member_move, name="member_move"),
    path("tontines/<int:pk>/ordre/tirage/", views.order_shuffle, name="order_shuffle"),
    path("tours/<int:pk>/", views.round_detail, name="round_detail"),
    path("tours/<int:pk>/partager/", views.round_share, name="round_share"),
    path("tours/<int:pk>/cloturer/", views.round_close, name="round_close"),
    path("tours/<int:pk>/recu/", views.round_receive, name="round_receive"),
    path("tours/<int:pk>/cotisations/ajouter/", views.contribution_add, name="contribution_add"),
    path("cotisations/<int:pk>/confirmer/", views.contribution_confirm, name="contribution_confirm"),
    path("cotisations/<int:pk>/annuler/", views.contribution_cancel, name="contribution_cancel"),
    path("cotisations/<int:pk>/rejeter/", views.contribution_reject, name="contribution_reject"),
]
