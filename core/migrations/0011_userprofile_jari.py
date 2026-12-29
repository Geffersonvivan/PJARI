from django.db import migrations, models


def _preencher_contas_existentes(apps, schema_editor):
    """A assinatura era fixa: quem já tem conta continua assinando como antes."""
    UserProfile = apps.get_model('core', 'UserProfile')
    UserProfile.objects.filter(jari='').update(jari='JARI REGIONAL DE CHAPECÓ')


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_indicacao_indicador_avisado'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='jari',
            field=models.CharField(blank=True, default='', max_length=120, verbose_name='JARI'),
        ),
        migrations.RunPython(_preencher_contas_existentes, migrations.RunPython.noop),
    ]
