import json
from pathlib import Path

class StroageRepository:
    """
    Simple JSON file storage under ./output directory.
    """
    def save_json(self, filename: str, data: dict) -> Path:
        output_dir = Path("output")
        output_dir.mkdir(exist_ok = True)

        path = output_dir / filename
        with path.open("w", endcoding = "utf-8") as f:
            json.dump(data, f, ensure_ascii = False, indent = 2)
        return path