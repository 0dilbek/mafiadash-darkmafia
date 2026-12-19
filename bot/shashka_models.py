import uuid

from django.db import models


def new_public_id() -> str:
    return uuid.uuid4().hex


class ShashkaGame(models.Model):
    """Ikki kishi o'rtasidagi shashka partiyasi. Holatni mini ilova o'qiydi."""

    public_id = models.CharField(max_length=32, unique=True, default=new_public_id, db_index=True)
    chat_id = models.BigIntegerField(db_index=True)
    bot_id = models.BigIntegerField()
    message_id = models.BigIntegerField(null=True, blank=True)
    challenger_id = models.BigIntegerField()
    challenger_name = models.CharField(max_length=80)
    opponent_id = models.BigIntegerField()
    opponent_name = models.CharField(max_length=80)
    status = models.CharField(max_length=16, default="pending", db_index=True)
    white_user_id = models.BigIntegerField(null=True, blank=True)
    black_user_id = models.BigIntegerField(null=True, blank=True)
    challenger_joined_at = models.DateTimeField(null=True, blank=True)
    opponent_joined_at = models.DateTimeField(null=True, blank=True)
    board = models.JSONField(default=list, blank=True)
    turn = models.CharField(max_length=1, default="w")
    white_ms = models.IntegerField(default=600_000)
    black_ms = models.IntegerField(default=600_000)
    turn_started_at = models.DateTimeField(null=True, blank=True)
    pending_draw_user_id = models.BigIntegerField(null=True, blank=True)
    winner_user_id = models.BigIntegerField(null=True, blank=True)
    result = models.CharField(max_length=16, default="")
    result_reason = models.CharField(max_length=32, default="")
    last_event = models.CharField(max_length=16, default="invite")
    revision = models.IntegerField(default=0)
    announced_revision = models.IntegerField(default=-1)
    announced_at = models.DateTimeField(null=True, blank=True)
    delivery_failed = models.BooleanField(default=False)
    last_move = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "shashka_game"

    def __str__(self):
        return f"{self.public_id} {self.status}"
