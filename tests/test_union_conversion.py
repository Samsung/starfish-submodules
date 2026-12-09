"""Run with python3 -m unittest discover -s tests (requires Jinja2)."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import starfish_code_generator as generator


def render_union(name, members):
    env = Environment(loader=FileSystemLoader(str(ROOT / "scripts/templates")),
                      trim_blocks=True, lstrip_blocks=True)
    for filter_name, function in {
        "assert_true": "filter_assert_true",
        "assert_false": "filter_assert_false",
        "to_arg_syntax": "filter_to_argument_syntax",
        "first_word_capitalize": "filter_first_word_capitalize",
        "to_h_path": "filter_to_header_path",
        "to_union_h_path": "filter_to_union_header_path",
        "digit": "filter_digit",
    }.items():
        env.filters[filter_name] = getattr(generator, function)
    for global_name in ("NON_NULLABLE_TYPE_KINDS", "STRING_TYPE_KINDS",
                        "POINTER_TYPE_KINDS", "STRONG_TYPE_KINDS",
                        "NUMBER_TYPE_NAMES", "STRICT_MODE", "HAS_SEQUENCE_TYPE_KINDS"):
        env.globals[global_name.lower()] = getattr(generator, global_name)
    data = [{"kind": kind, "name": member, "nullable": False, "flags": [],
             "exposed": []} for kind, member in members]
    return env.get_template("base_union.cpp").render(
        name=name, data=data, flags=[], include_paths=[], used_unions=[],
        args=SimpleNamespace(exposed="Window"))


def converter_fallback(source, name):
    # The statement the converter reaches when no member matched.
    body = source.split(name + " to" + name + "FromValueRef(", 1)[1]
    body = body.split("\n}\n", 1)[0]
    return body.strip().splitlines()[-1].strip()


class UnionConversionTest(unittest.TestCase):
    def test_unmatched_value_converts_to_string_member(self):
        # A URL object passed as RequestInfo must become a string, not an empty
        # union; https://webidl.spec.whatwg.org/#es-union
        name = "BooleanOrUSVString"
        source = render_union(name, [("PrimitiveType", "boolean"),
                                     ("StringType", "USVString")])
        self.assertEqual(converter_fallback(source, name),
                         "return " + name + "::createUSVString("
                         "toBrowserString(state, from));")

    def test_union_without_string_member_stays_empty(self):
        name = "BooleanOrLong"
        source = render_union(name, [("PrimitiveType", "boolean"),
                                     ("PrimitiveType", "long")])
        self.assertEqual(converter_fallback(source, name),
                         "return " + name + "();")


if __name__ == "__main__":
    unittest.main()
