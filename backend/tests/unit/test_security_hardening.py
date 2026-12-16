"""Regression tests for security hardening: SQL guard, filesystem sandbox, verify guard."""
import pytest

from app.api import verify as verify_module
from app.tools.filesystem import FilesystemTool
from app.tools.sql_tool import MAX_ROWS, validate_sql
from app.utils.errors import ValidationError


class TestSqlTableAllowlist:
    """Only the five business tables are reachable through the SQL tool."""

    def test_business_select_allowed(self):
        out = validate_sql("SELECT name, budget FROM departments")
        assert out.startswith("SELECT name, budget FROM departments")
        assert out.endswith(f"LIMIT {MAX_ROWS}")

    def test_schema_qualified_public_allowed(self):
        assert validate_sql("SELECT * FROM public.departments LIMIT 5").endswith("LIMIT 5")

    def test_join_and_subquery_over_business_tables_allowed(self):
        validate_sql(
            "SELECT d.name, e.full_name FROM departments d "
            "JOIN employees e ON e.department_id = d.id LIMIT 20"
        )
        validate_sql(
            "SELECT * FROM departments WHERE id IN "
            "(SELECT department_id FROM projects) LIMIT 5"
        )

    def test_extract_from_expression_not_mistaken_for_table(self):
        validate_sql("SELECT EXTRACT(YEAR FROM hired_on) FROM employees LIMIT 10")

    def test_literals_with_keywords_allowed(self):
        validate_sql("SELECT * FROM departments WHERE name = 'with drop table' LIMIT 1")

    def test_quoted_keyword_alias_cannot_hide_table(self):
        with pytest.raises(ValidationError):
            validate_sql('SELECT * FROM departments "where", secret_table')
        # A quoted reserved word used as an alias is still valid on its own.
        validate_sql('SELECT * FROM departments "where" LIMIT 5')

    @pytest.mark.parametrize("sql", [
        "SELECT email, hashed_password FROM users",
        "SELECT * FROM users",
        "SELECT * FROM documents",
        "SELECT * FROM conversations",
        "SELECT * FROM revoked_tokens",
        "SELECT * FROM \"users\"",
        "SELECT * FROM public.users",
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM information_schema.tables",
        "SELECT name FROM departments, users",
        "SELECT * FROM departments JOIN users ON true",
        "SELECT * FROM departments WHERE id IN (SELECT id FROM users)",
        "SELECT * FROM (SELECT * FROM users) u",
        "SELECT * FROM departments UNION SELECT * FROM users",
        "SELECT * FROM departments WHERE EXISTS (TABLE users)",
        "SELECT (TABLE secret_table)",
    ])
    def test_non_allowlisted_tables_rejected(self, sql):
        with pytest.raises(ValidationError):
            validate_sql(sql)

    @pytest.mark.parametrize("sql", [
        "SELECT * FROM departments d, secret_table s",
        "SELECT * FROM departments JOIN secret_table s ON true",
        "SELECT * FROM departments WHERE id IN (SELECT id FROM secret_table)",
    ])
    def test_arbitrary_table_names_rejected(self, sql):
        with pytest.raises(ValidationError):
            validate_sql(sql)


class TestSqlSideEffectsAndComments:
    @pytest.mark.parametrize("sql", [
        "SELECT * INTO leak FROM departments",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_read_binary_file('/etc/passwd')",
        "SELECT pg_ls_dir('.')",
        "SELECT pg_sleep(60)",
        "SELECT * FROM departments WHERE pg_sleep(1) IS NULL",
        "SELECT current_setting('data_directory')",
        "SELECT set_config('x', 'y', false)",
        "SELECT * FROM dblink('host=localhost') AS t(a int)",
        "SELECT lo_import('/etc/passwd')",
        "SELECT lo_export(1234, '/tmp/x')",
        "SELECT nextval('users_id_seq')",
        "SELECT setval('seq', 1)",
        "SELECT * FROM departments FOR UPDATE",
        "SELECT * FROM departments FOR SHARE",
        "WITH x AS (SELECT * FROM departments) SELECT * FROM x",
        "SELECT * FROM departments -- trailing comment",
        "SELECT * FROM departments /* block comment */",
        "SELECT * FROM departments; DROP TABLE departments",
        "DROP TABLE departments",
        "DELETE FROM departments",
        "UPDATE departments SET name = 'x'",
        "INSERT INTO departments (name) VALUES ('x')",
    ])
    def test_dangerous_constructs_rejected(self, sql):
        with pytest.raises(ValidationError):
            validate_sql(sql)

    def test_semicolon_inside_literal_rejected(self):
        with pytest.raises(ValidationError):
            validate_sql("SELECT * FROM departments WHERE name = 'a; DROP TABLE departments'")

    def test_backslash_escape_strings_rejected(self):
        """E'...' backslash escapes could make the server parse a different
        string boundary than the validator, hiding a table reference."""
        with pytest.raises(ValidationError):
            validate_sql(
                "SELECT E'a\\'b', name FROM departments, users WHERE name = 'x'"
            )


class TestSqlLimitClamp:
    def test_missing_limit_is_appended(self):
        assert validate_sql("SELECT name FROM departments").endswith(f"LIMIT {MAX_ROWS}")

    def test_over_limit_is_clamped(self):
        out = validate_sql("SELECT * FROM departments LIMIT 100000")
        assert out.endswith(f"LIMIT {MAX_ROWS}")
        assert "100000" not in out

    def test_limit_expression_not_silently_accepted(self):
        with pytest.raises(ValidationError):
            validate_sql("SELECT * FROM departments LIMIT 1+999999")

    def test_clamped_limit_keeps_offset(self):
        out = validate_sql("SELECT * FROM departments LIMIT 999999 OFFSET 0")
        assert out.endswith(f"LIMIT {MAX_ROWS} OFFSET 0")
        assert "999999" not in out

    def test_limit_all_clamped(self):
        out = validate_sql("SELECT * FROM departments LIMIT ALL")
        assert out.endswith(f"LIMIT {MAX_ROWS}")

    def test_small_limit_preserved(self):
        assert validate_sql("SELECT * FROM departments LIMIT 50").endswith("LIMIT 50")

    def test_limit_with_offset_preserved(self):
        assert validate_sql("SELECT * FROM departments LIMIT 10 OFFSET 2").endswith(
            "LIMIT 10 OFFSET 2"
        )

    def test_offset_without_limit_gets_limit(self):
        out = validate_sql("SELECT * FROM departments OFFSET 2")
        assert f"LIMIT {MAX_ROWS}" in out
        assert "OFFSET 2" in out


class TestFilesystemSandbox:
    def _tool(self, tmp_path):
        root = tmp_path / "uploads"
        root.mkdir()
        return FilesystemTool(root=str(root)), root

    def test_legitimate_file_is_readable(self, tmp_path):
        fs, root = self._tool(tmp_path)
        (root / "doc.md").write_text("safe content", encoding="utf-8")
        assert fs.read_file("doc.md") == "safe content"
        assert "doc.md" in fs.list_files()

    def test_parent_traversal_blocked(self, tmp_path):
        fs, root = self._tool(tmp_path)
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        with pytest.raises(ValidationError):
            fs._resolve("../outside.txt")
        with pytest.raises(ValidationError):
            fs.read_file("../outside.txt")

    def test_sibling_prefix_directory_blocked(self, tmp_path):
        """Regression: uploads-private/ used to pass the string prefix check."""
        fs, root = self._tool(tmp_path)
        sibling = tmp_path / "uploads-private"
        sibling.mkdir()
        (sibling / "secret.txt").write_text("secret", encoding="utf-8")
        with pytest.raises(ValidationError):
            fs._resolve("../uploads-private/secret.txt")
        with pytest.raises(ValidationError):
            fs.read_file("../uploads-private/secret.txt")

    def test_absolute_path_outside_root_blocked(self, tmp_path):
        fs, root = self._tool(tmp_path)
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        with pytest.raises(ValidationError):
            fs._resolve(str(outside))


class TestVerifyRouterGuard:
    @pytest.mark.parametrize("env", ["development", "staging", "test", " TEST "])
    def test_non_production_environments_enable_routes(self, env):
        assert verify_module.verify_routes_enabled(env) is True
        assert verify_module.build_router(env).routes

    @pytest.mark.parametrize("env", ["production", "prod", "", "none", "qa"])
    def test_production_and_unknown_environments_mount_no_routes(self, env):
        assert verify_module.verify_routes_enabled(env) is False
        assert verify_module.build_router(env).routes == []

    def test_development_router_registers_exact_paths(self):
        paths = {route.path for route in verify_module.build_router("development").routes}
        assert paths == {
            "/verify/documents/{document_id}/chunks",
            "/verify/documents/{document_id}/embedding",
            "/verify/qdrant",
            "/verify/embedding-service",
        }
