import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ply_doctor


def write(tmp, name, data):
    path = os.path.join(tmp, name)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode) as fh:
        fh.write(data)
    return path


ASCII_TRIANGLE = """ply
format ascii 1.0
element vertex 3
property float x
property float y
property float z
element face 1
property list uchar int vertex_indices
end_header
0 0 0
1 0 0
0 1 0
3 0 1 2
"""


def binary_triangle(endian, fmt_name):
    header = (
        "ply\n"
        f"format {fmt_name} 1.0\n"
        "element vertex 3\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "element face 1\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    ).encode("ascii")
    body = b""
    for x, y, z in [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]:
        body += struct.pack(endian + "fff", x, y, z)
    body += struct.pack(endian + "Biii", 3, 0, 1, 2)
    return header + body


class PlyDoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def check(self, data, name="mesh.ply"):
        return ply_doctor.check_file(write(self.tmp, name, data))

    def messages(self, report, level="error"):
        return [p.message for p in report.problems if p.level == level]

    def test_ascii_triangle_is_clean(self):
        report = self.check(ASCII_TRIANGLE)
        self.assertEqual(report.problems, [])
        self.assertEqual(report.summary["elements"], {"vertex": 3, "face": 1})

    def test_binary_little_endian_is_clean(self):
        report = self.check(binary_triangle("<", "binary_little_endian"))
        self.assertEqual(report.problems, [])

    def test_binary_big_endian_is_clean(self):
        report = self.check(binary_triangle(">", "binary_big_endian"))
        self.assertEqual(report.problems, [])

    def test_missing_magic(self):
        report = self.check("not a ply file\n")
        self.assertTrue(any("magic" in m for m in self.messages(report)))

    def test_missing_end_header(self):
        report = self.check("ply\nformat ascii 1.0\n")
        self.assertTrue(any("end_header" in m for m in self.messages(report)))

    def test_unsupported_format(self):
        report = self.check(ASCII_TRIANGLE.replace("ascii", "binary_middle_endian"))
        self.assertTrue(any("unsupported format" in m for m in self.messages(report)))

    def test_unknown_property_type(self):
        report = self.check(ASCII_TRIANGLE.replace("float x", "weird x"))
        self.assertTrue(any("unknown property type" in m for m in self.messages(report)))

    def test_duplicate_element(self):
        bad = ASCII_TRIANGLE.replace(
            "element face 1", "element vertex 1\nproperty float w\nelement face 1")
        report = self.check(bad)
        self.assertTrue(any("duplicate element" in m for m in self.messages(report)))

    def test_negative_element_count(self):
        report = self.check(ASCII_TRIANGLE.replace("element vertex 3", "element vertex -1"))
        self.assertTrue(any("negative count" in m for m in self.messages(report)))

    def test_face_index_out_of_range(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "3 0 1 3"))
        self.assertTrue(any("outside 0 to 2" in m for m in self.messages(report)))

    def test_face_index_negative(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "3 0 1 -1"))
        self.assertTrue(any("outside 0 to 2" in m for m in self.messages(report)))

    def test_face_too_few_vertices(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "2 0 1"))
        self.assertTrue(any("only 2 vertices" in m for m in self.messages(report)))

    def test_face_repeats_vertex(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "3 0 1 1"))
        self.assertTrue(any("repeats a vertex" in m for m in self.messages(report)))

    def test_quad_face_warns_not_triangle(self):
        quad = ASCII_TRIANGLE.replace("element vertex 3", "element vertex 4")
        quad = quad.replace("0 1 0\n", "0 1 0\n1 1 0\n").replace("3 0 1 2", "4 0 1 2 3")
        report = self.check(quad)
        self.assertEqual(self.messages(report), [])
        self.assertTrue(any("not a triangle" in m for m in self.messages(report, "warning")))

    def test_unused_vertex_warns(self):
        bad = ASCII_TRIANGLE.replace("element vertex 3", "element vertex 4")
        bad = bad.replace("0 1 0\n", "0 1 0\n1 1 0\n")
        report = self.check(bad)
        self.assertTrue(any("not referenced" in m for m in self.messages(report, "warning")))

    def test_ascii_body_ends_early(self):
        report = self.check(ASCII_TRIANGLE.replace("0 1 0\n", ""))
        self.assertTrue(any("ends early" in m for m in self.messages(report)))

    def test_ascii_wrong_token_type(self):
        report = self.check(ASCII_TRIANGLE.replace("1 0 0", "one 0 0"))
        self.assertTrue(any("not a number" in m for m in self.messages(report)))

    def test_ascii_extra_tokens_warn(self):
        report = self.check(ASCII_TRIANGLE + "99\n")
        self.assertTrue(any("extra token" in m for m in self.messages(report, "warning")))

    def test_ascii_list_count_not_integer(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "x 0 1 2"))
        self.assertTrue(any("list count" in m for m in self.messages(report)))

    def test_ascii_list_overruns_body(self):
        report = self.check(ASCII_TRIANGLE.replace("3 0 1 2", "9 0 1 2"))
        self.assertTrue(any("ends early" in m for m in self.messages(report)))

    def test_binary_body_truncated(self):
        data = binary_triangle("<", "binary_little_endian")[:-4]
        report = self.check(data)
        self.assertTrue(any("ends early" in m for m in self.messages(report)))

    def test_binary_extra_bytes_warn(self):
        data = binary_triangle("<", "binary_little_endian") + b"junk"
        report = self.check(data)
        self.assertTrue(any("extra byte" in m for m in self.messages(report, "warning")))

    def test_binary_face_index_out_of_range(self):
        data = binary_triangle("<", "binary_little_endian")
        data = data[:-4] + struct.pack("<i", 7)
        report = self.check(data)
        self.assertTrue(any("outside 0 to 2" in m for m in self.messages(report)))

    def test_nonfinite_ascii_warns(self):
        report = self.check(ASCII_TRIANGLE.replace("1 0 0", "nan 0 0"))
        self.assertTrue(any("non-finite" in m for m in self.messages(report, "warning")))

    def test_nonfinite_binary_warns(self):
        data = binary_triangle("<", "binary_little_endian")
        head, _, _ = data.partition(b"end_header\n")
        body = data[len(head) + len(b"end_header\n"):]
        body = struct.pack("<f", float("inf")) + body[4:]
        report = self.check(head + b"end_header\n" + body)
        self.assertTrue(any("non-finite" in m for m in self.messages(report, "warning")))

    def test_empty_file_is_unreadable(self):
        report = self.check(b"")
        self.assertTrue(report.summary.get("unreadable"))

    def test_missing_file_exit_2(self):
        code = ply_doctor.main([os.path.join(self.tmp, "nope.ply")])
        self.assertEqual(code, 2)

    def test_clean_file_exit_0(self):
        path = write(self.tmp, "ok.ply", ASCII_TRIANGLE)
        self.assertEqual(ply_doctor.main([path]), 0)

    def test_error_file_exit_1(self):
        path = write(self.tmp, "bad.ply", ASCII_TRIANGLE.replace("3 0 1 2", "3 0 1 9"))
        self.assertEqual(ply_doctor.main([path]), 1)

    def test_strict_turns_warnings_into_exit_1(self):
        path = write(self.tmp, "warn.ply", ASCII_TRIANGLE + "99\n")
        self.assertEqual(ply_doctor.main([path]), 0)
        self.assertEqual(ply_doctor.main(["--strict", path]), 1)

    def test_json_output(self):
        import io
        from contextlib import redirect_stdout
        path = write(self.tmp, "ok.ply", ASCII_TRIANGLE)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ply_doctor.main(["--json", path])
        self.assertEqual(code, 0)
        self.assertIn('"error_count": 0', buf.getvalue())

    def test_vertex_index_alias(self):
        report = self.check(ASCII_TRIANGLE.replace("vertex_indices", "vertex_index"))
        self.assertEqual(report.problems, [])

    def test_comment_and_obj_info_ignored(self):
        data = ASCII_TRIANGLE.replace(
            "format ascii 1.0", "format ascii 1.0\ncomment made somewhere\nobj_info notes")
        report = self.check(data)
        self.assertEqual(report.problems, [])


if __name__ == "__main__":
    unittest.main()
