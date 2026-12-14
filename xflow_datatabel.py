"""Konvertér xFlow-blanketter til Power Automate Desktop. Se README.md."""

import argparse
import json
import math
import re
from datetime import datetime
from pathlib import Path
from uuid import UUID


FIELD_MAP = Path(__file__).with_name("xflow_feltkort.json")


class ConversionError(Exception):
    """Fejl i filen eller i feltkortet, før tabellen kan dannes."""


class FieldError(Exception):
    """Fejl knyttet til ét datapunkt."""


def load_json(path, description):
    try:
        # xFlow-vedhæftninger kan have en UTF-8- eller UTF-16-BOM.
        return json.loads(Path(path).read_bytes())
    except OSError as exc:
        raise ConversionError(f"Kunne ikke læse {description}.") from exc
    except ValueError as exc:
        raise ConversionError(f"{description} indeholder ikke gyldig JSON.") from exc


def is_empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def find_value(record, keys):
    for key in keys:
        value = record.get(key)
        if not is_empty(value):
            return value
    return None


def parse_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in ("true", "false"):
            return normalized == "true"
    raise FieldError("Ugyldig ja/nej-værdi")


def parse_answer(values):
    yes = values.get("yesSelected")
    no = values.get("noSelected")
    yes = None if is_empty(yes) else parse_bool(yes)
    no = None if is_empty(no) else parse_bool(no)
    if yes is True and no is True:
        raise FieldError("Både ja og nej er markeret")
    if yes is True or no is True:
        return yes is True
    if yes is False and no is None:
        return False
    return None


def parse_date(value):
    text = str(value).strip()
    for date_format in ("%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue
    raise FieldError("Ugyldig dato")


def parse_datetime(value):
    text = str(value).strip()
    # CPython 3.7 forventer tre eller seks cifre i ISO-tidens brøkdel.
    text = re.sub(r"(\d{2}:\d{2}:\d{2})\.(\d{1,6})", lambda m: f"{m[1]}.{m[2]:0<6}", text)
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        return datetime.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise FieldError("Ugyldig dato/tid") from exc


def parse_value(value, value_type):
    if is_empty(value):
        return None
    if value_type == "boolean":
        return parse_bool(value)
    if value_type == "date":
        return parse_date(value)
    if value_type == "datetime":
        return parse_datetime(value)
    if value_type in ("integer", "number"):
        text = str(value).strip().replace(",", ".")
        try:
            if value_type == "integer":
                return int(text)
            number = float(text)
            if math.isfinite(number):
                return number
        except ValueError:
            pass
        raise FieldError("Ugyldigt tal")
    if value_type == "uuid":
        try:
            return str(UUID(str(value).strip()))
        except ValueError as exc:
            raise FieldError("Ugyldigt GUID") from exc
    if value_type == "text":
        if isinstance(value, str):
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        raise FieldError("Forventede en tekstværdi")
    raise ConversionError("Feltkortet indeholder en ukendt datatype.")


def select_blanket(document, blanket_name):
    blankets = document.get("blanketter")
    if not isinstance(blankets, list):
        raise ConversionError("xFlow-filen mangler listen 'blanketter'.")
    wanted = blanket_name.strip().casefold()
    matches = [
        blanket for blanket in blankets
        if isinstance(blanket, dict)
        and str(blanket.get("blanketnavn", "")).strip().casefold() == wanted
    ]
    if len(matches) != 1:
        raise ConversionError("Fandt ikke præcis én blanket, der matcher feltkortet.")
    return matches[0]


def index_elements(elements):
    index = {}
    pending = [(elements, ())]
    while pending:
        nodes, parents = pending.pop()
        if not isinstance(nodes, list):
            raise ConversionError("Et element eller child har en ugyldig struktur.")
        for node in nodes:
            if not isinstance(node, dict) or not isinstance(node.get("identifier"), str):
                raise ConversionError("Et xFlow-element mangler en gyldig identifier.")
            identifier = node["identifier"]
            index.setdefault(identifier, []).append((parents, node))
            children = node.get("children")
            if children is not None:
                pending.append((children, parents + (identifier,)))
    return index


def element_values(index, source):
    matches = index.get(source["identifier"], [])
    if source.get("top_level"):
        matches = [(parents, node) for parents, node in matches if not parents]
    if "under" in source:
        matches = [(parents, node) for parents, node in matches if source["under"] in parents]
    if len(matches) > 1:
        raise FieldError("Flere elementer matcher feltkortet")
    if not matches:
        return None
    values = matches[0][1].get("values")
    if values is not None and not isinstance(values, dict):
        raise FieldError("Elementets values er ugyldig")
    return values


def document_ids(values):
    if values is None:
        return []
    ids = []
    for key, value in values.items():
        if re.fullmatch(r"document-\d+", key) and not is_empty(value):
            ids.append(parse_value(value, "text"))
    return ids


def convert(document, field_map):
    if not isinstance(document, dict):
        raise ConversionError("Forventede ét xFlow-objekt i JSON-filen.")
    try:
        template_id = parse_value(document.get("arbejdsgangsskabelonGUID"), "uuid")
    except FieldError as exc:
        raise ConversionError("xFlow-filen har et ugyldigt skabelon-GUID.") from exc
    if template_id is None:
        raise ConversionError("xFlow-filen mangler et skabelon-GUID.")
    profile = field_map["profiles"].get(template_id)
    if profile is None:
        raise ConversionError("Der findes intet feltkort for dette xFlow-skabelon-GUID.")

    blanket = select_blanket(document, profile["blanket_name"])
    index = index_elements(blanket.get("elementer"))
    fields = profile["fields"]
    fields_by_id = {field["id"]: field for field in fields}
    if len(fields_by_id) != len(fields):
        raise ConversionError("Feltkortet har dublerede datapunkt-ID'er.")
    results = {}
    active = set()

    def read_source(source, value_type):
        kind = source["kind"]
        if kind in ("root", "blanket"):
            record = document if kind == "root" else blanket
            return parse_value(find_value(record, source["keys"]), value_type)
        if kind == "element":
            values = element_values(index, source)
            if values is None:
                return None
            if value_type == "answer":
                return parse_answer(values)
            if value_type == "has_document":
                return bool(document_ids(values))
            return parse_value(find_value(values, source["keys"]), value_type)
        if kind == "documents":
            ids = []
            for selector in source["selectors"]:
                if resolve(selector["when"])[0] is True:
                    ids.extend(document_ids(element_values(index, selector)))
            return json.dumps(list(dict.fromkeys(ids)), ensure_ascii=False)
        raise ConversionError("Feltkortet indeholder en ukendt kildetype.")

    def evaluate(field):
        condition = field.get("when")
        required = field["required"] == "Ja" or field.get("required_when_active", False)
        if condition:
            answer = resolve(condition)[0]
            if answer is False:
                return None, "Ikke relevant", False
            if answer is not True:
                return None, f"Afventer svar i {condition}", False

        source = field["source"]
        if source["kind"] == "deferred":
            return None, source["status"], source.get("report_issue", False)
        try:
            value = read_source(source, field["parse_as"])
        except FieldError as exc:
            return None, str(exc), True
        if is_empty(value):
            return None, "Påkrævet værdi mangler" if required else "Tom", required
        if source["kind"] == "documents" and value == "[]":
            return value, "Ingen dokument-ID'er i JSON", False
        return value, "Læst fra JSON", False

    def resolve(field_id):
        if field_id in active:
            raise ConversionError("Feltkortet har en cirkulær afhængighed mellem datapunkter.")
        if field_id not in results:
            if field_id not in fields_by_id:
                raise ConversionError("Feltkortet henviser til et ukendt datapunkt.")
            active.add(field_id)
            results[field_id] = evaluate(fields_by_id[field_id])
            active.remove(field_id)
        return results[field_id]

    rows = []
    field_errors = []
    for field in fields:
        value, status, has_issue = resolve(field["id"])
        if has_issue:
            field_errors.append({"id": field["id"], "status": status})
        rows.append([
            field["id"], field["name"], field["identifier"], field["value_path"],
            field["data_type"], field["required"], "" if value is None else value,
            status, field["used_in"], field["origin"], field["note"],
        ])
    columns = field_map["columns"]
    if not rows or len(columns) != 11 or len(set(columns)) != 11:
        raise ConversionError("Feltkortet skal have datapunkter og 11 unikke kolonner.")
    return {
        "ok": True, "success": True, "validationPassed": not field_errors,
        "columns": columns, "rows": rows, "rowCount": len(rows),
        "fieldErrors": field_errors, "errors": field_errors, "errorMessage": "",
        "fieldValues": {row[0]: row[6] for row in rows},
        "fieldStatus": {row[0]: row[7] for row in rows},
        "caseId": document.get("publicId", ""), "templateId": template_id,
        "blanketType": blanket["blanketnavn"],
    }


def emit(input_path, field_map_path=FIELD_MAP):
    try:
        field_map = load_json(field_map_path, "Feltkortet")
        document = load_json(input_path, "xFlow-vedhæftningen")
        result = convert(document, field_map)
    except ConversionError as exc:
        result = {"ok": False, "error": str(exc)}
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        result = {"ok": False, "error": "Feltkortet eller xFlow-filen har et ugyldigt format."}
    if not result["ok"]:
        result.update(success=False, validationPassed=False, errorMessage=result["error"],
                      rows=[], columns=[], rowCount=0, errors=[], fieldErrors=[],
                      fieldValues={}, fieldStatus={}, caseId="", templateId="", blanketType="")
    # ASCII-escapes undgår problemer med stdout-kodning på robotmaskinen.
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return result["ok"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Konvertér xFlow-JSON til rækker for PAD.")
    parser.add_argument("input_path", help="Sti til den originale xFlow-JSON-fil")
    parser.add_argument("--feltkort", default=FIELD_MAP, help="Sti til feltkortet")
    args = parser.parse_args()
    raise SystemExit(0 if emit(args.input_path, args.feltkort) else 1)
