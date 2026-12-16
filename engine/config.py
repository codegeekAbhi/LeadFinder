from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent
DB = Path(os.getenv("LEADFINDER_DB", str(Path.home() / ".local" / "share" / "leadfinder" / "leadfinder.db")))
TTL = {key: int(os.getenv("LEADFINDER_" + key.upper() + "_DAYS", default))
       for key, default in {"company": 90, "pattern": 90, "employment": 30,
                            "validation": 7}.items()}

