from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("classroom", "0004_commentupvote"),
    ]

    operations = [
        migrations.AddField(
            model_name="comment",
            name="submitted_during_live",
            field=models.BooleanField(default=True),
        ),
    ]
