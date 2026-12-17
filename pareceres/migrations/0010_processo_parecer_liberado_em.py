from django.db import migrations, models
from django.db.models import F


def marcar_finalizados(apps, schema_editor):
    """Processos já finalizados pagaram o crédito no fluxo antigo: ficam liberados."""
    Processo = apps.get_model("pareceres", "Processo")
    Processo.objects.filter(
        fase="finalizado", parecer_liberado_em__isnull=True
    ).update(parecer_liberado_em=F("updated_at"))


class Migration(migrations.Migration):

    dependencies = [
        ("pareceres", "0009_processo_relatorio_sintese_editada"),
    ]

    operations = [
        migrations.AddField(
            model_name="processo",
            name="parecer_liberado_em",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(marcar_finalizados, migrations.RunPython.noop),
    ]
