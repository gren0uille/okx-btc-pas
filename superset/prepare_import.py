# дашборды хранятся папкой YAML, а Superset импортирует только ZIP
# собираем архив и подставляем адрес базы из PAS_DATABASE_URI
import os
import zipfile
from pathlib import Path

FOLDER = Path("/app/dashboards")

with zipfile.ZipFile("/tmp/dashboards.zip", "w") as archive:
    for path in sorted(FOLDER.rglob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        if path.parent.name == "databases":
            lines = []
            for line in text.splitlines():
                if line.startswith("sqlalchemy_uri:"):
                    uri = os.environ["PAS_DATABASE_URI"]
                    line = "sqlalchemy_uri: " + uri
                lines.append(line)
            text = "\n".join(lines) + "\n"
        name = "dashboards/" + str(path.relative_to(FOLDER))
        archive.writestr(name, text)
