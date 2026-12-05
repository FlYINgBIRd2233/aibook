from __future__ import annotations

import hashlib
import json
import unittest
import xml.etree.ElementTree as ET
import zipfile
from webapp import classification_data as cd

DOCX = next((cd.ROOT / "docs/reference/classification").glob("*1.3.3*.docx"))

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def word_text(node):
    pieces = []
    for item in node.iter():
        if item.tag == W + "t":
            pieces.append(item.text or "")
        elif item.tag == W + "tab":
            pieces.append("\\t")
        elif item.tag in (W + "br", W + "cr"):
            pieces.append("\\n")
    return "".join(pieces).strip()


def parse_docx():
    with zipfile.ZipFile(DOCX) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
        body = root.find(W + "body")
        paragraphs = []
        tables = []
        for block in body:
            if block.tag == W + "p":
                value = word_text(block)
                if value:
                    paragraphs.append(value)
            elif block.tag == W + "tbl":
                tables.append([
                    [word_text(cell) for cell in row.findall(W + "tc")]
                    for row in block.findall(W + "tr")
                ])
    return paragraphs, tables


def split_cell(value: str) -> list[str]:
    value = value.strip()
    if not value or value in ("\u2014", "-") or value.startswith("\u9700\u8981\u6839\u636e"):
        return []
    return [part.strip() for part in value.replace("\\n", "\u3001").split("\u3001") if part.strip()]


class ClassificationDictionarySyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = cd.dictionary()
        cls.paragraphs, cls.tables = parse_docx()

    def test_provenance_and_complete_docx_snapshot(self):
        self.assertEqual(self.rules["rule_version"], "1.3.3")
        self.assertEqual(self.rules["source_document"]["sha256"], hashlib.sha256(DOCX.read_bytes()).hexdigest())
        self.assertEqual(self.rules["source_document"]["path"], self.rules["source"])
        self.assertEqual(self.rules["source_tables"], self.tables)
        self.assertEqual([len(table) for table in self.tables[:3]], [13, 5, 11])
        self.assertEqual(len(self.tables), 13)

    def test_cross_platform_mappings_still_match_reference_tables(self):
        tables = self.tables
        male_platforms = {1: "qidian", 2: "fanqie", 3: "qimao"}
        male = {}
        for row in tables[0][1:]:
            male[row[0]] = {male_platforms[i]: split_cell(row[i]) for i in range(1, len(row))}
        self.assertEqual(self.rules["male"], male)

        relation_platforms = {1: "fanqie", 2: "qimao", 3: "jjwxc"}
        relations = {}
        for row in tables[1][1:]:
            item = {}
            for i in range(1, len(row)):
                raw = split_cell(row[i])
                instruction = row[i] if not raw and row[i].startswith("\u9700\u8981\u6839\u636e") else None
                item[relation_platforms[i]] = {
                    "raw_categories": raw,
                    "requires_manual_review": bool(instruction),
                    "instruction": instruction,
                }
            relations[row[0]] = item
        self.assertEqual(self.rules["female"]["relationship_source_categories"], relations)

        stories = {}
        for row in tables[2][1:]:
            stories[row[0]] = {relation_platforms[i]: split_cell(row[i]) for i in range(1, len(row))}
        retired = "\u79d1\u5e7b\u4e0e\u672b\u4e16"
        stories.pop(retired)
        stories["\u5e7b\u60f3"]["fanqie"].append("\u79d1\u5e7b\u672b\u4e16")
        self.assertEqual(self.rules["female"]["story_source_categories"], stories)

    def test_jinjiang_tag_table_and_derivative_words_are_exact(self):
        rows = self.tables[4][1:]
        expected = {row[0]: split_cell(row[1]) for row in rows}
        policy = self.rules["classification_policy"]
        expected.pop("\u79d1\u5e7b\u4e0e\u672b\u4e16")
        self.assertEqual(policy["jinjiang_story_tag_categories"], expected)
        self.assertEqual(policy["jinjiang_derivative_tags"], expected["\u884d\u751f"])


if __name__ == "__main__":
    unittest.main()
