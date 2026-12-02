"""Regression coverage for converting old page access settings."""
import unittest

from sqlalchemy import JSON, Column, Integer, MetaData, String, Table, create_engine, select

from app.page_mode_upgrade import access_roles, upgrade_page_modes


class PageModeUpgradeTest(unittest.TestCase):
    def test_existing_rules_are_converted_once_and_other_rules_are_preserved(self):
        engine = create_engine("sqlite://")
        metadata = MetaData()
        Table("access_roles", metadata, Column("code", String, primary_key=True),
              Column("revision", Integer), Column("page_modes", JSON))
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(access_roles.insert(), [
                {"code": "admin", "revision": 3, "page_modes": {}},
                {"code": "observer", "revision": 7, "page_modes": {
                    "/dashboard": "link", "custom:news": "link",
                    "/reports": "closed", "/audit": "menu",
                }},
                {"code": "untouched", "revision": 2, "page_modes": {"/reports": "closed"}},
            ])
            upgrade_page_modes(connection)
            upgrade_page_modes(connection)
            roles = {row.code: row for row in connection.execute(select(access_roles))}
            self.assertEqual(roles["observer"].page_modes, {
                "/dashboard": "menu", "custom:news": "menu",
                "/reports": "closed", "/audit": "menu",
            })
            self.assertEqual(roles["observer"].revision, 8)
            self.assertEqual(roles["untouched"].revision, 2)
            self.assertEqual(roles["admin"].revision, 3)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
