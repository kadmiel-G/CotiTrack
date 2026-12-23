from django.contrib import admin, messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("Rôle CotiTrack", {"fields": ("role",)}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Rôle CotiTrack", {"fields": ("email", "role")}),
    )
    list_display = ("username", "email", "role", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_active")
    actions = ["password_link"]

    @admin.action(description="Créer un lien « nouveau mot de passe » (1 personne)")
    def password_link(self, request, queryset):
        """Pour quelqu'un sans e-mail ni code de secours, une fois son identité vérifiée."""
        user = queryset.first() if queryset.count() == 1 else None
        if not request.user.is_superuser:
            self.message_user(request, "Réservé au super-administrateur.", messages.ERROR)
        elif user is None:
            self.message_user(request, "Choisis une seule personne.", messages.ERROR)
        elif user.is_staff or user.is_superuser or not user.has_usable_password():
            self.message_user(request, "Impossible pour ce compte.", messages.ERROR)
        else:
            link = request.build_absolute_uri(reverse("password_reset_confirm", args=[
                urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user),
            ]))
            LogEntry.objects.log_actions(
                request.user.pk, [user], CHANGE, change_message="Lien « nouveau mot de passe » créé."
            )
            self.message_user(
                request,
                f"Vérifie d'abord que tu parles bien à {user.display_name}, puis envoie ce lien, "
                f"valable 3 jours et une seule fois : {link}",
                messages.WARNING,
            )
