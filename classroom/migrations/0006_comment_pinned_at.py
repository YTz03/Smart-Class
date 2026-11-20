from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("classroom", "0005_comment_submitted_during_live"),
    ]

    operations = [
        migrations.AddField(
            model_name="comment",
            name="pinned_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
