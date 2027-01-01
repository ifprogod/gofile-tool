"""Generate shell completion from the shared CLI vocabulary."""

from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.parser import ALIASES, COMMANDS, build_parser
from gofile_tool.cli.vocabulary import FRONTEND_NAMES
from gofile_tool.errors import GofileError


def completion(shell: str) -> str:
    """Return the completion script for `shell`, built from the shared command vocabulary."""
    names = dict.fromkeys([*COMMANDS, *EXTENDED_COMMANDS, *ALIASES, *FRONTEND_NAMES])
    commands = " ".join(names)
    options = " ".join(flag for action in build_parser()._actions for flag in action.option_strings)
    options += " -p --profile --config"
    from gofile_tool.jobs.temp_downloads import _parser

    options += " " + " ".join(
        flag for action in _parser()._actions for flag in action.option_strings
    )
    from gofile_tool.jobs.download_queue import queue_parser

    options += " " + " ".join(
        flag for action in queue_parser()._actions for flag in action.option_strings
    )
    from gofile_tool.cli.catalog import catalog_parser
    from gofile_tool.cli.skill_cli import skill_parser

    options += " " + " ".join(
        flag for action in catalog_parser("commands")._actions for flag in action.option_strings
    )
    options += " " + " ".join(
        flag for action in skill_parser()._actions for flag in action.option_strings
    )
    options = " ".join(dict.fromkeys(options.split()))
    words = commands + " " + options
    if shell == "bash":
        return "complete -W '" + words + "' gft gofile-tool gf\n"
    if shell == "zsh":
        return "#compdef gft gofile-tool gf\n_arguments '*:option:(" + words + ")'\n"
    if shell == "fish":
        lines = []
        for executable in ("gft", "gofile-tool", "gf"):
            lines.append(f"complete -c {executable} -f -a '{commands}'")
            for flag in options.split():
                if flag.startswith("--"):
                    lines.append(f"complete -c {executable} -l {flag[2:]}")
                else:
                    lines.append(f"complete -c {executable} -s {flag[1:]}")
        return "\n".join(lines) + "\n"
    if shell == "powershell":
        quoted = ",".join(f"'{name}'" for name in ("gft", "gofile-tool", "gf"))
        items = "\n".join(f"    '{word}'" for word in sorted(set(words.split())))
        return (
            f"$gftCommands = @(\n{items}\n)\n"
            f"Register-ArgumentCompleter -Native -CommandName {quoted} "
            "-ScriptBlock {\n"
            "    param($wordToComplete, $commandAst, $cursorPosition)\n"
            '    $gftCommands | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {\n'
            "        [System.Management.Automation.CompletionResult]::new("
            "$_, $_, 'ParameterValue', $_)\n"
            "    }\n"
            "}\n"
        )
    raise GofileError("INVALID_INPUT", "Choose completion shell: bash, zsh, fish, powershell")
