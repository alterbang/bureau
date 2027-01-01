# Connect your browser and phone

By default, Bureau creates a local certificate authority (CA). Verify it
before installing it on a device: the device will trust every certificate
that CA signs.

1. Copy only the CA certificate over a trusted channel. Its path is
   `~/.bureau/bureau_tls/ca.crt` on Linux and macOS or `%LOCALAPPDATA%\Bureau\bureau_tls\ca.crt` on Windows.

2. Compare its SHA-256 fingerprint with the one the installer printed,
   then install it as a trusted CA. On iOS, also enable full trust under
   **Settings → General → About → Certificate Trust Settings**.

3. Open the HTTPS address printed by the installer or `status`. On another
   device, replace `localhost` with the computer’s LAN name or private IP
   (on a Mac, also its `.local` name), keeping the displayed port. Sign in with the password you set during installation.

If you have a trusted certificate, skip the local CA steps. Before installing
Bureau, set `BUREAU_TLS_CERT` and `BUREAU_TLS_KEY` in the service environment
to the absolute paths of the certificate chain and private key.

## Away from home

Bureau works over a private VPN. With Tailscale:

1. Install Tailscale on the computer running Bureau and on your phone, using
   the same account.

2. If Bureau was already running, restart the service. At startup it adds the
   computer's Tailscale address to its certificate.

3. On the phone, install the CA as described above, then open `https://`
   followed by the computer's `100.x` address and the port, `7891` by default.
   Its short name also works if MagicDNS is on; the full `.ts.net` name is not
   in the certificate.

## Mobile app and notifications

Open Bureau’s HTTPS address on your device, then install it from the browser:

- **Android:** open the Chrome menu and choose **Install app**.

- **iPhone or iPad:** in Safari, choose **Share → Add to Home Screen**.
  Enable **Open as Web App** if shown, then tap **Add**. Web Push requires
  iOS or iPadOS 16.4 or later and the Home Screen app.

Launch Bureau from the Home Screen and sign in. Under **Settings → General →
Notifications**, select **Enable push notifications**, allow notifications,
then select **Send test push**. Repeat on each device.

Tap a task notification to open its chat. Your device must be able to reach
Bureau on your private network. Message previews may appear on the lock screen.

<p align="center">
  <img src="../screenshots/reply-en.gif" width="320" alt="Animated demo: ask the agent to add search tests and review the results on your phone.">
</p>
