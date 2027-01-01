# Schedules and worktrees

## Schedule recurring prompts

Open **Scheduled** in the sidebar to run a prompt every hour, every day, on
weekdays or every week. Each run opens a new chat with the provider, model, mode
and folder you chose. Times follow the clock of the computer running Bureau, which
must be on with the service running; a missed time runs once at the next start,
within seven days. Modes that ask for approval wait for your answer, so pick one
that can finish unattended and only for folders you trust. Runs use your
provider's limits or credits.

Select **New task** to create one. Each task shows its next run and the latest ones:
select a run to open its chat. **Run now** starts it at once; **Pause** keeps it
without running it.

<p align="center">
  <img src="../screenshots/schedule-en.gif" width="840" alt="Animated demo: open Scheduled, create a task that runs the tests on weekdays at 07:30 and see its next run in the list.">
</p>

## Work in a separate worktree

In a chat inside a Git repository, type `/worktree`, or select the branch name
below the composer and then **New chat in a separate worktree**. Bureau opens a
new chat on a separate copy of the project with its own `bureau/…` branch.
It starts from the last commit: uncommitted changes and ignored files, such as
`.env` or `node_modules`, are not copied. The chat stays under the original
project folder. Deleting the chat removes the worktree, unless it has uncommitted
changes, and keeps the branch if it has commits not merged elsewhere.

<p align="center">
  <img src="../screenshots/worktree-en.png" width="640" alt="The branch menu below the composer, with the option New chat in a separate worktree">
</p>
