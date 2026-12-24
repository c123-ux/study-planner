import os
from pathlib import Path
from urllib.parse import quote_plus
from sqlalchemy import create_engine, text


def _env(name, default=""):
    v = os.environ.get(name)
    if v:
        return v
    p = Path(__file__).resolve().parent / "backend" / ".env"
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            if "=" in ln and ln.split("=", 1)[0].strip() == name:
                return ln.split("=", 1)[1].strip().strip('"').strip("'")
    return default


user = _env("DB_USER", "root")
pwd = _env("DB_PASSWORD")
host = _env("DB_HOST", "127.0.0.1")
port = _env("DB_PORT", "3306")
db = _env("DB_NAME", "study_planner")

url = f"mysql+pymysql://{user}:{quote_plus(pwd)}@{host}:{port}/{db}?charset=utf8mb4"
engine = create_engine(url, pool_pre_ping=True)
with engine.connect() as conn:
    rows = conn.execute(text("SELECT id, username, role FROM sp_user ORDER BY id")).fetchall()
    print("USERS:")
    for r in rows:
        print(f"  id={r[0]} username={r[1]} role={r[2]}")
