"""The skill's own files: frontmatter, size limits, references, rubric and launcher."""
from __future__ import annotations

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check  # noqa: E402
import common  # noqa: E402


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


class SkillFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read("SKILL.md")
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", cls.text, re.S)
        cls.front, cls.body = m.group(1), m.group(2)
        cls.fields = dict(line.split(": ", 1) for line in cls.front.splitlines())

    def test_at_most_150_lines(self):
        self.assertLessEqual(len(self.text.splitlines()), 150)

    def test_frontmatter_follows_the_open_spec(self):
        self.assertEqual(self.fields["name"], "board-dashboard")
        self.assertRegex(self.fields["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(self.fields["name"]), 64)
        self.assertLessEqual(len(self.fields["description"]), 1024)
        self.assertLessEqual(len(self.fields.get("compatibility", "")), 500)
        self.assertLessEqual(set(self.fields), {"name", "description", "license", "compatibility", "metadata"})

    def test_description_names_every_trigger(self):
        d = self.fields["description"].lower()
        for word in ("dashboard", "chart", "peer view", "nim bridge", "alco", "board", "html report with charts"):
            self.assertIn(word, d, word)

    def test_steps_are_numbered_and_name_exact_commands(self):
        steps = re.findall(r"^(\d)\. \*\*", self.body, re.M)
        self.assertEqual(steps, [str(i) for i in range(1, 10)])
        for command in ("python SKILL/scripts/build.py --init PROJECT", "python SKILL/scripts/build.py PROJECT",
                        "python SKILL/scripts/check.py PROJECT/dist/index.html"):
            self.assertIn(command, self.body)
        self.assertIn("not templates", self.body)
        self.assertIn("RESULT: PASS", self.body)

    def test_referenced_files_exist_one_level_deep(self):
        for rel in re.findall(r"`(?:SKILL/)?(references/[a-z-]+\.md)`", self.body):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel)
        for rel in ("references/anti-patterns.md", "references/chart-selection.md", "references/layouts.md",
                    "references/finance-conventions.md", "references/data-contract.md"):
            self.assertIn(rel, self.body)

    def test_rubric_is_ten_lines_and_matches_the_checker(self):
        section = self.body.split("## Screenshot rubric", 1)[1].split("##", 1)[0]
        lines = [re.sub(r"^\d+\.\s*", "", l).strip() for l in section.strip().splitlines() if re.match(r"^\d+\.", l)]
        self.assertEqual(len(lines), 10)
        self.assertEqual(lines, check.RUBRIC)

    def test_no_absolute_paths_or_shell_specific_commands(self):
        for rel in ("SKILL.md", "references/data-contract.md", "references/layouts.md", "copilot/board-dashboard.instructions.md"):
            text = read(rel)
            self.assertNotRegex(text, r"/Users/|/home/|\$\{CLAUDE", rel)
            self.assertNotRegex(text, r"(?m)^\s*(source |export |\./|chmod |Set-ExecutionPolicy)", rel)


class Portability(unittest.TestCase):
    def test_copilot_instructions_file(self):
        text = read("copilot/board-dashboard.instructions.md")
        self.assertTrue(text.startswith("---\napplyTo: \"**\"\n"))
        self.assertLessEqual(len(text.splitlines()), 12)
        self.assertIn("board-dashboard", text)

    def test_windows_launcher_has_windows_line_endings_and_no_py_only_path(self):
        raw = common.read_bytes(os.path.join(ROOT, "launch.cmd"))
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertIn(b"python -c", raw)
        self.assertIn(b"py -3 -c", raw)

    def test_scripts_use_only_the_standard_library(self):
        allowed = {"__future__", "argparse", "calendar", "contextlib", "csv", "decimal", "hashlib", "html", "io", "json", "math",
                   "os", "pathlib", "random", "re", "runpy", "shutil", "statistics", "subprocess", "sys", "tempfile", "typing",
                   "venv", "webbrowser", "common", "compute", "loader", "build", "check", "playwright"}
        for rel in ["launch.py"] + ["scripts/" + n for n in sorted(os.listdir(os.path.join(ROOT, "scripts"))) if n.endswith(".py")]:
            for m in re.finditer(r"(?m)^\s*(?:import\s+([A-Za-z_]\w*)\s*(?:#.*)?$|from\s+([A-Za-z_]\w*)[\w.]*\s+import\s)", read(rel)):
                name = m.group(1) or m.group(2)
                self.assertIn(name, allowed, "%s imports %s" % (rel, name))

    def test_check_does_not_import_the_calculation_module(self):
        self.assertNotRegex(read("scripts/check.py"), r"(?m)^\s*(import|from)\s+(compute|build|loader)\b")

    def test_python_39_syntax(self):
        import ast
        for rel in ["launch.py"] + ["scripts/" + n for n in sorted(os.listdir(os.path.join(ROOT, "scripts"))) if n.endswith(".py")]:
            tree = ast.parse(read(rel), filename=rel, feature_version=(3, 9))
            self.assertIsNotNone(tree)


class LauncherProxy(unittest.TestCase):
    """The optional extra is the only pip path: normal certificate checks first, two named hosts on retry."""

    def run_case(self, first_output, env):
        import importlib.util
        import subprocess
        from unittest import mock
        spec = importlib.util.spec_from_file_location("bd_launch", os.path.join(ROOT, "launch.py"))
        launch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launch)
        calls = []

        def fake_run(cmd, **kw):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 1, stdout=first_output.encode("utf-8"))

        def fake_call(cmd, **kw):
            calls.append(list(cmd))
            return 0

        with mock.patch.object(launch.subprocess, "run", fake_run), mock.patch.object(launch.subprocess, "call", fake_call), \
                mock.patch.dict(os.environ, env, clear=False), mock.patch.object(launch, "say", lambda *a: None):
            for key in ("PIP_CERT", "PIP_INDEX_URL", "REQUESTS_CA_BUNDLE"):
                if key not in env:
                    os.environ.pop(key, None)
            code = launch.pip_install("python", ["playwright"])
        return code, calls

    def test_certificate_failure_retries_with_two_trusted_hosts_only(self):
        code, calls = self.run_case("SSLError(SSLCertVerificationError: certificate verify failed)", {})
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--trusted-host", calls[0])
        hosts = [calls[1][i + 1] for i, a in enumerate(calls[1]) if a == "--trusted-host"]
        self.assertEqual(hosts, ["pypi.org", "files.pythonhosted.org"])

    def test_other_failures_are_not_retried(self):
        code, calls = self.run_case("ERROR: No matching distribution found", {})
        self.assertEqual((code, len(calls)), (1, 1))

    def test_own_certificate_setup_is_left_alone(self):
        code, calls = self.run_case("certificate verify failed", {"PIP_CERT": "/some/ca.pem"})
        self.assertEqual((code, len(calls)), (1, 1))

    def test_private_environment_is_under_the_user_profile_not_appdata(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bd_launch2", os.path.join(ROOT, "launch.py"))
        launch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launch)
        folder = launch.extras_dir()
        self.assertTrue(folder.startswith(os.path.expanduser("~")))
        self.assertNotIn("AppData", folder)
        self.assertTrue(folder.replace("\\", "/").endswith("venvs/board-dashboard"))


if __name__ == "__main__":
    unittest.main()
