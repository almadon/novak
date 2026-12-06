import unittest

from novak_gateway import slim

BIG = {"name": "recall",
       "description": "Search memories.\n\nUse this tool PROACTIVELY to:\n- one\n- two",
       "inputSchema": {"$schema": "x", "type": "object", "additionalProperties": False, "required": ["query"],
                       "properties": {
                           "query": {"type": "string", "title": "Query"},
                           "tags": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}],
                                    "default": None},
                           "limit": {"type": "integer", "maximum": 9007199254740991, "minimum": 1},
                           "rerank": {"anyOf": [{"type": "object"}, {"type": "null"}], "default": None}}}}


class SlimTests(unittest.TestCase):
    def test_description_keeps_first_paragraph(self):
        self.assertEqual(slim.slim_tool(BIG, entry_name="m")["description"], "Search memories.")

    def test_long_description_cut_on_a_word(self):
        out = slim.short_description("word " * 100, 20)
        self.assertTrue(out.endswith("…") and len(out) <= 21 and " …" not in out)

    def test_schema_furniture_and_nulls_go(self):
        s = slim.slim_tool(BIG, entry_name="m")["inputSchema"]
        self.assertNotIn("$schema", s)
        self.assertNotIn("additionalProperties", s)
        self.assertEqual(s["properties"]["query"], {"type": "string"})
        self.assertEqual(s["properties"]["tags"], {"type": "array", "items": {"type": "string"}})
        self.assertEqual(s["properties"]["limit"], {"type": "integer", "minimum": 1})
        self.assertEqual(s["required"], ["query"])

    def test_tool_params_hides_optional_but_keeps_required(self):
        rules = {"m*": {"recall": ["tags"]}}
        props = slim.slim_tool(BIG, entry_name="mem", rules=rules)["inputSchema"]["properties"]
        self.assertEqual(sorted(props), ["query", "tags"])
        props = slim.slim_tool(BIG, entry_name="other", rules=rules)["inputSchema"]["properties"]
        self.assertIn("rerank", props)

    def test_original_is_not_changed(self):
        slim.slim_tool(BIG, entry_name="m", rules={"m": {"recall": []}})
        self.assertIn("$schema", BIG["inputSchema"])
        self.assertIn("rerank", BIG["inputSchema"]["properties"])

    def test_property_named_title_survives(self):
        t = {"name": "n", "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}}}
        self.assertIn("title", slim.slim_tool(t, entry_name="m")["inputSchema"]["properties"])


if __name__ == "__main__":
    unittest.main()
