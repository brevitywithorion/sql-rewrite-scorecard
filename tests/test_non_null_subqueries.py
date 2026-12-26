# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for Rule 1 subqueries whose projection can never return NULL."""

from __future__ import annotations

import unittest

from schema_gate import scan_sql_text

from tests._helpers import fetch_rows, load_db


class TestNonNullSubqueryTargets(unittest.TestCase):
    def _scan_one(self, ddl: list[str], sql: str):
        conn = load_db(ddl)
        try:
            findings = scan_sql_text(conn, sql)
            self.assertEqual(len(findings), 1, f"expected 1 finding for {sql!r}, got {findings!r}")
            return findings[0]
        finally:
            conn.close()

    def test_non_null_constant_subqueries_are_allowed(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT NOT NULL);",
            "INSERT INTO l VALUES (1), (2), (3);",
            "CREATE TABLE r (y INT);",
            "INSERT INTO r VALUES (2), (NULL);",
        ]
        for expr in ("1", "-1", "'a'", "TRUE", "FALSE", "(1)"):
            finding = self._scan_one(ddl, f"SELECT x FROM l WHERE x NOT IN (SELECT {expr} FROM r)")
            self.assertTrue(finding.allowed, f"{expr} should be allowed: {finding.reason}")

    def test_count_star_subquery_is_allowed_even_on_empty_table(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT NOT NULL);",
            "INSERT INTO l VALUES (0), (1);",
            "CREATE TABLE r (y INT);",
        ]
        sql = "SELECT x FROM l WHERE x NOT IN (SELECT COUNT(*) FROM r)"
        conn = load_db(ddl)
        try:
            findings = scan_sql_text(conn, sql)
            self.assertEqual(len(findings), 1)
            self.assertTrue(findings[0].allowed, findings[0].reason)
            not_exists = (
                "SELECT x FROM l WHERE NOT EXISTS "
                "(SELECT 1 FROM (SELECT COUNT(*) AS c FROM r) q WHERE q.c = l.x)"
            )
            self.assertEqual(fetch_rows(conn, sql), fetch_rows(conn, not_exists))
        finally:
            conn.close()

    def test_coalesce_with_constant_last_arg_is_allowed(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT NOT NULL);",
            "INSERT INTO l VALUES (0), (1), (2);",
            "CREATE TABLE r (y INT);",
            "INSERT INTO r VALUES (2), (NULL);",
        ]
        sql = "SELECT x FROM l WHERE x NOT IN (SELECT COALESCE(y, 0) FROM r)"
        finding = self._scan_one(ddl, sql)
        self.assertTrue(finding.allowed, finding.reason)

    def test_null_literal_max_and_nullable_coalesce_stay_blocked(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT NOT NULL);",
            "CREATE TABLE r (y INT, z INT);",
        ]
        for expr in ("NULL", "MAX(y)", "COALESCE(y, NULL)", "COALESCE(y, z)"):
            finding = self._scan_one(ddl, f"SELECT x FROM l WHERE x NOT IN (SELECT {expr} FROM r)")
            self.assertFalse(finding.allowed, f"{expr} must stay blocked")

    def test_nullable_or_outer_joined_lhs_stays_blocked(self) -> None:
        ddl = [
            "CREATE TABLE s (id INT NOT NULL);",
            "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL);",
            "CREATE TABLE l (x INT);",
            "CREATE TABLE r (y INT);",
        ]
        f1 = self._scan_one(ddl, "SELECT x FROM l WHERE x NOT IN (SELECT 1 FROM r)")
        self.assertFalse(f1.allowed)
        f2 = self._scan_one(
            ddl,
            "SELECT s.id FROM s LEFT JOIN m ON s.id = m.id WHERE m.x NOT IN (SELECT COUNT(*) FROM r)",
        )
        self.assertFalse(f2.allowed)

    def test_union_with_nullable_branch_stays_blocked(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT NOT NULL);",
            "CREATE TABLE r (y INT);",
        ]
        finding = self._scan_one(
            ddl,
            "SELECT x FROM l WHERE x NOT IN (SELECT 1 FROM r UNION ALL SELECT y FROM r)",
        )
        self.assertFalse(finding.allowed)

    def test_guarded_nullable_outer_with_coalesce_constant_is_allowed(self) -> None:
        ddl = [
            "CREATE TABLE l (x INT);",
            "CREATE TABLE r (y INT);",
        ]
        finding = self._scan_one(
            ddl,
            "SELECT x FROM l WHERE NOT (x IN (SELECT COALESCE(y, 0) FROM r) AND x IS NOT NULL)",
        )
        self.assertTrue(finding.allowed, finding.reason)

    def test_non_binary_outer_collation_stays_blocked(self) -> None:
        ddl = [
            "CREATE TABLE l (x TEXT NOT NULL COLLATE NOCASE);",
            "CREATE TABLE r (y TEXT);",
        ]
        finding = self._scan_one(ddl, "SELECT x FROM l WHERE x NOT IN (SELECT 'a' FROM r)")
        self.assertFalse(finding.allowed)
