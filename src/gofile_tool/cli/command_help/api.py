"""Public help API: option introspection, help text, and examples."""

import argparse
import shutil
from collections.abc import Sequence
from typing import NoReturn, Optional

from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.extended_commands import NO_TARGET
from gofile_tool.errors import GofileError

from .sections import _configure_command_help
from .tables import (
    _BASE_HELP_DESTS,
    _HELP_DESCRIPTIONS,
    _NETWORK_MARKERS,
    _PRESENTATION_DESTS,
    GLOBAL_OPTION_DESTS,
)


def _configured_dests(canonical: str) -> set[str]:
    allowed: set[str] = set()
    _configure_command_help(canonical, allowed, ["gft", canonical])
    return allowed


def semantic_option_dests(canonical: str) -> set[str]:
    """Return the command-specific option dests (everything outside the global set)."""
    configured = _configured_dests(canonical)
    semantic = configured - GLOBAL_OPTION_DESTS
    if _NETWORK_MARKERS <= configured:
        # Commands that walk remote folders can fail on one unsafe name instead of skipping it.
        semantic.add("strict")
    return semantic


def allowed_option_dests(canonical: str) -> set[str]:
    """Return every option dest the canonical command accepts.

    Help and parse-time enforcement share this list: a command-specific flag is either documented
    and accepted, or rejected with a message pointing at `gft help COMMAND`.
    """
    return set(GLOBAL_OPTION_DESTS) | semantic_option_dests(canonical)


def command_help_text(command: str) -> str:
    """Return focused help for one command while keeping the shared parser contract."""
    from gofile_tool.cli.parser import ALIASES, COMMANDS, build_parser
    from gofile_tool.cli.vocabulary import frontend_command

    command = frontend_command(command)
    if command == "check":
        from gofile_tool.jobs.temp_downloads import _parser

        return _parser().format_help()
    if command == "queue":
        from gofile_tool.jobs.download_queue import queue_parser

        return queue_parser().format_help()
    if command in ("commands", "examples"):
        from gofile_tool.cli.catalog import catalog_parser

        return catalog_parser(command).format_help()
    if command == "profile":
        from gofile_tool.cli.profiles import profile_parser

        return profile_parser().format_help()
    if command == "skill":
        from gofile_tool.cli.skill_cli import skill_parser

        return skill_parser().format_help()
    if command == "mcp":
        from gofile_tool.integrations.mcp.launcher import build_parser as mcp_server_parser

        return mcp_server_parser().format_help()
    if command == "plugin":
        from gofile_tool.plugins.cli import plugin_parser

        return plugin_parser().format_help()
    if command == "state":
        from gofile_tool.cli.local_state import state_parser

        return state_parser().format_help()
    canonical = ALIASES.get(command, command)
    all_commands = set(COMMANDS + EXTENDED_COMMANDS + list(ALIASES))
    if canonical not in all_commands:
        _raise_unknown_command(command)

    parser = build_parser()
    parser.prog = f"gft {canonical}"
    parser.description = _HELP_DESCRIPTIONS.get(canonical, f"Run the {canonical} operation.")
    allowed = set(_BASE_HELP_DESTS) | _PRESENTATION_DESTS
    usage_args = ["gft", canonical]
    target_name = "TARGET"

    target_name = _configure_command_help(canonical, allowed, usage_args) or "TARGET"
    if _NETWORK_MARKERS <= allowed:
        allowed.add("strict")
    parser.usage = " ".join(usage_args) + " [OPTIONS]"
    parser.epilog = (
        "Credentials: use GOFILE_TOKEN, --token-file FILE, or --token-stdin; "
        "raw token arguments are not supported.\n"
        "Shared by every command: credential, routing, timeout, retry and output options "
        "(--token-*, --proxy, --auth-mode, --password-env, --export-token, --force, "
        "--browser-no-sandbox, --no-tor, -t/--timeout, --deadline, -r/--retries, "
        "--retry-guest, --adaptive-rate, --max-rps, --json, --format, --no-color, --lang, "
        "--webhook-*, --policy FILE, --theme, --width, --rows, --compact).\n"
        "Example: " + _help_example(canonical)
    )
    hide_target = canonical in NO_TARGET or canonical in {"doctor", "guest", "login", "job-status"}
    for action in parser._actions:
        if action.dest == "cmd":
            action.help = argparse.SUPPRESS
        elif action.dest == "target":
            action.metavar = target_name
            action.help = (
                argparse.SUPPRESS if hide_target else "command target shown in the usage line"
            )
        elif action.option_strings and action.dest not in allowed and action.dest != "help":
            action.help = argparse.SUPPRESS
    return parser.format_help()


def _raise_unknown_command(command: str) -> NoReturn:
    """Reject a help request for a name that is not a command.

    The headings in `gft -h` (`Transfer`, `Manage`, `Crypto`, ...) are groups of commands, not
    commands, so a reader who types one is answered with the members of that group instead of a
    bare "unknown command".
    """
    from gofile_tool.cli.catalog import GROUPS

    members = GROUPS.get(command.lower())
    if members is not None:
        raise GofileError(
            "INVALID_INPUT",
            f"{command} is a command group, not a command: {', '.join(members)}; "
            f"run `gft commands --group {command.lower()}` for that list",
        )
    raise GofileError("INVALID_INPUT", f"Unknown command for help: {command}")


def _help_example(command: str) -> str:
    examples = {
        "info": "gft info CONTENT_ID --json",
        "download": "gft download CONTENT_ID -o ./downloads",
        "upload": "gft upload ./document.pdf --export-token ./guest.token",
        "tree": "gft tree CONTENT_ID --json",
        "links": "gft links CONTENT_ID --json",
        "schema": "gft schema --json",
        "version": "gft version --json",
        "env": "gft env --json",
        "support-bundle": "gft support-bundle -o ./gft-support",
        "mcp": "gft mcp --read-root ./data",
        "link-info": "gft link-info https://gofile.io/d/CODE --json",
        "update-check": "gft update-check --json",
        "doctor": "gft doctor --local",
        "completion": "gft completion bash --json",
        "guest": "gft guest --export-token ./guest.token",
        "login": "gft login --export-token ./account.token",
        "batch": "gft batch ./content-ids.txt -o ./downloads",
        "verify": "gft verify ./download.bin --sha256 HEX",
        "account": "gft account --token-file ./account.token",
        "servers": "gft servers --json",
        "register": "gft register --email you@example.com --json",
        "mkdir": "gft mkdir PARENT_ID --value '\"folder name\"'",
        "rename": "gft rename CONTENT_ID --value '\"new name\"'",
        "set": "gft set CONTENT_ID --attribute description --value '\"text\"'",
        "copy": "gft copy CONTENT_ID --destination FOLDER_ID",
        "move": "gft move CONTENT_ID --destination FOLDER_ID",
        "import": "gft import CONTENT_ID",
        "search": "gft search FOLDER_ID --query report",
        "direct-link": "gft direct-link CONTENT_ID --value '{\"expireTime\":0}'",
        "update-link": "gft update-link CONTENT_ID --link-id LINK_ID --value '{\"expireTime\":0}'",
        "delete-link": "gft delete-link CONTENT_ID --link-id LINK_ID --yes",
        "restore": "gft restore CONTENT_ID",
        "empty-recycle": "gft empty-recycle --yes",
        "reset-token": "gft reset-token --yes",
        "public": "gft public CONTENT_ID --private --json",
        "delete": "gft delete CONTENT_ID --yes",
        "job-status": "gft job-status --job-dir ./jobs",
        "job-reconcile": "gft job-reconcile --job-dir ./jobs --apply --token-file ./account.token",
        "quota": "gft quota --token-file ./account.token --json",
        "clean-locks": "gft clean-locks ./downloads --apply --json",
        "history": "gft history ./big.iso --root ~/.local/state/gofile-tool --json",
        "webui": "gft webui --root ~/.local/state/gofile-tool",
        "state": "gft state --queue-dir ./queue --json",
        "cleanup": "gft cleanup --apply --json",
        "sync": "gft sync ./dataset --folder-id FOLDER_ID --token-file ./account.token",
        "pack-upload": "gft pack-upload ./huge.iso --chunk-size 64MiB --token-file ./account.token",
        "pack-download": "gft pack-download CONTENT_ID -o ./restored --auth-mode quickjs",
        "archive-upload": "gft archive-upload ./src --folder-id FOLDER_ID --token-file ./account.token",
        "archive-download": "gft archive-download CONTENT_ID -o ./extracted --auth-mode quickjs",
        "stream-upload": "tar -czf - ./logs | gft stream-upload --name logs.tar.gz --export-token ./guest.token",
        "stream-download": "gft stream-download CONTENT_ID --auth-mode quickjs > ./output.bin",
        "encrypt": "GFT_KEY='passphrase' gft encrypt ./secret.tar -o ./secret.tar.gftenc --key-env GFT_KEY",
        "decrypt": "GFT_KEY='passphrase' gft decrypt ./secret.tar.gftenc -o ./secret.tar --key-env GFT_KEY",
        "dedup": "gft dedup FOLDER_ID --recursive --token-file ./account.token --json",
        "cache": "gft cache stats --json",
        "clone": "gft clone SHARE_CODE --destination FOLDER_ID --token-file ./account.token --json",
        "pack-inspect": "gft pack-inspect CONTENT_ID --auth-mode quickjs --json",
        "pack-heal": "gft pack-heal CONTENT_ID --dry-run --json",
        "archive-extract": "gft archive-extract FOLDER_ID --member src/main.py -o ./out --auth-mode quickjs",
        "repo": "gft repo ./project --repo-action backup --folder-id FOLDER_ID --token-file ./account.token",
        "serve": "gft serve CONTENT_ID --protocol http --port 8080 --auth-mode quickjs",
        "lifecycle": "gft lifecycle FOLDER_ID --lifecycle-action audit --token-file ./account.token",
        "watch": "gft watch ./workspace --folder-id FOLDER_ID --max-cycles 1 --token-file ./account.token",
        "git-lfs": "gft git-lfs FOLDER_ID --lfs-mode config --json",
        "keygen": "gft keygen --key-type ed25519 -o ./signing-key.json",
        "sign": "GFT_SIGN_KEY='...' gft sign ./manifest.json --sign-key-env GFT_SIGN_KEY",
        "verify-sig": "gft verify-sig ./manifest.json --verify-pubkey HEX",
        "tui": "gft tui --once --token-file ./account.token",
        "stop-tor": "gft stop-tor",
        "daemon": "gft daemon status --json",
        "backup-run": "gft backup-run ./nightly.json --token-file ./account.token --json",
        "backup-drill": "gft backup-drill ./nightly.json -o ./drill-out --json",
        "schedule": "gft schedule ./nightly.json --once --json",
        "schedule-recipe": "gft schedule-recipe queue-drain --platform systemd --every 10m --json",
        "plugin-list": "gft plugin-list --json",
        "controlplane-user-add": (
            "gft controlplane-user-add alice --role viewer --audit-log ./audit.jsonl --json"
        ),
        "audit-verify": "gft audit-verify ./audit.jsonl --json",
        "envelope-encrypt": (
            "GFT_KEY='passphrase' gft envelope-encrypt ./secret.tar -o ./secret.tar.env "
            "--key-env GFT_KEY"
        ),
        "envelope-decrypt": (
            "GFT_KEY='passphrase' gft envelope-decrypt ./secret.tar.env -o ./secret.tar "
            "--key-env GFT_KEY"
        ),
    }
    return examples.get(command, f"gft {command} --help")


# A bare `gft` is a question ("what can I run?"), so answer it with the pointers a
# first-time operator needs instead of an argument error.
BARE_NEXT_STEP_ROWS: tuple[tuple[str, str], ...] = (
    ("gft -h", "every option, grouped by task"),
    ("gft help COMMAND", "focused help for one command"),
    ("gft commands", "full catalogue (add --json for machines)"),
    ("gft tui", "browse your account interactively"),
)

# The invocation column the footer is laid out for; a wide terminal keeps this exact alignment.
_NEXT_STEP_COLUMN = 20


def bare_next_steps(width: Optional[int] = None) -> str:
    """Render the footer pointers as two columns, or as one block per line on a narrow terminal.

    A 20-column invocation column reads well on a desktop but leaves about nine cells for the text
    on a phone, so below that width each pointer gets its own line with the description indented
    underneath. The rows are data rather than a hand-padded string so both layouts stay in sync.
    """
    from gofile_tool.cli.parser.help_format import wrap_block

    if width is None:
        width = shutil.get_terminal_size(fallback=(100, 24)).columns
    widest_description = max(len(description) for _, description in BARE_NEXT_STEP_ROWS)
    if _NEXT_STEP_COLUMN + widest_description <= width:
        return "\n".join(
            f"  {command:<{_NEXT_STEP_COLUMN}}{text}" for command, text in BARE_NEXT_STEP_ROWS
        )
    return "\n".join(
        f"  {command}\n" + wrap_block("    " + text, width) for command, text in BARE_NEXT_STEP_ROWS
    )


def overview_text() -> str:
    """Return the compact overview shown for a bare `gft` invocation.

    The command groups, usage line, and quick-start footer are sliced out of the generated
    parser help, so the overview can never drift from `gft -h`; only the shared global option
    dump is dropped, because a first run needs commands, not every flag.
    """
    from gofile_tool.cli.parser import build_parser

    help_text = build_parser().format_help()
    head, _, remainder = help_text.partition("\npositional arguments:")
    parts = [head.rstrip(), "", "NEXT STEPS", bare_next_steps()]
    marker = "\nQUICK START"
    if marker in remainder:
        parts.extend(["", remainder[remainder.index(marker) + 1 :].rstrip()])
    return "\n".join(parts) + "\n"


def show_overview_if_bare(argv: Sequence[str]) -> Optional[int]:
    """Print the overview for a bare `gft` on a terminal; return None for any other call.

    Machine callers keep the strict contract: with no terminal (a pipe, a CI job, an agent
    capturing stdout) a missing COMMAND stays `INVALID_INPUT` with exit code 2, so a script
    that drops the command fails loudly instead of reporting a silent success.
    """
    import sys

    from gofile_tool.cli.output import write_help

    if list(argv):
        return None
    stream = sys.stdout
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty) or not isatty():
        return None
    write_help(overview_text(), stream)
    return 0
