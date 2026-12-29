from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from .models import UserProfile, TierConfig, Subscription


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name = "Perfil / Créditos"
    fields = ("jari", "credits", "creditos_infinitos", "is_pro", "tier", "clerk_id")


admin.site.unregister(User)


def _logar_ajuste_credito(obj, anterior):
    """Registra no extrato um ajuste manual de créditos feito pelo admin."""
    if anterior is None or obj.credits == anterior:
        return
    from core.models import MovimentoCredito
    from core.services.creditos import registrar_movimento

    registrar_movimento(
        obj.user_id,
        obj.credits - anterior,
        MovimentoCredito.MOTIVO_AJUSTE,
        "Ajuste manual (admin)",
    )


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [UserProfileInline]

    def save_formset(self, request, form, formset, change):
        # Edição de créditos pelo inline de perfil na página do usuário.
        if getattr(formset, "model", None) is UserProfile:
            instances = formset.save(commit=False)
            for obj in instances:
                anterior = (
                    UserProfile.objects.filter(pk=obj.pk)
                    .values_list("credits", flat=True)
                    .first()
                    if obj.pk
                    else None
                )
                obj.save()
                _logar_ajuste_credito(obj, anterior)
            for obj in formset.deleted_objects:
                obj.delete()
            formset.save_m2m()
        else:
            super().save_formset(request, form, formset, change)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "clerk_id", "is_pro", "credits", "creditos_infinitos", "tier", "subscription_status")
    list_filter = ("is_pro", "creditos_infinitos", "subscription_status", "tier")
    search_fields = ("user__username", "user__email", "clerk_id")
    list_editable = ("is_pro", "credits", "creditos_infinitos", "tier")

    def save_model(self, request, obj, form, change):
        # Edição de créditos pela lista (list_editable) ou pelo formulário.
        anterior = (
            UserProfile.objects.filter(pk=obj.pk)
            .values_list("credits", flat=True)
            .first()
            if change and obj.pk
            else None
        )
        super().save_model(request, obj, form, change)
        _logar_ajuste_credito(obj, anterior)


@admin.register(TierConfig)
class TierConfigAdmin(admin.ModelAdmin):
    list_display = ("tier_padrao",)

    def has_add_permission(self, request):
        return not TierConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "plano", "creditos_base", "creditos_bonus", "data_inicio", "data_expiracao", "is_active")
    list_filter = ("plano", "is_active")
    search_fields = ("user__username", "user__email")
