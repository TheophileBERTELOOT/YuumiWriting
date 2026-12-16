import tempfile
import unittest
from pathlib import Path

from app.core.latex_exporter import (
    COMMANDS_FILENAME,
    INLINE_LANGUAGE_AWARE_REP_COMMAND,
    LANGUAGE_AWARE_REP_COMMAND,
    ensure_project_latex_defaults,
)

INLINE_SCENECHANGE = r"\newcommand{\scenechange}{\par\bigskip\noindent\hfill * * *\hfill\null\par\bigskip}"
OLD_SCENECHANGE = r"\newcommand{\scenechange}{\par\bigskip\begin{center}* * *\end{center}\bigskip\par}"


class LatexExporterTest(unittest.TestCase):
    def test_rep_command_starts_a_new_paragraph_for_pdf_exports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            ensure_project_latex_defaults(root)

            commands = (root / COMMANDS_FILENAME).read_text(encoding="utf-8")
            self.assertIn(LANGUAGE_AWARE_REP_COMMAND, commands)
            self.assertIn(r"\par\noindent\ifthenelse", commands)
            self.assertIn(r"\newcommand{\yuumilanguage}{fr}", commands)
            self.assertIn(r"\usepackage[english,french]{babel}", commands)
            self.assertNotIn(r"\newcommand{\rep}[1]{\par\noindent--- #1\par}", commands)
            self.assertIn(INLINE_SCENECHANGE, commands)
            self.assertNotIn(OLD_SCENECHANGE, commands)

    def test_existing_language_aware_rep_command_is_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / COMMANDS_FILENAME).write_text(INLINE_LANGUAGE_AWARE_REP_COMMAND, encoding="utf-8")

            ensure_project_latex_defaults(root)

            commands = (root / COMMANDS_FILENAME).read_text(encoding="utf-8")
            self.assertIn(LANGUAGE_AWARE_REP_COMMAND, commands)
            self.assertNotIn(INLINE_LANGUAGE_AWARE_REP_COMMAND, commands)

    def test_rep_command_migrates_old_paragraph_definition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / COMMANDS_FILENAME).write_text(
                r"\newcommand{\rep}[1]{\par\noindent--- #1\par}",
                encoding="utf-8",
            )

            ensure_project_latex_defaults(root)

            commands = (root / COMMANDS_FILENAME).read_text(encoding="utf-8")
            self.assertIn(LANGUAGE_AWARE_REP_COMMAND, commands)
            self.assertNotIn(r"\newcommand{\rep}[1]{\par\noindent--- #1\par}", commands)

    def test_existing_english_language_choice_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / COMMANDS_FILENAME).write_text(
                "% YuumiWriting language: use fr or en\n"
                r"\newcommand{\yuumilanguage}{en}" "\n"
                r"\usepackage{ifthen}" "\n"
                r"\usepackage[english,french]{babel}" "\n"
                + LANGUAGE_AWARE_REP_COMMAND,
                encoding="utf-8",
            )

            ensure_project_latex_defaults(root)

            commands = (root / COMMANDS_FILENAME).read_text(encoding="utf-8")
            self.assertIn(r"\newcommand{\yuumilanguage}{en}", commands)
            self.assertNotIn(r"\newcommand{\yuumilanguage}{fr}", commands)
            self.assertIn(LANGUAGE_AWARE_REP_COMMAND, commands)

    def test_scenechange_command_migrates_to_centered_definition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / COMMANDS_FILENAME).write_text(OLD_SCENECHANGE, encoding="utf-8")

            ensure_project_latex_defaults(root)

            commands = (root / COMMANDS_FILENAME).read_text(encoding="utf-8")
            self.assertIn(INLINE_SCENECHANGE, commands)
            self.assertNotIn(OLD_SCENECHANGE, commands)


if __name__ == "__main__":
    unittest.main()
