import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import data_lab
from desk import Desk

PURCHASES = "ID,Vendor,Amount\r\n1,A,10.00\r\n2,A,15.00\r\n3,B,15.00\r\n"


def input_csv(text, name="purchases.csv", **settings):
    return {"name": name, "text": text, **settings}


def analysis(text=PURCHASES, **changes):
    return {"title": "Purchase checks", "sources": [input_csv(text)], **changes}


class DataLabTest(unittest.TestCase):
    def test_decimal_totals_and_export_match_the_source_lines(self):
        result = data_lab.analyze(
            analysis(command="sum amount by vendor", settings={"units": "USD"})
        )
        self.assertEqual(result["columns"], ["Vendor", "Sum of Amount (USD)"])
        self.assertEqual(
            result["rows"],
            [
                {"values": ["A", "25.00"], "left": [2, 3]},
                {"values": ["B", "15.00"], "left": [4]},
            ],
        )
        _, mime, content = data_lab.export(result, "csv")
        self.assertEqual(mime, "text/csv")
        self.assertEqual(
            list(csv.reader(io.StringIO(content.decode()))),
            [
                ["Vendor", "Sum of Amount (USD)"],
                ["A", "25.00"],
                ["B", "15.00"],
            ],
        )
        _, _, receipt = data_lab.export(result, "json")
        recorded = json.loads(receipt)
        self.assertEqual(recorded["entry"]["sources"][0]["text"], PURCHASES)
        self.assertEqual(data_lab.analyze(recorded["entry"])["rows"], result["rows"])

    def test_invalid_missing_and_malformed_values_remain_visible(self):
        data = analysis(
            "Vendor,Amount,Type\nA,0.10,keep\nA,0.20,keep\nA,,keep\nA,n/a,keep\n"
            "B,99,drop\nC,10,drop,extra\n,5,keep\n",
            settings={
                "operation": "sum",
                "group": "Vendor",
                "measure": "Amount",
                "filter_column": "Type",
                "filter_value": "keep",
            },
        )
        result = data_lab.analyze(data)
        self.assertEqual(result["rows"], [{"values": ["A", "0.30"], "left": [2, 3]}])
        self.assertEqual(result["filtered_out"], 1)
        self.assertFalse(result["tables"][0]["rows"][5]["valid"])
        self.assertEqual(
            [item["line"] for item in result["tables"][0]["issues"]], [4, 7, 8]
        )
        self.assertEqual([item["line"] for item in result["issues"]], [4, 5, 8])
        self.assertIn("Invalid decimal", result["issues"][1]["message"])

    def test_reconciliation_keeps_all_duplicate_unmatched_and_missing_key_rows(self):
        data = {
            "title": "Reconcile orders",
            "sources": [
                input_csv("\ufeffPurchase;Value\n1;A\n1;B\n2;C\n4;D\n;", delimiter=";"),
                input_csv(
                    "1\tW\n1\tX\n2\tY\n3\tZ\n\t?",
                    name="shipments.tsv",
                    delimiter="\t",
                    header=False,
                ),
            ],
            "command": "reconcile Purchase with Column 1",
        }
        result = data_lab.analyze(data)
        self.assertEqual(result["tables"][1]["columns"], ["Column 1", "Column 2"])
        self.assertEqual(
            result["rows"],
            [
                {
                    "values": ["1", "Duplicate key", "2", "2"],
                    "left": [2, 3],
                    "right": [1, 2],
                },
                {"values": ["2", "Unique match", "1", "1"], "left": [4], "right": [3]},
                {
                    "values": ["3", "Second input only", "0", "1"],
                    "left": [],
                    "right": [4],
                },
                {
                    "values": ["4", "First input only", "1", "0"],
                    "left": [5],
                    "right": [],
                },
                {"values": ["", "Missing key", "1", "0"], "left": [6], "right": []},
                {"values": ["", "Missing key", "0", "1"], "left": [], "right": [5]},
            ],
        )

    def test_import_limits_bad_quoting_and_unsupported_commands_fail_explicitly(self):
        for text, message in (
            ("A,A\n1,2", "missing or duplicate column names"),
            ('A,B\n1,"never closed', "could not be parsed near line"),
            ("A\n" + "1\n" * (data_lab.MAX_ROWS + 1), "row import limit"),
            ("A\n" + "a" * data_lab.MAX_FILE_BYTES, "byte import limit"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                data_lab.analyze(analysis(text))
        with self.assertRaisesRegex(ValueError, "Try"):
            data_lab.analyze(
                analysis(command="generate and execute a custom Python program")
            )

    def test_local_versions_keep_inputs_and_export_specific_reviewed_results(self):
        with tempfile.TemporaryDirectory() as root:
            desk = Desk(Path(root), mode="workspace")
            self.assertEqual(desk.state()["accounts"], {})
            sum_result = desk.analysis_action(
                {
                    "action": "save",
                    "data": analysis(command="sum Amount by Vendor"),
                }
            )
            identity = sum_result["id"]
            count_result = desk.analysis_action(
                {
                    "action": "save",
                    "id": identity,
                    "revision": 1,
                    "data": analysis(command="count by Vendor"),
                }
            )
            self.assertEqual(count_result["revision"], 2)
            reopened = Desk(Path(root), mode="workspace")
            current = reopened.analysis_records(identity)
            prior = reopened.analysis_records(identity, revision=1)
            self.assertEqual(current["entry"]["sources"][0]["text"], PURCHASES)
            self.assertEqual(
                [row["values"] for row in current["rows"]], [["A", "2"], ["B", "1"]]
            )
            self.assertEqual(
                [row["values"] for row in prior["rows"]],
                [["A", "25.00"], ["B", "15.00"]],
            )
            with self.assertRaisesRegex(ValueError, "record changed"):
                reopened.analysis_action(
                    {
                        "action": "save",
                        "id": identity,
                        "revision": 1,
                        "data": analysis(),
                    }
                )
            self.assertEqual(reopened.state()["outbox"], [])
