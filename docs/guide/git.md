# Git from the chat

## Status, branches and syncing

Use `/git status` to check the chat’s repository. To create a branch type `/git branch create test`. To select it use `/git branch switch test`. To delete it from another branch use `/git branch delete test`: Git’s safe delete applies.

`/git pull` updates the current branch. Pull, switching and deleting branches require a clean tree and no active Bureau work or Copilot CLI session in the repository. `/git push` publishes commits to the remote: check the branch and account first.

## Commits and GitHub accounts

With `/git commit` choose whether to include only what is staged when something is. Otherwise Bureau stages the files with `git add .`. Without an explicit message the configured provider receives the staged diff and proposes the text. Ask for revisions in the chat, confirm with OK or cancel: the files stay staged.

For commit, pull and push on GitHub, Bureau looks for the remote’s owner among the accounts authenticated in `gh`. In **Settings → Git and titles → Default GitHub account** choose the alternative. The change does not alter the Git author, HTTPS credentials or SSH keys.

## Publishing a release

From a clean branch already on `origin`, use `/git release 1.2.0` or omit the version to propose the next patch after the latest stable tag (first version: `v0.1.0`). Write permissions for Git and GitHub CLI are required.

Review the repository, the commit and the notes generated from the commit messages. Every revision calls the provider and may consume credits. OK creates the annotated tag and publishes a stable release. If it fails, check the tag and release before retrying.
