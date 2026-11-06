"""Write docs/recipe.schema.json and the field table of docs/recipe.md from the Recipe model.

Run from the repo root: `uv run python scripts/gen_recipe_docs.py`. The table sits between two
marker lines in docs/recipe.md; the prose around it is hand-written (plan Unit 3) and kept.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dvdup.models import recipe_json_schema

BEGIN = "<!-- BEGIN GENERATED FIELD TABLE (scripts/gen_recipe_docs.py) -->"
END = "<!-- END GENERATED FIELD TABLE -->"
DEFAULT_DOC = f"""# The recipe file

`titles/<n>/recipe.json` is the per-title decision record. The table below is generated from the
schema (`docs/recipe.schema.json`).

{BEGIN}
{END}
"""


def _type(prop: dict[str, Any], defs: dict[str, Any]) -> str:
    if "$ref" in prop:
        return prop["$ref"].rsplit("/", 1)[-1]
    if "const" in prop:
        return json.dumps(prop["const"])
    if "enum" in prop:
        return " \\| ".join(json.dumps(v) for v in prop["enum"])
    if "anyOf" in prop:
        return " \\| ".join(_type(p, defs) for p in prop["anyOf"])
    t = prop.get("type", "any")
    if t == "array":
        if "prefixItems" in prop:
            return "[" + ", ".join(_type(p, defs) for p in prop["prefixItems"]) + "]"
        return f"list of {_type(prop.get('items', {}), defs)}"
    if t == "object" and "additionalProperties" in prop:
        ap = prop["additionalProperties"]
        return f"map of {_type(ap, defs) if isinstance(ap, dict) else 'any'}"
    return str(t)


def _rows(schema: dict[str, Any], defs: dict[str, Any], prefix: str,
          seen: tuple[str, ...]) -> list[str]:
    rows = []
    required = set(schema.get("required", []))
    for name, prop in schema.get("properties", {}).items():
        path = f"{prefix}{name}"
        default = json.dumps(prop["default"]) if "default" in prop else (
            "required" if name in required else "")
        desc = " ".join(str(prop.get("description", "")).split()).replace("|", "\\|")
        rows.append(f"| `{path}` | {_type(prop, defs)} | {default.replace('|', '\\|')} | {desc} |")
        ref = prop.get("$ref")
        if ref is None and "anyOf" in prop:
            refs = [p["$ref"] for p in prop["anyOf"] if "$ref" in p]
            ref = refs[0] if refs else None
        if ref is None and prop.get("type") == "array" and "$ref" in prop.get("items", {}):
            ref = prop["items"]["$ref"]
            path += "[]"
        if ref is not None:
            key = ref.rsplit("/", 1)[-1]
            if key not in seen:
                rows += _rows(defs[key], defs, f"{path}.", (*seen, key))
    return rows


def field_table(schema_text: str) -> str:
    schema = json.loads(schema_text)
    defs = schema.get("$defs", {})
    lines = ["| field | type | default | description |", "|---|---|---|---|"]
    lines += _rows(schema, defs, "", ())
    return "\n".join(lines)


def main() -> int:
    text = recipe_json_schema()
    (ROOT / "docs" / "recipe.schema.json").write_text(text, encoding="utf-8", newline="\n")
    doc = ROOT / "docs" / "recipe.md"
    body = doc.read_text(encoding="utf-8") if doc.exists() else DEFAULT_DOC
    if BEGIN not in body or END not in body:
        body = body.rstrip("\n") + f"\n\n{BEGIN}\n{END}\n"
    head, rest = body.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    table = field_table(text)
    doc.write_text(f"{head}{BEGIN}\n{table}\n{END}{tail}", encoding="utf-8", newline="\n")
    print(f"wrote docs/recipe.schema.json ({len(text)} bytes) and the docs/recipe.md field table "
          f"({table.count(chr(10)) - 1} fields)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
