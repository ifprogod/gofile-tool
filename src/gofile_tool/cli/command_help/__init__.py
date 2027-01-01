"""Render focused, command-specific help from the shared parser vocabulary."""

from gofile_tool.api.management import OPERATIONS as OPERATIONS
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS  # noqa: F401
from gofile_tool.cli.extended_commands import NO_TARGET as NO_TARGET
from gofile_tool.errors import GofileError as GofileError

from .api import BARE_NEXT_STEP_ROWS as BARE_NEXT_STEP_ROWS
from .api import _configured_dests as _configured_dests
from .api import _help_example as _help_example
from .api import allowed_option_dests as allowed_option_dests
from .api import bare_next_steps as bare_next_steps
from .api import command_help_text as command_help_text
from .api import overview_text as overview_text
from .api import semantic_option_dests as semantic_option_dests
from .api import show_overview_if_bare as show_overview_if_bare
from .sections import _configure_command_help as _configure_command_help
from .sections import _configure_list_help as _configure_list_help
from .sections import _configure_management_help as _configure_management_help
from .sections import _configure_transfer_help as _configure_transfer_help
from .tables import _BASE_HELP_DESTS as _BASE_HELP_DESTS
from .tables import _CREDENTIAL_DESTS as _CREDENTIAL_DESTS
from .tables import _HELP_DESCRIPTIONS as _HELP_DESCRIPTIONS
from .tables import _LIMIT_DESTS as _LIMIT_DESTS
from .tables import _MANAGEMENT_HELP_DESTS as _MANAGEMENT_HELP_DESTS
from .tables import _NETWORK_HELP_DESTS as _NETWORK_HELP_DESTS
from .tables import _NETWORK_MARKERS as _NETWORK_MARKERS
from .tables import _PRESENTATION_DESTS as _PRESENTATION_DESTS
from .tables import _TRANSFER_HELP_DESTS as _TRANSFER_HELP_DESTS
from .tables import GLOBAL_OPTION_DESTS as GLOBAL_OPTION_DESTS
from .usage import _configure_simple_help as _configure_simple_help
