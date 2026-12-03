"""
Carrega no banco atual uma exportação baixada da tela "Banco de dados".

Uso:
    python manage.py migrate
    python manage.py importar_banco pjari-banco-20261203-1200.zip

APAGA os dados atuais das tabelas presentes no arquivo e põe os do arquivo
no lugar. Feito para a máquina local: recusa rodar com DEBUG=False, a não
ser com --forcar.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core import banco


class Command(BaseCommand):
    help = "Substitui os dados do banco atual pelos de uma exportação do P-JARI (.zip)."

    def add_arguments(self, parser):
        parser.add_argument("arquivo", type=str, help="Caminho do .zip exportado")
        parser.add_argument("--sem-confirmar", action="store_true", help="Não pede confirmação")
        parser.add_argument("--forcar", action="store_true", help="Permite rodar com DEBUG=False")
        parser.add_argument("--conferir", action="store_true", help="Só confere o arquivo; não altera nada")

    def handle(self, *args, **options):
        caminho = options["arquivo"]
        try:
            banco.exigir_postgres()
            manifesto = banco.ler_manifesto(caminho)
        except FileNotFoundError:
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        except (banco.BancoNaoSuportado, banco.CargaInvalida) as e:
            raise CommandError(str(e))

        destino = connection.settings_dict
        com_dados = [t for t in manifesto["tabelas"] if t.get("dados")]
        self.stdout.write(
            f"Arquivo: gerado em {manifesto['gerado_em']} a partir do banco "
            f"'{manifesto.get('banco')}' (PostgreSQL {manifesto.get('postgres')}), "
            f"{len(com_dados)} tabelas, {sum(t['linhas'] for t in com_dados)} linhas."
        )
        self.stdout.write(
            f"Destino: banco '{destino['NAME']}' em {destino.get('HOST') or 'localhost'}:"
            f"{destino.get('PORT') or '5432'}."
        )

        conferencia = banco.conferir_carga(manifesto)
        for aviso in conferencia["avisos"]:
            self.stdout.write(self.style.WARNING(f"Aviso: {aviso}"))
        if conferencia["problemas"]:
            for p in conferencia["problemas"]:
                self.stderr.write(self.style.ERROR(f"Problema: {p}"))
            raise CommandError(
                "O esquema deste banco não bate com o do arquivo. "
                "Use a mesma versão do código e rode 'python manage.py migrate' antes."
            )
        if options["conferir"]:
            self.stdout.write(self.style.SUCCESS("Arquivo compatível. Nada foi alterado."))
            return

        if not settings.DEBUG and not options["forcar"]:
            raise CommandError(
                "DEBUG=False: este parece ser um ambiente de produção. "
                "A carga apaga os dados atuais. Use --forcar se for isso mesmo."
            )
        if not options["sem_confirmar"]:
            resposta = input(
                f"Isto APAGA os dados atuais do banco '{destino['NAME']}' e carrega os do arquivo. "
                "Digite 'sim' para continuar: "
            )
            if resposta.strip().lower() != "sim":
                raise CommandError("Cancelado. Nada foi alterado.")

        try:
            resultado = banco.carregar_zip(caminho)
        except banco.CargaInvalida as e:
            raise CommandError(str(e))

        divergentes = 0
        for item in resultado:
            ok = item["esperadas"] == item["carregadas"]
            divergentes += 0 if ok else 1
            linha = f"  {item['nome']}: {item['carregadas']} linhas"
            if ok:
                self.stdout.write(linha)
            else:
                self.stdout.write(self.style.ERROR(f"{linha} (esperadas {item['esperadas']})"))
        if divergentes:
            raise CommandError(f"{divergentes} tabela(s) com contagem diferente da exportação.")
        self.stdout.write(self.style.SUCCESS(
            f"Carga completa: {len(resultado)} tabelas, "
            f"{sum(i['carregadas'] for i in resultado)} linhas."
        ))
        self.stdout.write(
            "As sessões de login não vêm no arquivo: entre de novo no sistema."
        )
