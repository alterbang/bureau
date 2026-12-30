"""Claude SDK interaction state."""

from providers.interaction_turn import InteractionTurn


class ClaudeInteractionTurn(InteractionTurn):
    unavailable = "provider.claude.interaction.unavailable"
    expired = "provider.claude.interaction.expired"
    cancelled = "provider.claude.interaction.cancelled"

    def __init__(self, manager, chat_id, job_id):
        super().__init__(manager, chat_id, job_id)
        # SDK message uuid -> Bureau steer request id, until the CLI echoes it back.
        self.steers = {}

    @property
    def abort_requested(self):
        return self.job_id in self.manager.interrupt_requested
