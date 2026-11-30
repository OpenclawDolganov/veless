"""Shared relational upgrade for existing databases with and without Alembic."""
import sqlalchemy as sa


def _unscoped(ops, table, key, index):
    condition = sa.text("construction_id IS NULL")
    ops.create_index(index, table, ["album_id", key], unique=True,
                     sqlite_where=condition, postgresql_where=condition)


def _material_table(ops, *, scoped):
    opts = [sa.Column("construction_id", sa.Integer(), sa.ForeignKey("album_constructions.id")),
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.UniqueConstraint("album_id", "material_id", "construction_id",
                                name="uq_album_material_construction")] if scoped else []
    ops.create_table(
        "album_material_items_rebuild",
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("drawing_albums.id", ondelete="CASCADE"),
                  nullable=False, primary_key=not scoped),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("materials.id"), nullable=False, primary_key=not scoped),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("planned_quantity", sa.Float(), nullable=False),
        sa.Column("note", sa.Text()),
        *opts,
    )
    columns = "album_id, material_id, unit_id, planned_quantity, note"
    ops.execute(sa.text(f"INSERT INTO album_material_items_rebuild ({columns}) "
                       f"SELECT {columns} FROM album_material_items"))
    ops.drop_table("album_material_items")
    ops.rename_table("album_material_items_rebuild", "album_material_items")


def upgrade_scopes(ops):
    conn = ops.get_bind()
    inspector = sa.inspect(conn)
    def columns(table):
        return {column["name"] for column in inspector.get_columns(table)}

    if "construction_id" not in columns("album_work_items"):
        with ops.batch_alter_table("album_work_items") as batch:
            batch.drop_constraint("uq_album_work_item", type_="unique")
            batch.add_column(sa.Column("construction_id", sa.Integer()))
            batch.create_foreign_key("fk_album_work_construction", "album_constructions",
                                     ["construction_id"], ["id"])
            batch.create_unique_constraint("uq_album_work_construction",
                                           ["album_id", "work_type_id", "construction_id"])
        _unscoped(ops, "album_work_items", "work_type_id", "uq_album_work_unscoped")
    if "id" not in columns("album_material_items"):
        _material_table(ops, scoped=True)
        _unscoped(ops, "album_material_items", "material_id", "uq_album_material_unscoped")
    for table in ("work_facts", "shift_work_items", "shift_material_items"):
        if "construction_id" not in columns(table):
            ops.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN construction_id "
                                "INTEGER REFERENCES album_constructions(id)"))


def downgrade_scopes(ops):
    conn = ops.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM album_constructions LIMIT 1")).first():
        raise RuntimeError("Export or remove album constructions before downgrading.")
    for table in ("shift_material_items", "shift_work_items", "work_facts"):
        with ops.batch_alter_table(table, naming_convention={
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
        }) as batch:
            if conn.dialect.name == "sqlite":
                batch.drop_constraint(f"fk_{table}_construction_id_album_constructions", type_="foreignkey")
            else:
                name = next(fk["name"] for fk in sa.inspect(conn).get_foreign_keys(table)
                            if fk["constrained_columns"] == ["construction_id"])
                batch.drop_constraint(name, type_="foreignkey")
            batch.drop_column("construction_id")
    _material_table(ops, scoped=False)
    ops.drop_index("uq_album_work_unscoped", table_name="album_work_items")
    with ops.batch_alter_table("album_work_items") as batch:
        batch.drop_constraint("uq_album_work_construction", type_="unique")
        batch.drop_constraint("fk_album_work_construction", type_="foreignkey")
        batch.drop_column("construction_id")
        batch.create_unique_constraint("uq_album_work_item", ["album_id", "work_type_id"])
