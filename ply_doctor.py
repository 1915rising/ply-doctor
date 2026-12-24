#!/usr/bin/env python3
"""Sanity-check PLY (Stanford triangle format) mesh files.

Stdlib only. Reads the header and body of ascii, binary_little_endian,
and binary_big_endian PLY 1.0 files and reports structural problems:
bad headers, truncated bodies, wrong token counts in ascii rows,
list properties with impossible counts, and face vertex indices that
point outside the vertex element.

Usage:
    python3 ply_doctor.py FILE [FILE ...] [--json] [--strict]

Exit codes: 0 clean, 1 errors found (or warnings with --strict),
2 a file was missing, empty, or unreadable.
"""

import argparse
import json
import math
import struct
import sys

SCALAR_TYPES = {
    "char": ("b", 1), "int8": ("b", 1),
    "uchar": ("B", 1), "uint8": ("B", 1),
    "short": ("h", 2), "int16": ("h", 2),
    "ushort": ("H", 2), "uint16": ("H", 2),
    "int": ("i", 4), "int32": ("i", 4),
    "uint": ("I", 4), "uint32": ("I", 4),
    "float": ("f", 4), "float32": ("f", 4),
    "double": ("d", 8), "float64": ("d", 8),
}
FORMATS = ("ascii", "binary_little_endian", "binary_big_endian")
INDEX_PROPS = ("vertex_indices", "vertex_index")


class Problem:
    def __init__(self, level, message):
        self.level = level
        self.message = message

    def to_dict(self):
        return {"level": self.level, "message": self.message}


class Property:
    def __init__(self, name, type_name, count_type=None, item_type=None):
        self.name = name
        self.is_list = count_type is not None
        self.type = type_name
        self.count_type = count_type
        self.item_type = item_type


class Element:
    def __init__(self, name, count):
        self.name = name
        self.count = count
        self.properties = []


class Report:
    def __init__(self, path):
        self.path = path
        self.problems = []
        self.summary = {}

    def error(self, message):
        self.problems.append(Problem("error", message))

    def warn(self, message):
        self.problems.append(Problem("warning", message))

    @property
    def errors(self):
        return [p for p in self.problems if p.level == "error"]

    @property
    def warnings(self):
        return [p for p in self.problems if p.level == "warning"]

    def to_dict(self):
        return {
            "file": self.path,
            "summary": self.summary,
            "problems": [p.to_dict() for p in self.problems],
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
        }


def parse_header(raw, report):
    """Return (elements, fmt, body_bytes) or None if the header is unusable."""
    newline = raw.find(b"\n")
    if newline < 0 or raw[:newline].strip() != b"ply":
        report.error("missing 'ply' magic line")
        return None
    end = raw.find(b"end_header")
    if end < 0:
        report.error("missing end_header line")
        return None
    body_start = end + len(b"end_header")
    if raw[body_start:body_start + 1] == b"\r":
        body_start += 1
    if raw[body_start:body_start + 1] == b"\n":
        body_start += 1
    header_text = raw[:end].decode("ascii", "replace")
    fmt = None
    elements = []
    current = None
    seen_names = set()
    for line in header_text.splitlines()[1:]:
        parts = line.split()
        if not parts:
            continue
        keyword = parts[0]
        if keyword in ("comment", "obj_info"):
            continue
        if keyword == "format":
            if len(parts) != 3:
                report.error(f"malformed format line: {line.strip()!r}")
                return None
            if parts[1] not in FORMATS:
                report.error(f"unsupported format: {parts[1]!r}")
                return None
            if parts[2] != "1.0":
                report.warn(f"unusual PLY version: {parts[2]!r}")
            fmt = parts[1]
        elif keyword == "element":
            if len(parts) != 3:
                report.error(f"malformed element line: {line.strip()!r}")
                return None
            try:
                count = int(parts[2])
            except ValueError:
                report.error(f"element count is not an integer: {line.strip()!r}")
                return None
            if count < 0:
                report.error(f"element {parts[1]!r} has a negative count")
                return None
            if parts[1] in seen_names:
                report.error(f"duplicate element name: {parts[1]!r}")
                return None
            seen_names.add(parts[1])
            current = Element(parts[1], count)
            elements.append(current)
        elif keyword == "property":
            if current is None:
                report.error("property line before any element line")
                return None
            if len(parts) >= 2 and parts[1] == "list":
                if len(parts) != 5:
                    report.error(f"malformed list property line: {line.strip()!r}")
                    return None
                if parts[2] not in SCALAR_TYPES or parts[3] not in SCALAR_TYPES:
                    report.error(f"unknown list property type: {line.strip()!r}")
                    return None
                if SCALAR_TYPES[parts[2]][0] in "fd":
                    report.error(f"list count type must be an integer type: {line.strip()!r}")
                    return None
                current.properties.append(Property(parts[4], None, parts[2], parts[3]))
            else:
                if len(parts) != 3:
                    report.error(f"malformed property line: {line.strip()!r}")
                    return None
                if parts[1] not in SCALAR_TYPES:
                    report.error(f"unknown property type: {line.strip()!r}")
                    return None
                current.properties.append(Property(parts[2], parts[1]))
        else:
            report.warn(f"unrecognized header line: {line.strip()!r}")
    if fmt is None:
        report.error("missing format line")
        return None
    if not elements:
        report.error("header declares no elements")
        return None
    return elements, fmt, raw[body_start:]


def check_ascii_body(elements, body, report, vertex_count, face_rows):
    text = body.decode("ascii", "replace")
    tokens = text.split()
    pos = 0
    total = len(tokens)
    for element in elements:
        for row in range(element.count):
            values = {}
            for prop in element.properties:
                if prop.is_list:
                    if pos >= total:
                        report.error(
                            f"body ends early in element {element.name!r} row {row}")
                        return
                    try:
                        n = int(tokens[pos])
                    except ValueError:
                        report.error(
                            f"element {element.name!r} row {row}: list count "
                            f"{tokens[pos]!r} for {prop.name!r} is not an integer")
                        return
                    pos += 1
                    if n < 0:
                        report.error(
                            f"element {element.name!r} row {row}: negative list "
                            f"count {n} for {prop.name!r}")
                        return
                    if pos + n > total:
                        report.error(
                            f"element {element.name!r} row {row}: list {prop.name!r} "
                            f"claims {n} items but the body ends early")
                        return
                    items = tokens[pos:pos + n]
                    pos += n
                    values[prop.name] = items
                    if prop.item_type and SCALAR_TYPES[prop.item_type][0] not in "fd":
                        for tok in items:
                            try:
                                int(tok)
                            except ValueError:
                                report.error(
                                    f"element {element.name!r} row {row}: list item "
                                    f"{tok!r} for {prop.name!r} is not an integer")
                                return
                    elif prop.item_type:
                        for tok in items:
                            try:
                                float(tok)
                            except ValueError:
                                report.error(
                                    f"element {element.name!r} row {row}: list item "
                                    f"{tok!r} for {prop.name!r} is not a number")
                                return
                else:
                    if pos >= total:
                        report.error(
                            f"body ends early in element {element.name!r} row {row}")
                        return
                    tok = tokens[pos]
                    pos += 1
                    if SCALAR_TYPES[prop.type][0] in "fd":
                        try:
                            value = float(tok)
                        except ValueError:
                            report.error(
                                f"element {element.name!r} row {row}: value {tok!r} "
                                f"for {prop.name!r} is not a number")
                            return
                        if not math.isfinite(value):
                            report.warn(
                                f"element {element.name!r} row {row}: non-finite "
                                f"value for {prop.name!r}")
                    else:
                        try:
                            int(tok)
                        except ValueError:
                            report.error(
                                f"element {element.name!r} row {row}: value {tok!r} "
                                f"for {prop.name!r} is not an integer")
                            return
                    values[prop.name] = tok
            if element.name == "face":
                face_rows.append(values)
    if pos < total:
        report.warn(f"{total - pos} extra token(s) after the declared elements")


def check_binary_body(elements, body, report, endian, face_rows):
    offset = 0
    size = len(body)
    for element in elements:
        row_struct = []
        fixed = 0
        has_list = False
        for prop in element.properties:
            if prop.is_list:
                has_list = True
            else:
                fixed += SCALAR_TYPES[prop.type][1]
        if not has_list:
            needed = fixed * element.count
            if offset + needed > size:
                report.error(
                    f"body ends early in element {element.name!r}: needs "
                    f"{needed} bytes, {max(size - offset, 0)} left")
                return
            if element.name == "face":
                report.error("face element has no list property to check")
                return
            float_props = [p for p in element.properties
                           if p.type in ("float", "float32", "double", "float64")]
            if float_props:
                for row in range(element.count):
                    pos = offset + row * fixed
                    for prop in element.properties:
                        fmt, prop_size = SCALAR_TYPES[prop.type]
                        if prop in float_props:
                            (value,) = struct.unpack_from(endian + fmt, body, pos)
                            if not math.isfinite(value):
                                report.warn(
                                    f"element {element.name!r} row {row}: "
                                    f"non-finite value for {prop.name!r}")
                        pos += prop_size
            offset += needed
            continue
        for row in range(element.count):
            values = {}
            for prop in element.properties:
                if prop.is_list:
                    count_fmt, count_size = SCALAR_TYPES[prop.count_type]
                    if offset + count_size > size:
                        report.error(
                            f"body ends early in element {element.name!r} row {row}")
                        return
                    (n,) = struct.unpack_from(endian + count_fmt, body, offset)
                    offset += count_size
                    if n < 0:
                        report.error(
                            f"element {element.name!r} row {row}: negative list "
                            f"count {n} for {prop.name!r}")
                        return
                    item_fmt, item_size = SCALAR_TYPES[prop.item_type]
                    if offset + n * item_size > size:
                        report.error(
                            f"element {element.name!r} row {row}: list {prop.name!r} "
                            f"claims {n} items but the body ends early")
                        return
                    if element.name == "face" and prop.name in INDEX_PROPS:
                        items = struct.unpack_from(
                            endian + str(n) + item_fmt, body, offset) if n else ()
                        values[prop.name] = [str(v) for v in items]
                    offset += n * item_size
                else:
                    fmt, prop_size = SCALAR_TYPES[prop.type]
                    if offset + prop_size > size:
                        report.error(
                            f"body ends early in element {element.name!r} row {row}")
                        return
                    if prop.type in ("float", "float32", "double", "float64"):
                        (value,) = struct.unpack_from(endian + fmt, body, offset)
                        if not math.isfinite(value):
                            report.warn(
                                f"element {element.name!r} row {row}: non-finite "
                                f"value for {prop.name!r}")
                    offset += prop_size
            if element.name == "face":
                face_rows.append(values)
    if offset < size:
        report.warn(f"{size - offset} extra byte(s) after the declared elements")


def check_faces(report, face_rows, vertex_count):
    if vertex_count is None:
        return
    used = set()
    for row, values in enumerate(face_rows):
        indices = None
        for name in INDEX_PROPS:
            if name in values:
                indices = values[name]
                break
        if indices is None:
            continue
        if len(indices) < 3:
            report.error(f"face row {row} has only {len(indices)} vertices")
            continue
        if len(indices) > 3:
            report.warn(f"face row {row} is not a triangle ({len(indices)} vertices)")
        if len(set(indices)) != len(indices):
            report.error(f"face row {row} repeats a vertex index")
        for tok in indices:
            idx = int(tok)
            used.add(idx)
            if idx < 0 or idx >= vertex_count:
                report.error(
                    f"face row {row} references vertex {idx}, "
                    f"outside 0 to {vertex_count - 1}")
    unused = vertex_count - len([u for u in used if 0 <= u < vertex_count])
    if face_rows and unused:
        report.warn(f"{unused} vertex(es) not referenced by any face")


def check_file(path):
    report = Report(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        report.error(f"cannot read file: {exc}")
        report.summary["unreadable"] = True
        return report
    if not raw:
        report.error("file is empty")
        report.summary["unreadable"] = True
        return report
    parsed = parse_header(raw, report)
    if parsed is None:
        return report
    elements, fmt, body = parsed
    report.summary["format"] = fmt
    report.summary["elements"] = {e.name: e.count for e in elements}
    vertex_count = None
    for element in elements:
        if element.name == "vertex":
            vertex_count = element.count
        if element.count == 0:
            report.warn(f"element {element.name!r} declares 0 rows")
    face_rows = []
    if fmt == "ascii":
        check_ascii_body(elements, body, report, vertex_count, face_rows)
    else:
        endian = "<" if fmt == "binary_little_endian" else ">"
        check_binary_body(elements, body, report, endian, face_rows)
    if not report.errors:
        check_faces(report, face_rows, vertex_count)
    report.summary["faces_checked"] = len(face_rows)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Sanity-check PLY mesh files (header, body, face indices).")
    parser.add_argument("files", nargs="+", help="PLY files to check")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--strict", action="store_true",
                        help="treat warnings as failures")
    args = parser.parse_args(argv)

    reports = [check_file(path) for path in args.files]
    exit_code = 0
    for report in reports:
        if report.summary.get("unreadable"):
            exit_code = 2
        elif report.errors or (args.strict and report.warnings):
            exit_code = max(exit_code, 1) if exit_code != 2 else 2
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2))
    else:
        for report in reports:
            print(f"{report.path}:")
            for key, value in report.summary.items():
                if key != "unreadable":
                    print(f"  {key}: {value}")
            for problem in report.problems:
                print(f"  {problem.level}: {problem.message}")
            if not report.problems:
                print("  ok")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
