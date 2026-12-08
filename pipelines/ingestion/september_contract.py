"""Versioned September inventory and explicit regional format policy."""

import csv
import io
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from importlib.resources import files
from zoneinfo import ZoneInfo

SEPTEMBER = "lote_03"
SEPTEMBER_VERSION = "2.0.0"
MAX_SOURCE_BYTES = 512 * 1024 * 1024
SEPTEMBER_CONTRACT = json.loads(
    files("pipelines.ingestion")
    .joinpath("schemas", "september_landing_contract.json")
    .read_text(encoding="utf-8")
)
SEPTEMBER_TABLES = frozenset(
    spec["table"] for spec in SEPTEMBER_CONTRACT["files"].values()
)

BOGOTA = ZoneInfo(SEPTEMBER_CONTRACT["business_timezone"])
INTEGER_LIMITS = {"smallint": 2**15, "bigint": 2**63}
OFFSETS = {
    "colon_or_z": r"(Z|[+-][0-9]{2}:[0-9]{2})$",
    "compact_or_z": r"(Z|[+-][0-9]{4})$",
}

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d")
TIME_FORMATS = ("%H:%M", "%H:%M:%S", "%H:%M:%S.%f")
OFFSET_POLICIES = ("required", "forbidden", "optional")
PROFILE_OPTIONS = {
    "encoding": ("UTF-8", "UTF-8-SIG", "CP1252", "ISO-8859-1"),
    "decimal_separator": (".", ","),
    "grouping_separator": ("", ".", ","),
    "date_format": DATE_FORMATS,
    "time_format": TIME_FORMATS,
    "schedule_time_format": TIME_FORMATS,
    "timestamp_date_format": DATE_FORMATS,
    "timestamp_time_format": TIME_FORMATS,
    "timestamp_separator": (" ", "T"),
    "invoice_offset": OFFSET_POLICIES,
    "timestamp_offset": OFFSET_POLICIES,
    "offset_format": ("colon_or_z", "compact_or_z"),
    "gross_mapping": ("approved_subtotal_before_discount_and_tax",),
}
TOKEN_FIELDS = ("null_tokens", "true_tokens", "false_tokens")


def validate_profile(profile):
    if not isinstance(profile, dict) or profile.keys() != {
        *PROFILE_OPTIONS,
        *TOKEN_FIELDS,
    }:
        raise ValueError("Invalid September regional profile fields")
    for field, choices in PROFILE_OPTIONS.items():
        if profile[field] not in choices:
            raise ValueError(f"Unsupported September profile option: {field}")
    if profile["decimal_separator"] == profile["grouping_separator"]:
        raise ValueError("Ambiguous September decimal and grouping separators")
    seen = set()
    for field in TOKEN_FIELDS:
        tokens = profile[field]
        if (
            not isinstance(tokens, list)
            or (field != "null_tokens" and not tokens)
            or any(
                not isinstance(token, str)
                or any(char in token for char in ("\r", "\n", "\x00"))
                or token != token.strip()
                or (field != "null_tokens" and not token)
                for token in tokens
            )
            or tokens != sorted(set(tokens))
            or seen.intersection(tokens)
        ):
            raise ValueError(f"Invalid or ambiguous September tokens: {field}")
        seen.update(tokens)
    # A numeric null token can silently remove a valid quantity or identifier.
    if any(re.match(r"^[+-]?[0-9]", token) for token in profile["null_tokens"]):
        raise ValueError("Numeric September null tokens are ambiguous")
    return profile


def regional_rows(content, filename, profile):
    """Yield records with exact headers and safe, record-free errors."""
    try:
        encoding = profile["encoding"]
        has_bom = content.startswith(b"\xef\xbb\xbf")
        if has_bom != (encoding == "UTF-8-SIG"):
            raise ValueError("September CSV BOM mismatch")
        spec = SEPTEMBER_CONTRACT["files"][filename]
        with io.TextIOWrapper(
            io.BytesIO(content), encoding=encoding, newline=""
        ) as stream:
            rows = csv.reader(
                stream, delimiter=SEPTEMBER_CONTRACT["delimiter"], strict=True
            )
            if next(rows, None) != spec["headers"]:
                raise ValueError("September CSV header mismatch")
            for row in rows:
                if len(row) != len(spec["headers"]) or any(
                    any(char in value for char in ("\r", "\n", "\x00")) for value in row
                ):
                    raise ValueError("Invalid September CSV shape")
                yield row
    except UnicodeError:
        raise ValueError("Invalid September CSV encoding") from None
    except csv.Error:
        raise ValueError("Invalid September CSV syntax") from None


def parse_temporal(value, template):
    result = datetime.strptime(value, template)
    normalized = result.strftime(template)
    if "%f" in template:
        normalized = normalized.rstrip("0")
        if normalized.endswith("."):
            normalized += "0"
        value = value.rstrip("0")
        if value.endswith("."):
            value += "0"
    if normalized != value:
        raise ValueError("Noncanonical temporal value")
    return result


def parse_timestamp(date_value, time_value, date_format, time_format, policy, profile):
    date = parse_temporal(date_value, date_format).date()
    match = re.search(OFFSETS[profile["offset_format"]], time_value, re.ASCII)
    if match:
        if policy == "forbidden" or match[1] in {"-00:00", "-0000"}:
            raise ValueError("Unauthorized UTC offset")
        offset = datetime.strptime(match[1], "%z").tzinfo
        time_value = time_value[: match.start()]
    else:
        if policy == "required":
            raise ValueError("Missing UTC offset")
        offset = BOGOTA
    time = parse_temporal(time_value, time_format).time()
    stamp = datetime.combine(date, time, offset)
    if not match and stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous or nonexistent Bogotá wall clock")
    return stamp.astimezone(UTC)


def parse_decimal(value, kind, profile):
    precision, scale = map(
        int, re.fullmatch(r"decimal\(([0-9]+),([0-9]+)\)", kind).groups()
    )
    decimal = profile["decimal_separator"]
    grouping = profile["grouping_separator"]
    integer = r"[0-9]+"
    if grouping:
        integer = (
            rf"(?:{integer}|[1-9][0-9]{{0,2}}(?:{re.escape(grouping)}[0-9]{{3}})+)"
        )
    if not re.fullmatch(rf"[+-]?{integer}(?:{re.escape(decimal)}[0-9]+)?", value):
        raise ValueError("Invalid regional decimal")
    if grouping:
        value = value.replace(grouping, "")
    integral, _, fraction = value.lstrip("+-").partition(decimal)
    if len(integral.lstrip("0")) > precision - scale or len(fraction) > scale:
        raise ValueError("Regional decimal exceeds precision or scale")
    return Decimal(value.replace(decimal, "."))


def convert_value(value, field, profile):
    kind = field["spark_type"]
    if value in profile["null_tokens"]:
        if field["nullable"]:
            return None
        raise ValueError("Null in required field")
    if kind == "string":
        if not value.strip():
            raise ValueError("Unconfigured blank field")
        if field["name"] in {"hora_apertura", "hora_cierre"}:
            clock = parse_temporal(value, profile["schedule_time_format"]).time()
            # PostgreSQL COPY renders a fractional TIME without trailing zeros.
            canonical = clock.isoformat()
            return canonical.rstrip("0") if clock.microsecond else canonical
        return value
    if kind in INTEGER_LIMITS:
        if not re.fullmatch(r"[+-]?[0-9]+", value):
            raise ValueError("Invalid integer")
        result = int(value)
        limit = INTEGER_LIMITS[kind]
        if not -limit <= result < limit:
            raise ValueError("Integer exceeds operational range")
        return result
    if kind.startswith("decimal("):
        return parse_decimal(value, kind, profile)
    if kind == "boolean":
        if value in profile["true_tokens"]:
            return True
        if value in profile["false_tokens"]:
            return False
        raise ValueError("Invalid regional boolean")
    if kind == "date":
        return parse_temporal(value, profile["date_format"]).date()
    if kind == "timestamp":
        date, _, time = value.partition(profile["timestamp_separator"])
        return parse_timestamp(
            date,
            time,
            profile["timestamp_date_format"],
            profile["timestamp_time_format"],
            profile["timestamp_offset"],
            profile,
        )
    raise ValueError("Unsupported operational type")


def convert_rows(rows, spec, fields, profile):
    """Use the declared mapping and report failures without source values."""
    combined = spec.get("combined_timestamp")
    for row in rows:
        source = dict(zip(spec["headers"], row, strict=True))
        mapped = {target: source[header] for header, target in spec["columns"].items()}
        typed = []
        for field in fields:
            name = field["name"]
            try:
                if combined and name == combined["target"]:
                    value = parse_timestamp(
                        source[combined["date"]],
                        source[combined["time"]],
                        profile["date_format"],
                        profile["time_format"],
                        profile["invoice_offset"],
                        profile,
                    )
                else:
                    value = convert_value(mapped[name], field, profile)
            except (ValueError, OverflowError):
                raise ValueError(
                    f"September conversion error: {spec['table']}.{name}"
                ) from None
            typed.append(value)
        yield tuple(typed)
