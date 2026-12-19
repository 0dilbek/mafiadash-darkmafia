import bot.shashka_models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('bot', '0008_cinema_viewer'),
    ]

    operations = [
        migrations.CreateModel(
            name='ShashkaGame',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('public_id', models.CharField(db_index=True, default=bot.shashka_models.new_public_id, max_length=32, unique=True)),
                ('chat_id', models.BigIntegerField(db_index=True)),
                ('bot_id', models.BigIntegerField()),
                ('message_id', models.BigIntegerField(blank=True, null=True)),
                ('challenger_id', models.BigIntegerField()),
                ('challenger_name', models.CharField(max_length=80)),
                ('opponent_id', models.BigIntegerField()),
                ('opponent_name', models.CharField(max_length=80)),
                ('status', models.CharField(db_index=True, default='pending', max_length=16)),
                ('white_user_id', models.BigIntegerField(blank=True, null=True)),
                ('black_user_id', models.BigIntegerField(blank=True, null=True)),
                ('challenger_joined_at', models.DateTimeField(blank=True, null=True)),
                ('opponent_joined_at', models.DateTimeField(blank=True, null=True)),
                ('board', models.JSONField(blank=True, default=list)),
                ('turn', models.CharField(default='w', max_length=1)),
                ('white_ms', models.IntegerField(default=600000)),
                ('black_ms', models.IntegerField(default=600000)),
                ('turn_started_at', models.DateTimeField(blank=True, null=True)),
                ('pending_draw_user_id', models.BigIntegerField(blank=True, null=True)),
                ('winner_user_id', models.BigIntegerField(blank=True, null=True)),
                ('result', models.CharField(default='', max_length=16)),
                ('result_reason', models.CharField(default='', max_length=32)),
                ('last_event', models.CharField(default='invite', max_length=16)),
                ('revision', models.IntegerField(default=0)),
                ('announced_revision', models.IntegerField(default=-1)),
                ('announced_at', models.DateTimeField(blank=True, null=True)),
                ('delivery_failed', models.BooleanField(default=False)),
                ('last_move', models.JSONField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('accepted_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
            ],
            options={
                'db_table': 'shashka_game',
            },
        ),
    ]
