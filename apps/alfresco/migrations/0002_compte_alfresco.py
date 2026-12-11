import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("alfresco", "0001_archivage_alfresco"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CompteAlfresco",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("identifiant", models.CharField(max_length=150, verbose_name="identifiant Alfresco")),
                ("mot_de_passe", models.CharField(max_length=64)),
                ("membre_site", models.BooleanField(default=False, verbose_name="membre du site de classement")),
                ("cree_le", models.DateTimeField(auto_now_add=True)),
                ("synchronise_le", models.DateTimeField(blank=True, null=True)),
                ("utilisateur", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                     related_name="compte_alfresco", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "compte Alfresco",
                "verbose_name_plural": "comptes Alfresco",
            },
        ),
    ]
