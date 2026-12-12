"""Scope new canvases and link their immutable saved versions."""
import peewee

from api.db.migrations.runner import add_column_if_missing, add_index_if_missing

VERSION = "0008"
TABLE = "user_canvas"


def upgrade(db) -> None:
    add_column_if_missing(db, TABLE, "tenant_id", peewee.CharField(max_length=32, null=True))
    add_column_if_missing(db, TABLE, "version_id", peewee.CharField(max_length=32, null=True))
    add_column_if_missing(db, TABLE, "revision", peewee.IntegerField(default=1))
    add_column_if_missing(db, TABLE, "status", peewee.CharField(max_length=1, default="1"))
    add_index_if_missing(db, TABLE, ("tenant_id",))
