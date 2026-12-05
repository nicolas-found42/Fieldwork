"""Bounded CSV analysis using explicit, replayable transformations."""

import csv
import io
import json
import re
from collections import defaultdict
from decimal import Decimal, localcontext

DELIMITERS = {",": "Comma", ";": "Semicolon", "\t": "Tab"}
OPERATIONS = {"select", "count", "sum", "reconcile"}
MAX_FILE_BYTES = 128_000
MAX_ROWS = 2500
MAX_COLUMNS = 40
DECIMAL = re.compile(r"[+-]?\d{1,18}(?:\.\d{1,8})?", re.ASCII)
COMMANDS = (
    (r"select (.+)", "select", ("columns",)),
    (r"count by (.+)", "count", ("group",)),
    (r"sum (.+?) by (.+)", "sum", ("measure", "group")),
    (r"reconcile (.+?) with (.+)", "reconcile", ("left_key", "right_key")),
)


def _input(data):
    name, text = data.get("name", ""), data.get("text", "")
    delimiter, header = data.get("delimiter", ","), data.get("header", True)
    if not isinstance(name, str) or not 0 < len(name) <= 200:
        raise ValueError("Choose a CSV file with a name of 1 to 200 characters.")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{name} is empty.")
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError(f"{name} exceeds the {MAX_FILE_BYTES:,}-byte import limit.")
    if delimiter not in DELIMITERS or type(header) is not bool:
        raise ValueError(
            "Choose a delimiter and specify whether the first row is a header."
        )
    return {"name": name, "text": text, "delimiter": delimiter, "header": header}


def read_table(source):
    reader = csv.reader(
        io.StringIO(source["text"].removeprefix("\ufeff"), newline=""),
        delimiter=source["delimiter"],
        strict=True,
    )
    columns = []
    rows = []
    issues = []
    blank_rows = 0
    try:
        while True:
            line = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if len(rows) + blank_rows >= MAX_ROWS:
                raise ValueError(
                    f"{source['name']} exceeds the {MAX_ROWS:,}-row import limit."
                )
            if not cells:
                blank_rows += 1
                issues.append({"line": line, "message": "Blank CSV record."})
                continue
            if not columns:
                if len(cells) > MAX_COLUMNS:
                    raise ValueError(
                        f"{source['name']} has more than {MAX_COLUMNS} columns."
                    )
                if source["header"]:
                    columns = [cell.strip() for cell in cells]
                    if not all(columns) or len(set(columns)) != len(columns):
                        raise ValueError(
                            f"{source['name']} has missing or duplicate column names."
                        )
                    continue
                columns = [f"Column {index}" for index in range(1, len(cells) + 1)]
            valid = len(cells) == len(columns)
            if not valid:
                issues.append(
                    {
                        "line": line,
                        "message": f"Expected {len(columns)} values and found {len(cells)}. Excluded.",
                    }
                )
            elif missing := [
                column
                for column, cell in zip(columns, cells, strict=True)
                if not cell.strip()
            ]:
                issues.append(
                    {
                        "line": line,
                        "message": "Missing values in " + ", ".join(missing) + ".",
                    }
                )
            rows.append({"line": line, "values": cells, "valid": valid})
    except csv.Error as exc:
        raise ValueError(
            f"{source['name']} could not be parsed near line {reader.line_num}: {exc}."
        ) from None
    if not columns:
        raise ValueError(f"{source['name']} has no CSV columns to read.")
    return {"name": source["name"], "columns": columns, "rows": rows, "issues": issues}


def _column(value, columns):
    if value in columns:
        return columns.index(value)
    raise ValueError(f"Choose an available column for {value!r}.")


def _interpret(command, settings, tables):
    if not isinstance(command, str) or len(command) > 400:
        raise ValueError("Describe a supported operation in up to 400 characters.")
    if not command.strip():
        return settings
    for pattern, operation, fields in COMMANDS:
        match = re.fullmatch(pattern, command.strip(), re.IGNORECASE)
        if not match:
            continue
        choices = {**settings, "operation": operation}
        for field, value in zip(fields, match.groups(), strict=True):
            columns = tables[-1 if field == "right_key" else 0]["columns"]
            lookup = defaultdict(list)
            for name in columns:
                lookup[name.casefold()].append(name)
            parts = value.split(",") if field == "columns" else [value]
            names = []
            for part in parts:
                name = part.strip()
                matching = lookup[name.casefold()]
                names.append(
                    matching[0] if name not in columns and len(matching) == 1 else name
                )
            choices[field] = names if field == "columns" else names[0]
        return choices
    raise ValueError(
        "Try “select Vendor, Amount”, “count by Vendor”, “sum Amount by Vendor”, or “reconcile ID with ID”."
    )


def _settings(options, tables):
    operation = options.get("operation", "select")
    if operation not in OPERATIONS:
        raise ValueError("Choose a supported transformation.")
    columns = tables[0]["columns"]
    result = {"operation": operation}
    filter_column = options.get("filter_column", "")
    if filter_column:
        _column(filter_column, columns)
        value = options.get("filter_value", "")
        if not isinstance(value, str) or len(value) > 500:
            raise ValueError("Enter a filter value of up to 500 characters.")
        result.update(filter_column=filter_column, filter_value=value)
    if operation == "select":
        selected = options.get("columns") or columns
        if not isinstance(selected, list) or len(selected) != len(set(selected)):
            raise ValueError("Choose the output columns once each.")
        for value in selected:
            _column(value, columns)
        result["columns"] = selected
    elif operation == "reconcile":
        if len(tables) != 2:
            raise ValueError("Import a second CSV to reconcile the two inputs.")
        left, right = options.get("left_key", ""), options.get("right_key", "")
        _column(left, columns)
        _column(right, tables[1]["columns"])
        result.update(left_key=left, right_key=right)
    else:
        group = options.get("group", "")
        _column(group, columns)
        result["group"] = group
        if operation == "sum":
            measure = options.get("measure", "")
            units = options.get("units", "")
            _column(measure, columns)
            if not isinstance(units, str) or len(units.strip()) > 40:
                raise ValueError("Enter up to 40 characters for the measure's units.")
            result.update(measure=measure, units=units.strip())
    return result


def _filter(table, plan):
    valid = [row for row in table["rows"] if row["valid"]]
    if "filter_column" not in plan:
        return valid
    column = _column(plan["filter_column"], table["columns"])
    return [row for row in valid if row["values"][column] == plan["filter_value"]]


def _select(plan, table, rows):
    indices = [_column(value, table["columns"]) for value in plan["columns"]]
    return (
        plan["columns"],
        [
            {
                "values": [row["values"][column] for column in indices],
                "left": [row["line"]],
            }
            for row in rows
        ],
        [],
    )


def _groups(plan, table, rows):
    group = _column(plan["group"], table["columns"])
    summing = plan["operation"] == "sum"
    measure = _column(plan["measure"], table["columns"]) if summing else None
    by_group, issues = {}, []
    with localcontext() as context:
        context.prec = 40
        for row in rows:
            key = row["values"][group]
            value = row["values"][measure].strip() if summing else ""
            if not key.strip():
                issues.append(
                    {"line": row["line"], "message": "Missing group value. Excluded."}
                )
            elif summing and not DECIMAL.fullmatch(value):
                reason = "Missing" if not value else "Invalid decimal"
                issues.append(
                    {
                        "line": row["line"],
                        "message": f"{reason} in {plan['measure']}. Excluded from the sum.",
                    }
                )
            else:
                total, lines = by_group.setdefault(
                    key, (Decimal("0.00") if summing else 0, [])
                )
                lines.append(row["line"])
                by_group[key] = total + (Decimal(value) if summing else 1), lines
    label = f"Sum of {plan['measure']}" if summing else "Count"
    if units := plan.get("units"):
        label += f" ({units})"
    output = [
        {"values": [key, format(total, "f") if summing else str(total)], "left": refs}
        for key, (total, refs) in sorted(by_group.items())
    ]
    return [plan["group"], label], output, issues


def _index(rows, key):
    by_key, missing = defaultdict(list), []
    for row in rows:
        value = row["values"][key]
        if not value.strip():
            missing.append(row["line"])
        else:
            by_key[value].append(row["line"])
    return by_key, missing


def _reconcile(plan, left, right, rows):
    a, empty_a = _index(rows, _column(plan["left_key"], left["columns"]))
    b, empty_b = _index(
        [row for row in right["rows"] if row["valid"]],
        _column(plan["right_key"], right["columns"]),
    )
    output = []
    for key in sorted(a.keys() | b.keys()):
        first, second = a.get(key, []), b.get(key, [])
        if len(first) > 1 or len(second) > 1:
            result = "Duplicate key"
        elif not first:
            result = "Second input only"
        elif not second:
            result = "First input only"
        else:
            result = "Unique match"
        output.append(
            {
                "values": [key, result, str(len(first)), str(len(second))],
                "left": first,
                "right": second,
            }
        )
    for side, lines in (("left", empty_a), ("right", empty_b)):
        for line in lines:
            output.append(
                {
                    "values": [
                        "",
                        "Missing key",
                        "1" if side == "left" else "0",
                        "1" if side == "right" else "0",
                    ],
                    "left": [line] if side == "left" else [],
                    "right": [line] if side == "right" else [],
                }
            )
    return ["Key", "Result", "First input rows", "Second input rows"], output, []


def analyze(data, *, preview=False):
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise TypeError("Import one or two CSV inputs.")
    if not 1 <= len(data["sources"]) <= 2:
        raise ValueError("Import one or two CSV inputs.")
    sources = [_input(source) for source in data["sources"]]
    tables = [read_table(source) for source in sources]
    if preview:
        return {"tables": tables}
    title = data.get("title", "")
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 160:
        raise ValueError("Name the analysis using 1 to 160 characters.")
    settings = _settings(
        _interpret(data.get("command", ""), data.get("settings", {}), tables), tables
    )
    left = tables[0]
    rows = _filter(left, settings)
    operation = settings["operation"]
    if operation == "select":
        columns, output, issues = _select(settings, left, rows)
    elif operation == "reconcile":
        columns, output, issues = _reconcile(settings, left, tables[1], rows)
    else:
        columns, output, issues = _groups(settings, left, rows)
    return {
        "entry": {"title": title.strip(), "sources": sources, "settings": settings},
        "tables": tables,
        "columns": columns,
        "rows": output,
        "issues": issues,
        "filtered_out": sum(row["valid"] for row in left["rows"]) - len(rows),
    }


def export(result, kind):
    if kind == "json":
        return (
            "analysis.json",
            "application/json",
            json.dumps(result, ensure_ascii=False, indent=2).encode(),
        )
    if kind != "csv":
        raise ValueError("Choose a CSV result or JSON transformation record.")

    def cell(value):
        prefix = value.lstrip()
        return (
            "'" + value
            if prefix.startswith(("=", "+", "-", "@")) and not DECIMAL.fullmatch(value)
            else value
        )

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([cell(value) for value in result["columns"]])
    writer.writerows([cell(value) for value in row["values"]] for row in result["rows"])
    return "analysis.csv", "text/csv", output.getvalue().encode("utf-8")
