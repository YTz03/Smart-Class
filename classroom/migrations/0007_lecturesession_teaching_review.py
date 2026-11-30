from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("classroom", "0006_comment_pinned_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="lecturesession",
            name="teaching_review",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
