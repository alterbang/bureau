# Copy, rewind and forward chats

## Copy or rewind a chat

For Copilot, Claude and Codex, **Copy** creates an independent chat in an existing
folder without copying files or switching Git branches. Claude **Rewind** also
creates a new chat before the selected message. Choose **Conversation and files**
to also restore the project files to that point; it is available for messages
sent from Bureau since file checkpoints were introduced.
Codex **Rewind** creates a new chat up to, but not including, the selected
turn. It does not restore files. Select the first message of the second or
a later turn, not a message sent while that turn was running.
Claude **Plan** waits for approval before implementation, and its questions
can be answered in the chat.

## Forward sessions between instances

Use **Forward** to send a Copilot or Claude chat to another Bureau instance,
for example from a desktop to a laptop. The recipient gets a new chat for the
same provider and the original stays on the sender. Only the history is
transferred, not project files, attachments, chat settings or running jobs.

> [!WARNING]
> **Use only on a trusted private network.** Bureau does not verify the
> recipient’s certificate. An impostor could intercept the token and history.

1. Under **Settings → Access and devices → Transfer chats between Bureau instances**,
   generate a token and save it on both instances.

2. Select **Test** in Settings, then **Forward** in the chat menu. Each time,
   enter the recipient’s hostname or IP and, separately, its HTTPS port if
   different from `7891`.

3. Check the recipient’s chat list before retrying an unconfirmed transfer.
