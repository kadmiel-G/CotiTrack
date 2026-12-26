from django.contrib.auth.password_validation import UserAttributeSimilarityValidator


class NotLikeMyName(UserAttributeSimilarityValidator):
    """La règle de Django, dite avec les mots de nos écrans.

    static/js/signup.js applique le même calcul pendant la saisie.
    """

    def get_error_message(self):
        return "Ce mot de passe ressemble trop à ton nom ou à ton e-mail. Essaie plutôt trois mots sans rapport avec toi."
