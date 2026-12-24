# ply-doctor

A stdlib-only Python CLI that sanity-checks PLY (Stanford triangle format) mesh files before they go into a converter, a slicer, or a game engine import.

PLY files arrive from scanners, photogrammetry tools, and AI mesh generators, and their failure modes are quiet ones: a binary body truncated by a bad export, a face that points at a vertex that does not exist, an ascii row with the wrong number of values. Most importers either crash on these or silently drop geometry. ply-doctor reads the file the way the spec lays it out and names the problem first.

## Usage

```sh
python3 ply_doctor.py mesh.ply
python3 ply_doctor.py a.ply b.ply --json
python3 ply_doctor.py mesh.ply --strict
```

Exit codes:

- `0`: clean (warnings allowed unless `--strict` is given)
- `1`: errors found, or warnings with `--strict`
- `2`: a file was missing, empty, or unreadable

## What it checks

Header:

- `ply` magic line and an `end_header` line
- a valid `format` line: `ascii`, `binary_little_endian`, or `binary_big_endian`, version 1.0
- element counts that are non-negative integers, no duplicate element names
- property types from the PLY type set, list properties with an integer count type

Body, for all three formats:

- the body does not end early inside any element or row
- ascii values parse as the declared type (integer properties reject float or text tokens)
- list counts are non-negative and the claimed items are actually present
- float and double values are finite (a NaN or infinity is a warning)
- extra tokens or bytes after the declared elements are a warning

Faces and vertices, when the file has a `vertex` element and a `face` element with a `vertex_indices` or `vertex_index` list:

- every face has at least 3 vertices
- no face repeats a vertex index
- every referenced index is inside `0` to `vertex count - 1`
- non-triangle faces and vertices no face references are warnings

The report prints per-element row counts, how many face rows were checked, and every problem with its level. `--json` prints the same report as JSON.

## Tests

```sh
python3 -m unittest discover -s tests
```

33 tests, stdlib `unittest` only. The fixtures cover clean ascii and binary (little and big endian) triangles, header defects, truncated bodies in both encodings, out-of-range and repeated face indices, non-finite values, and the exit-code contract.

## Tested envelope

Verified against synthetic fixtures built by the test suite: single-vertex-element meshes with one face element, scalar and list properties, and all three PLY 1.0 encodings. It is a structural checker, not a geometry checker: it does not test manifoldness, winding, self-intersection, or whether normals agree with the faces, and it does not repair anything. Files with several list-bearing elements are walked in header order, but the face index checks only apply to an element literally named `face` referencing an element literally named `vertex`, which is the standard PLY mesh layout.

## License

MIT
