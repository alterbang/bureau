# Images

In Agent mode, use `/image [low|medium|high] [description]` to request an
image rather than a text answer. Try `/image a trail map in watercolor`.
Without a description, `/image` uses the chat context when available.

GitHub Copilot (also Autopilot), Codex and Antigravity can use their native
image tools when allowed by your account and model. For example, `/image high a cat`
sets native quality on Copilot. On Codex and Antigravity, the optional level
guides visual detail in the prompt without controlling native quality or cost.
Generation may cost extra credits.

Open the preview or select **Download image** to save the
original. The image card shows available details such as the prompt, model,
dimensions, quality and credits. Image attachments are a separate capability.

Images linked as `file:///` in chat can be previewed from the machine running
Bureau (PNG, JPEG, GIF, WebP or AVIF; up to 32 MiB). They remain local and
must still exist at their original path. Authenticated users can access local
images readable by the Bureau service.
