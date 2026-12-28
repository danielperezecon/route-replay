"""Read version 1 snapshot inputs without passing raw cell values to the policy layer."""
from contextlib import contextmanager
import csv
from datetime import datetime
import json
from pathlib import Path
import re


DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t"}
PROFILES = ("generic.snapshot", "hubspot.company", "hubspot.contact", "salesforce.lead")


class Invalid(ValueError):
    """Only messages safe for the local terminal, never underlying parser exceptions."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def alias(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", value)


def exact(obj, keys):
    expected = set(keys.split())
    require(isinstance(obj, dict) and obj.keys() == expected, f"expected exactly these keys: {keys}")


def _unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _reject_number(_):
    raise Invalid("use only integer numeric literals")


def config(path, keys, *, optional=()):
    require(path.is_file() and path.stat().st_size <= 1024 * 1024,
            "expected a regular JSON file of at most 1 MiB")
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object,
                         parse_float=_reject_number, parse_constant=_reject_number)
    except json.JSONDecodeError as error:
        raise Invalid(f"invalid JSON at line {error.lineno}, column {error.colno}") from None
    if isinstance(obj, dict):
        keys += "".join(" " + key for key in optional if key in obj)
    exact(obj, "v " + keys)
    require(type(obj["v"]) is int and obj["v"] == 1, "expected format version 1")
    return obj


def manifest(path):
    run = config(path, "as_of data mapping baseline candidate checks")
    stamp = run["as_of"]
    message = "as_of must be a valid UTC timestamp: YYYY-MM-DDTHH:MM:SSZ"
    require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{4}(-[0-9]{2}){2}T[0-9]{2}(:[0-9]{2}){2}Z", stamp),
            message)
    try:
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise Invalid(message) from None
    return run


def local_file(folder, name):
    require(isinstance(name, str) and name and not Path(name).is_absolute(),
            "use relative file names in the manifest")
    target = (folder / name).resolve()
    require(target.is_relative_to(folder), "manifest files must stay inside the manifest folder")
    return target


def mapping(path):
    spec = config(path, "source delimiter id fields")
    require(spec["source"] in PROFILES, "unsupported source profile")
    require(isinstance(spec["delimiter"], str) and spec["delimiter"] in DELIMITERS,
            "delimiter must be comma, semicolon or tab")
    require(isinstance(spec["id"], str) and spec["id"].strip(), "specify an ID column")
    fields = spec["fields"]
    require(isinstance(fields, dict) and 1 <= len(fields) <= 64, "map 1 to 64 fields")
    used = {spec["id"]}
    for name, field in fields.items():
        require(alias(name) and isinstance(field, dict), "invalid field alias or specification")
        kind = field.get("type")
        require(kind in ("integer", "boolean", "enum"), "expected integer, boolean or enum")
        exact(field, "column type" if kind == "integer" else "column type values")
        column = field["column"]
        require(isinstance(column, str) and column.strip() and column not in used,
                "map each column, including the ID, only once")
        used.add(column)
        if kind != "integer":
            values = field["values"]
            require(isinstance(values, dict) and values and all(k and k == k.strip() for k in values),
                    "map nonblank categories without outer whitespace")
            require(all(alias(v) if kind == "enum" else type(v) is bool for v in values.values()),
                    "map categories to enum aliases or JSON booleans")
    return spec


def _checked_rows(reader, width):
    for number, row in enumerate(reader, 1):
        require(len(row) == width, f"record {number}: wrong column count")
        require(not any("\x00" in cell for cell in row), f"record {number}: invalid CSV text")
        yield number, row


@contextmanager
def table(path, delimiter, *, positional=False):
    require(path.is_file(), "expected a regular CSV file")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=DELIMITERS[delimiter], strict=True)
        headers = next(reader, None)
        require(headers and all(h.strip() and h.isprintable() for h in headers),
                "CSV requires nonempty printable headers")
        require(positional or len({h.strip().casefold() for h in headers}) == len(headers),
                "duplicate or ambiguous CSV headers")
        yield headers, _checked_rows(reader, len(headers))


def inspect_csv(path, delimiter, show_headers):
    with table(path, delimiter) as (headers, rows):
        blanks = [0] * len(headers)
        count = 0
        for count, row in rows:
            for i, cell in enumerate(row):
                blanks[i] += not cell.strip()
    report = dict(rows=count, columns=len(headers), blank_counts=blanks)
    if show_headers:
        report["private_headers"] = headers
    return report, 0 if count else 3


def parse_cell(cell, field, number, name):
    value = cell.strip()
    if not value:
        return None
    if field["type"] == "integer":
        require(re.fullmatch(r"-?[0-9]{1,18}", value), f"record {number}, field {name}: expected integer")
        return int(value)
    require(value in field["values"], f"record {number}, field {name}: unmapped category")
    return field["values"][value]


def records(path, spec):
    with table(path, spec["delimiter"]) as (headers, rows):
        positions = {header: i for i, header in enumerate(headers)}
        fields = spec["fields"]
        missing = [name for name, field in fields.items() if field["column"] not in positions]
        if spec["id"] not in positions:
            missing.insert(0, "ID column")
        require(not missing, "inspect --headers and check the mapping for: " + ", ".join(missing))
        seen = set()
        lengths = set()
        for number, cells in rows:
            token = cells[positions[spec["id"]]]
            require(token and token == token.strip() and token.isprintable() and token not in seen,
                    f"record {number}: invalid or duplicate ID")
            seen.add(token)
            if spec["source"] == "salesforce.lead" and len(token) in (15, 18):
                lengths.add(len(token))
                require(len(lengths) == 1, "mixed Salesforce ID lengths; export a consistent format")
            row = {name: parse_cell(cells[positions[field["column"]]], field, number, name)
                   for name, field in fields.items()}
            yield number, token, row
