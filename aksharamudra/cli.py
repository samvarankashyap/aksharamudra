"""Command-line interface.

Everything the web application does can also be done from a terminal, which
is what scripts and batch jobs need::

    python -m aksharamudra render book.md                       # PDF + IDML with default settings
    python -m aksharamudra render book.md --size demy-1-8 --size crown-1-8
    python -m aksharamudra render book.md --size all --pdf      # one PDF per publication size
    python -m aksharamudra render book.md --settings my.json --set body.size=12 --set spacing.akshara_spacing=15
    python -m aksharamudra sizes                                # list the page-size presets
    python -m aksharamudra fonts                                # list the fonts found in fonts/
    python -m aksharamudra aksharas "స్త్రీత్వం"                    # show how text is cut into aksharas
    python -m aksharamudra serve --port 5000                    # start the live-preview web app

Each sub-command is a small :class:`Command` class; :class:`CommandLine`
wires them to ``argparse``.  The commands contain no typesetting logic: they
translate arguments into :class:`~aksharamudra.settings.Settings` and call
the :class:`~aksharamudra.pipeline.Typesetter` facade.
"""

from __future__ import annotations

import argparse
import json
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Sequence, TextIO

from .errors import SettingsError, TypesetError
from .presets import PagePreset, default_catalog
from .settings import Settings
from .text.akshara import AksharaTokenizer, TokenizerOptions
from .text.units import UnitKind

#: ``--size`` value that means "every preset in the catalog".
ALL_SIZES = "all"


class SettingsLoader:
    """Builds :class:`Settings` from a JSON file and ``key=value`` overrides."""

    def __init__(self, problems: list[str]) -> None:
        """Corrections made to invalid values are appended to ``problems``."""
        self.problems = problems

    def load(self, path: str | None, overrides: Sequence[str]) -> Settings:
        """Return the settings described by a file (optional) plus overrides."""
        data: dict = {}
        if path:
            try:
                data = json.loads(Path(path).read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise SettingsError(f"Cannot read the settings file {path}: {error}") from error
            if not isinstance(data, dict):
                raise SettingsError(f"The settings file {path} must contain a JSON object.")
        for override in overrides:
            self._apply(data, override)
        return Settings.from_dict(data, self.problems)

    @staticmethod
    def _apply(data: dict, override: str) -> None:
        """Merge one ``group.field=value`` override into ``data``."""
        key, separator, raw = override.partition("=")
        group, dot, name = key.strip().partition(".")
        if not separator or not dot or not group or not name:
            raise SettingsError(f"Cannot understand --set {override!r}; expected group.field=value, e.g. body.size=12")
        known = Settings().to_dict()
        if group not in known or name not in known[group]:
            raise SettingsError(f"Unknown setting {group}.{name}. Run 'python -m aksharamudra settings' for the list.")
        try:
            value = json.loads(raw)  # numbers, true/false, quoted strings
        except ValueError:
            value = raw  # a bare word is a string
        section = data.setdefault(group, {})
        if not isinstance(section, dict):
            raise SettingsError(f"The settings group {group!r} must be an object.")
        section[name] = value


class Command(ABC):
    """One sub-command of the command line."""

    #: Word typed after ``python -m aksharamudra``.
    name: str = ""
    #: One-line description shown by ``--help``.
    summary: str = ""

    def __init__(self, out: TextIO, err: TextIO) -> None:
        """Commands write results to ``out`` and notes to ``err``."""
        self.out = out
        self.err = err

    @abstractmethod
    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""

    @abstractmethod
    def run(self, arguments: argparse.Namespace) -> int:
        """Execute the command and return the process exit status."""


class RenderCommand(Command):
    """Typesets a manuscript into PDF, IDML or a package."""

    name = "render"
    summary = "typeset a Markdown manuscript into PDF and/or IDML"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""
        parser.add_argument("manuscript", help="Markdown file to typeset")
        parser.add_argument("-o", "--output", default="output", help="folder for the results (default: output)")
        parser.add_argument(
            "--size", action="append", default=[], metavar="PRESET",
            help=f"page-size preset id or name; repeatable; '{ALL_SIZES}' renders every preset",
        )
        parser.add_argument("--preset-type", action="store_true", help="also use each preset's recommended type size")
        parser.add_argument("--keep-margins", action="store_true", help="keep the margins from the settings instead of the preset's")
        parser.add_argument("--pdf", action="store_true", help="write a PDF")
        parser.add_argument("--idml", action="store_true", help="write an IDML file")
        parser.add_argument("--package", action="store_true", help="write a zip with PDF, IDML, fonts and settings")
        parser.add_argument("--settings", metavar="FILE", help="settings file (JSON, as exported by the web app)")
        parser.add_argument("--set", action="append", default=[], metavar="GROUP.FIELD=VALUE", help="override one setting; repeatable")
        parser.add_argument("--fonts", action="append", default=[], metavar="DIR", help="font folder (default: the project's fonts/)")
        parser.add_argument("--name", help="base name of the output files (default: from the title)")

    def run(self, arguments: argparse.Namespace) -> int:
        """Render every requested size and format."""
        from .pipeline import Typesetter  # imported late: it loads all fonts

        markdown = Path(arguments.manuscript).read_text(encoding="utf-8")
        problems: list[str] = []
        base_settings = SettingsLoader(problems).load(arguments.settings, arguments.set)
        typesetter = Typesetter(font_dirs=arguments.fonts or None)
        formats = self._formats(arguments)
        output = Path(arguments.output)
        output.mkdir(parents=True, exist_ok=True)

        presets = self._presets(typesetter, arguments.size)
        variants: list[tuple[str, Settings]] = []
        if presets:
            for preset in presets:
                settings = base_settings.copy()
                settings.apply_page_preset(
                    preset, margins=not arguments.keep_margins, type_size=arguments.preset_type
                )
                variants.append((f"-{preset.id}", settings))
        else:
            variants.append(("", base_settings))

        for suffix, settings in variants:
            job = typesetter.typeset(markdown, settings)
            name = (arguments.name or typesetter.suggest_basename(job.document)) + suffix
            for kind in formats:
                path = output / f"{name}.{self._extension(kind)}"
                path.write_bytes(self._render(typesetter, kind, markdown, settings, name))
                self.out.write(f"{path}  ({len(job.layout.pages)} pages)\n")
            problems.extend(note for note in job.problems if note not in problems)

        for note in problems:
            self.err.write(f"note: {note}\n")
        return 0

    @staticmethod
    def _formats(arguments: argparse.Namespace) -> list[str]:
        """Return the output kinds asked for (PDF and IDML when none is named)."""
        chosen = [kind for kind in ("pdf", "idml", "package") if getattr(arguments, kind)]
        return chosen or ["pdf", "idml"]

    @staticmethod
    def _extension(kind: str) -> str:
        """Return the file extension of an output kind."""
        return "zip" if kind == "package" else kind

    @staticmethod
    def _render(typesetter, kind: str, markdown: str, settings: Settings, name: str) -> bytes:
        """Produce the bytes of one output kind."""
        if kind == "pdf":
            return typesetter.render_pdf(markdown, settings)
        if kind == "idml":
            return typesetter.render_idml(markdown, settings)
        return typesetter.render_package(markdown, settings, basename=name)

    @staticmethod
    def _presets(typesetter, names: Sequence[str]) -> list[PagePreset]:
        """Resolve ``--size`` values to presets (empty list: keep the settings' own size)."""
        if not names:
            return []
        if any(name.lower() == ALL_SIZES for name in names):
            return list(typesetter.catalog)
        return [typesetter.catalog.get(name) for name in names]


class SizesCommand(Command):
    """Lists the page-size presets."""

    name = "sizes"
    summary = "list the page-size presets"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """This command takes no arguments."""

    def run(self, arguments: argparse.Namespace) -> int:
        """Print one line per preset."""
        for preset in default_catalog():
            self.out.write(f"{preset.id:<18} {preset.label}\n")
        return 0


class FontsCommand(Command):
    """Lists the fonts the typesetter can use."""

    name = "fonts"
    summary = "list the fonts found in the fonts folder"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""
        parser.add_argument("--fonts", action="append", default=[], metavar="DIR", help="font folder (default: fonts/)")

    def run(self, arguments: argparse.Namespace) -> int:
        """Print one line per font face, then any loading problems."""
        from .fonts.registry import DEFAULT_FONT_DIR, FontRegistry

        registry = FontRegistry(arguments.fonts or [DEFAULT_FONT_DIR])
        for face in registry.faces():
            telugu = "Telugu" if face.supports_telugu else "      "
            self.out.write(f"{face.id:<28} {face.full_name:<32} {telugu}  {face.path}\n")
        for problem in registry.problems:
            self.err.write(f"note: {problem}\n")
        return 0


class SettingsCommand(Command):
    """Lists every setting with its default value."""

    name = "settings"
    summary = "list every setting (group.field = default)"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""
        parser.add_argument("--json", action="store_true", help="print the defaults as a JSON settings file")

    def run(self, arguments: argparse.Namespace) -> int:
        """Print the settings tree."""
        if arguments.json:
            self.out.write(json.dumps(Settings().to_dict(), indent=2, ensure_ascii=False) + "\n")
            return 0
        for group in Settings.schema():
            self.out.write(f"\n[{group['key']}] {group['title']}\n")
            for field in group["fields"]:
                default = json.dumps(field.get("default"), ensure_ascii=False)
                self.out.write(f"  {group['key']}.{field['key']} = {default}    # {field.get('label', '')}\n")
        return 0


class AksharasCommand(Command):
    """Shows how a text is cut into aksharas."""

    name = "aksharas"
    summary = "show how text is cut into aksharas"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""
        parser.add_argument("text", help="text to analyse")
        parser.add_argument(
            "--final-virama", choices=("separate", "attach"), default="separate",
            help="whether a vowel-less final consonant is its own akshara",
        )

    def run(self, arguments: argparse.Namespace) -> int:
        """Print the units separated by bars, then the akshara count."""
        tokenizer = AksharaTokenizer(TokenizerOptions(final_virama=arguments.final_virama))
        units = tokenizer.tokenize(arguments.text)
        self.out.write(" | ".join(unit.text for unit in units if unit.kind is not UnitKind.LINEBREAK) + "\n")
        self.out.write(f"{sum(1 for unit in units if unit.kind is UnitKind.AKSHARA)} aksharas\n")
        return 0


class ServeCommand(Command):
    """Starts the live-preview web application."""

    name = "serve"
    summary = "start the live-preview web application"

    def configure(self, parser: argparse.ArgumentParser) -> None:
        """Declare the command's arguments."""
        parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
        parser.add_argument("--port", type=int, default=5000, help="port (default: 5000)")
        parser.add_argument(
            "--manuscript",
            help="Markdown file to edit: changes are saved into it, and its history is kept in .aksharamudra/ beside it",
        )
        parser.add_argument(
            "--read-only", action="store_true",
            help="only show the manuscript; never write to the file (edits stay in the browser)",
        )
        parser.add_argument("--debug", action="store_true", help="Flask debug mode (auto reload)")

    def run(self, arguments: argparse.Namespace) -> int:
        """Run the Flask development server until interrupted."""
        from .web.app import create_app  # imported late: Flask is only needed here

        if arguments.read_only or not arguments.manuscript:
            app = create_app(sample_path=arguments.manuscript)
        else:
            app = create_app(manuscript_path=arguments.manuscript)
            self.out.write(f"Editing {arguments.manuscript}; its history is kept in .aksharamudra/ beside it.\n")
        self.out.write(f"Akshara Mudra is running at http://{arguments.host}:{arguments.port}/\n")
        app.run(host=arguments.host, port=arguments.port, debug=arguments.debug, threaded=True)
        return 0


#: The sub-commands, in the order ``--help`` lists them.
COMMANDS: tuple[type[Command], ...] = (
    RenderCommand,
    ServeCommand,
    SizesCommand,
    FontsCommand,
    SettingsCommand,
    AksharasCommand,
)


class CommandLine:
    """Parses arguments and dispatches to a :class:`Command`."""

    def __init__(self, out: TextIO | None = None, err: TextIO | None = None) -> None:
        """Write to the given streams (default: the process's own)."""
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        self.commands = {cls.name: cls(self.out, self.err) for cls in COMMANDS}

    def build_parser(self) -> argparse.ArgumentParser:
        """Return the argument parser with one sub-parser per command."""
        parser = argparse.ArgumentParser(
            prog="python -m aksharamudra",
            description="Akshara Mudra: typeset Telugu manuscripts into PDF and InDesign IDML.",
        )
        subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
        for name, command in self.commands.items():
            command.configure(subparsers.add_parser(name, help=command.summary, description=command.summary))
        return parser

    def main(self, argv: Sequence[str] | None = None) -> int:
        """Run the command line; returns the exit status (0 = success)."""
        parser = self.build_parser()
        arguments = parser.parse_args(argv)
        if not arguments.command:
            parser.print_help(self.out)
            return 2
        try:
            return self.commands[arguments.command].run(arguments)
        except TypesetError as error:
            self.err.write(f"error: {error}\n")
            return 1
        except FileNotFoundError as error:
            self.err.write(f"error: file not found: {error.filename}\n")
            return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point used by ``python -m aksharamudra``."""
    return CommandLine().main(argv)
