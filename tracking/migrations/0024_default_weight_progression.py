from django.db import migrations, models


def enable_existing_strength_hints(apps, schema_editor):
    ExerciseDefinition = apps.get_model(
        "tracking",
        "ExerciseDefinition",
    )

    ExerciseDefinition.objects.using(
        schema_editor.connection.alias
    ).filter(
        tracking_mode="strength",
        duration_only=False,
    ).update(
        weight_progression_enabled=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("tracking", "0023_exercisedefinition_goal_weight_basis_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="exercisedefinition",
            name="weight_progression_enabled",
            field=models.BooleanField(
                default=True,
                help_text=(
                    "Show hints automatically when a complete weight-and-reps "
                    "goal is met in three consecutive completed workouts. "
                    "Turn off for assisted exercises where less weight "
                    "means progress."
                ),
            ),
        ),
        migrations.RunPython(
            enable_existing_strength_hints,
            reverse_code=migrations.RunPython.noop,
        ),
    ]