"""Normalize the synthetic education v2 ZIP for the D1 numeric fields."""
import argparse
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

NUMERIC_FIELDS = {
    "university_graduates.jsonl": ("career_relevance",),
    "course_graduate_records.jsonl": ("course_relevance", "course_usage", "skill_transfer"),
}


def normalize(source: Path, destination: Path) -> dict[str, int]:
    if destination.exists() or source.resolve() == destination.resolve():
        raise FileExistsError(destination)
    converted = {field: 0 for fields in NUMERIC_FIELDS.values() for field in fields}
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        staged = Path(temporary.name)
    try:
        with ZipFile(source) as original, ZipFile(staged, "w", ZIP_DEFLATED) as normalized:
            names = original.namelist()
            if len(names) != len(set(names)) or not NUMERIC_FIELDS.keys() <= set(names):
                raise ValueError("Expected unique archive members and both education datasets")
            for name in names:
                if name not in NUMERIC_FIELDS:
                    normalized.writestr(name, original.read(name))
                    continue
                with original.open(name) as rows, normalized.open(name, "w") as output:
                    for line in rows:
                        row = json.loads(line)
                        if row.get("data_classification") != "synthetic":
                            raise ValueError(f"{name}: expected synthetic records")
                        for field in NUMERIC_FIELDS[name]:
                            value = row[field]
                            if isinstance(value, bool):
                                row[field] = float(value)
                                converted[field] += 1
                            elif value is not None and not isinstance(value, (int, float)):
                                raise ValueError(f"{name}: invalid value type for {field}")
                        output.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
        with destination.open("xb") as output, staged.open("rb") as prepared:
            copyfileobj(prepared, output)
    finally:
        staged.unlink()
    return converted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(normalize(args.source, args.destination), indent=2))


if __name__ == "__main__":
    main()
