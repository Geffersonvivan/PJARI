from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver


TIER_CHOICES = [
    ("flash", "Flash (Econômico)"),
    ("pro", "Pro (Avançado)"),
    ("max", "Máximo (Todas as fases)"),
]


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    clerk_id = models.CharField(max_length=100, unique=True, null=True, blank=True, db_index=True)

    # Nome completo da JARI, como sai na assinatura do parecer
    jari = models.CharField(max_length=120, blank=True, default="", verbose_name="JARI")

    # Plano e créditos
    is_pro = models.BooleanField(default=False)
    credits = models.IntegerField(default=5, verbose_name="Créditos")
    creditos_infinitos = models.BooleanField(default=False, verbose_name="Créditos infinitos")
    subscription_status = models.CharField(max_length=50, default="inactive")
    subscription_start_at = models.DateTimeField(null=True, blank=True)
    subscription_expires_at = models.DateTimeField(null=True, blank=True)

    # UX
    has_seen_tour = models.BooleanField(default=False)
    # Guia rápido (onboarding): simulação guiada do fluxo, abre no 1º acesso
    guia_visto = models.BooleanField(default=False)
    guia_concluido = models.BooleanField(default=False)
    guia_aviso_oculto = models.BooleanField(default=False)
    forum_last_seen_at = models.DateTimeField(null=True, blank=True)
    can_view_global_stats = models.BooleanField(
        default=False, verbose_name="Ver Painel Global"
    )

    # IA tier override
    tier = models.CharField(
        max_length=20,
        choices=[("", "Usar padrão global")] + TIER_CHOICES,
        default="",
        blank=True,
        verbose_name="Nível de IA",
    )

    # Rastro de depuração da IA (só para contas de teste; carrega dado pessoal)
    rastro_ia = models.BooleanField(
        default=False,
        verbose_name="Rastro da IA",
        help_text="Guarda prompt e resposta de cada chamada de IA dos processos "
                  "deste usuário, por 30 dias. Ligar só em conta de teste.",
    )
    rastro_ia_raciocinio = models.BooleanField(
        default=False,
        verbose_name="Rastro da IA: pedir raciocínio",
        help_text="Além do rastro, pede ao modelo o resumo do raciocínio. Gasta mais "
                  "tokens e tempo e pode mudar o texto gerado. Só vale com o rastro ligado.",
    )

    class Meta:
        verbose_name = "Perfil de Usuário"
        verbose_name_plural = "Perfis de Usuários"

    def __str__(self):
        return f"{self.user.username} — PRO: {self.is_pro}"


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)


class TierConfig(models.Model):
    """Configuração global do nível de IA. Singleton."""

    tier_padrao = models.CharField(
        max_length=20,
        choices=TIER_CHOICES,
        default="flash",
        verbose_name="Nível padrão de IA",
    )

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete("tier_config")

    @classmethod
    def load(cls):
        from django.core.cache import cache
        config = cache.get("tier_config")
        if config is None:
            config, _ = cls.objects.get_or_create(pk=1)
            cache.set("tier_config", config, 3600)
        return config

    class Meta:
        verbose_name = "Nível de IA (Global)"
        verbose_name_plural = "Nível de IA (Global)"

    def __str__(self):
        return f"Nível de IA: {self.get_tier_padrao_display()}"


class Subscription(models.Model):
    PLANO_CHOICES = [
        ("basic", "Básico (mensal)"),
        ("basic_sem", "Básico (semestral)"),
        ("pro", "Profissional (mensal)"),
        ("pro_sem", "Profissional (semestral)"),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="subscriptions")
    plano = models.CharField(max_length=20, choices=PLANO_CHOICES)
    creditos_base = models.IntegerField()
    creditos_bonus = models.IntegerField(default=0)
    data_inicio = models.DateTimeField()
    data_expiracao = models.DateTimeField()
    stripe_session_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    @property
    def creditos_total(self):
        return self.creditos_base + self.creditos_bonus

    class Meta:
        ordering = ["-data_inicio"]
        verbose_name = "Assinatura"
        verbose_name_plural = "Assinaturas"

    def __str__(self):
        return (
            f"{self.user.username} — {self.get_plano_display()} "
            f"({self.data_inicio:%d/%m/%Y} -> {self.data_expiracao:%d/%m/%Y})"
        )


class TermoAceite(models.Model):
    """Registro de aceite dos termos de uso pelo usuário."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="termos_aceitos")
    versao = models.CharField(max_length=20, default="1.0")
    aceito_em = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-aceito_em"]
        verbose_name = "Aceite de Termos"
        verbose_name_plural = "Aceites de Termos"
        unique_together = [("user", "versao")]

    def __str__(self):
        return f"{self.user.username} — v{self.versao} em {self.aceito_em:%d/%m/%Y}"

    @classmethod
    def usuario_aceitou(cls, user, versao="1.0"):
        """Verifica se o usuário aceitou a versão vigente."""
        return cls.objects.filter(user=user, versao=versao).exists()


class Indicacao(models.Model):
    """Programa de indicação.

    Cada indicador tem um código estável. A linha "pendente" (sem indicado) é o
    convite/link do indicador; cada cadastro que converte gera uma linha
    "convertido" própria, com o indicado preenchido. As constraints impedem
    indicar duas vezes o mesmo usuário e conceder créditos duas vezes ao mesmo par.
    """

    STATUS_PENDENTE = "pendente"
    STATUS_CONVERTIDO = "convertido"
    STATUS_CHOICES = [
        (STATUS_PENDENTE, "Pendente"),
        (STATUS_CONVERTIDO, "Convertido"),
    ]

    indicador = models.ForeignKey(User, on_delete=models.CASCADE, related_name="indicacoes_feitas")
    indicado = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="indicacoes_recebidas"
    )
    codigo = models.SlugField(max_length=32, db_index=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDENTE)
    creditos_indicador_concedidos = models.BooleanField(default=False)
    creditos_indicado_concedidos = models.BooleanField(default=False)
    # True depois que o indicador já viu o aviso "você ganhou créditos" desta conversão.
    indicador_avisado = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    converted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Indicação"
        verbose_name_plural = "Indicações"
        constraints = [
            # um usuário só pode ser indicado uma vez (e nunca por si mesmo)
            models.UniqueConstraint(
                fields=["indicado"], condition=models.Q(indicado__isnull=False),
                name="indicacao_indicado_unico",
            ),
            models.UniqueConstraint(
                fields=["indicador", "indicado"], condition=models.Q(indicado__isnull=False),
                name="indicacao_par_unico",
            ),
            # um único convite pendente (link) por indicador
            models.UniqueConstraint(
                fields=["indicador"], condition=models.Q(indicado__isnull=True),
                name="indicacao_convite_unico_por_indicador",
            ),
            models.CheckConstraint(
                check=~models.Q(indicado=models.F("indicador")),
                name="indicacao_sem_autoindicacao",
            ),
        ]

    def __str__(self):
        return f"{self.indicador_id} → {self.indicado_id or '—'} ({self.status})"


class MovimentoCredito(models.Model):
    """Extrato de créditos: cada entrada (+) ou saída (−) de crédito do usuário.

    Registra os movimentos a partir de quando passou a existir; não altera o
    saldo (quem move é billing/indicação/consumo), só espelha o que mudou.
    """

    MOTIVO_ASSINATURA = "assinatura"
    MOTIVO_INDICACAO = "indicacao"
    MOTIVO_CONSUMO = "consumo"
    MOTIVO_AJUSTE = "ajuste"
    MOTIVO_CHOICES = [
        (MOTIVO_ASSINATURA, "Assinatura"),
        (MOTIVO_INDICACAO, "Indicação"),
        (MOTIVO_CONSUMO, "Consumo de processo"),
        (MOTIVO_AJUSTE, "Ajuste"),
    ]

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="movimentos_credito"
    )
    delta = models.IntegerField(help_text="Positivo entra, negativo sai")
    motivo = models.CharField(max_length=20, choices=MOTIVO_CHOICES)
    descricao = models.CharField(max_length=200, blank=True)
    saldo_depois = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Movimento de crédito"
        verbose_name_plural = "Movimentos de crédito"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"{self.user_id}: {self.delta:+d} ({self.motivo})"
