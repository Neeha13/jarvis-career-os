import os
from sqlmodel import SQLModel, Session, create_engine
from .config import settings
if settings.database_url.startswith("sqlite:///./"): os.makedirs("data", exist_ok=True)
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {})
def create_db():
    SQLModel.metadata.create_all(engine)
    _add_missing_columns()

def _add_missing_columns():
    """create_all never alters existing tables; add columns introduced after a database was first created."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    for table in SQLModel.metadata.sorted_tables:
        if not insp.has_table(table.name): continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have: continue
            default = col.default.arg if col.default is not None and not callable(col.default.arg) else ""
            lit = "'" + str(default).replace("'", "''") + "'"
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile(engine.dialect)} DEFAULT {lit}'))
def get_session():
    with Session(engine) as session: yield session
