from django.db import migrations, models

# Bosqichlar ro'yxati qisqartirildi: eski qiymatlar eng yaqin yangisiga o'tadi.
STAGE_MAP = {"concept": "preliminary", "expertise": "working_docs"}


def forwards(apps, schema_editor):
    Project = apps.get_model("projects", "Project")
    for old, new in STAGE_MAP.items():
        Project.objects.filter(stage=old).update(stage=new)


class Migration(migrations.Migration):

    dependencies = [("projects", "0015_project_confirmation")]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="project",
            name="stage",
            field=models.CharField(
                choices=[
                    ("preliminary", "Preliminary design"), ("working_docs", "Detailed design"),
                    ("adaptation", "Adaptation"), ("construction", "Construction"),
                ],
                default="preliminary", max_length=20, verbose_name="Stage",
            ),
        ),
    ]
