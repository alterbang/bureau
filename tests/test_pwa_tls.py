import isolated_env
import asyncio
import ipaddress
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tls_support import (
    build_https_server, collect_tls_subject_alt_names, ensure_tls_certificates,
    resolve_server_certificate, start_https_listener,
)


class PwaTlsTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.tls_dir = Path(self.home.name) / "tls"
        self.ca_cert = self.tls_dir / "ca.crt"
        self.backend = isolated_env.create_test_backend(self,
            home=self.home.name, tls_dir=self.tls_dir,
            tls_ca_cert=self.ca_cert,
        )
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_manifest_and_icons_define_standalone_app(self):
        manifest_response = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest_response.status_code, 200)
        manifest = manifest_response.json()
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "/")
        self.assertIn(
            {"src": "/icon-maskable-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
            manifest["icons"],
        )

    def test_install_assets_are_public_even_before_login(self):
        anonymous = isolated_env.test_client(self.backend)
        paths = (
            ("/manifest.webmanifest", "application/manifest+json"),
            ("/pwa.js", "text/javascript"),
            ("/service-worker.js", "text/javascript"),
            ("/icon-180.png", "image/png"),
            ("/icon-192.png", "image/png"),
            ("/icon-512.png", "image/png"),
            ("/icon-maskable-512.png", "image/png"),
        )
        for path, mimetype in paths:
            with self.subTest(path=path):
                response = anonymous.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], mimetype)

        response = anonymous.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login.html")
        self.assertIn(b"/manifest.webmanifest", anonymous.get("/login.html").content)

    def test_ca_download_requires_login_and_never_serves_private_key(self):
        self.tls_dir.mkdir(parents=True, exist_ok=True)
        self.ca_cert.write_text("public CA certificate")
        (self.tls_dir / "ca.key").write_text("private CA key")
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/tls/ca").status_code, 401)
        with patch("socket.gethostname", return_value="host-one"):
            response = self.client.get("/api/tls/ca")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "public CA certificate")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn('filename="bureau-ca-host-one.crt"', response.headers["Content-Disposition"])
        self.assertNotIn("private CA key", response.text)

    def test_ca_download_sanitizes_hostname_in_filename(self):
        self.tls_dir.mkdir(parents=True, exist_ok=True)
        self.ca_cert.write_text("public CA certificate")
        with patch("socket.gethostname", return_value="../host name"):
            response = self.client.get("/api/tls/ca")
        self.assertIn(
            'filename="bureau-ca-_host_name.crt"',
            response.headers["Content-Disposition"],
        )

    def test_ca_download_reports_when_certificate_is_unavailable(self):
        self.ca_cert.unlink(missing_ok=True)
        response = self.client.get("/api/tls/ca")
        self.assertEqual(response.status_code, 503)
        self.assertIn("error", response.json())

    def test_macos_certificate_names_include_bonjour_and_interface_addresses(self):
        outputs = {
            "scutil": "Studio-Mac\n",
            "ifconfig": (
                "en0: flags=8863<UP> mtu 1500\n"
                "\tinet6 fe80::1%en0 prefixlen 64\n"
                "\tinet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255\n"
                "utun4: flags=8051<UP> mtu 1280\n"
                "\tinet 100.101.102.103 --> 100.101.102.103 netmask 0xffffffff\n"
                "\tinet 8.8.8.8 netmask 0xffffffff\n"
            ),
        }

        def run(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, outputs[Path(command[0]).name], "")

        with (
            patch("bureau.services.tls.sys.platform", "darwin"),
            patch("bureau.services.tls.shutil.which", return_value=None),
            patch("bureau.services.tls.socket.getaddrinfo", side_effect=OSError),
            patch("bureau.services.tls.subprocess.run", side_effect=run),
        ):
            names = collect_tls_subject_alt_names()
        self.assertIn("DNS:studio-mac.local", names)
        self.assertIn("IP:192.168.1.20", names)
        self.assertIn("IP:100.101.102.103", names)
        self.assertFalse({"IP:fe80::1", "IP:8.8.8.8", "IP:192.168.1.255"} & set(names))

    def test_local_ca_signs_private_server_certificate(self):
        names = ["DNS:server.example", "IP:192.0.2.10"]
        tls_dir = self.tls_dir / "generated"
        ca_cert, server_cert, server_key = ensure_tls_certificates(
            tls_dir, names
        )
        ca_before = ca_cert.read_bytes()
        server_cert_before = server_cert.read_bytes()
        # I permessi POSIX non sono significativi su Windows.
        if os.name == "posix":
            self.assertEqual(tls_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual((tls_dir / "ca.key").stat().st_mode & 0o777, 0o600)
            self.assertEqual(server_key.stat().st_mode & 0o777, 0o600)

        ca_certificate = x509.load_pem_x509_certificate(ca_cert.read_bytes())
        certificate = x509.load_pem_x509_certificate(server_cert.read_bytes())
        ca_constraints = ca_certificate.extensions.get_extension_for_class(
            x509.BasicConstraints
        ).value
        self.assertTrue(ca_constraints.ca)
        self.assertEqual(ca_constraints.path_length, 0)
        self.assertTrue(ca_certificate.extensions.get_extension_for_class(
            x509.KeyUsage
        ).value.key_cert_sign)
        self.assertTrue(certificate.extensions.get_extension_for_class(
            x509.KeyUsage
        ).value.digital_signature)
        self.assertIn(
            ExtendedKeyUsageOID.SERVER_AUTH,
            certificate.extensions.get_extension_for_class(
                x509.ExtendedKeyUsage
            ).value,
        )
        self.assertEqual(
            set(certificate.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value.get_values_for_type(x509.DNSName)),
            {"localhost", "server.example"},
        )
        self.assertEqual(
            set(certificate.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value.get_values_for_type(x509.IPAddress)),
            {ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"),
             ipaddress.ip_address("192.0.2.10")},
        )
        self.assertLessEqual(
            certificate.not_valid_after_utc - certificate.not_valid_before_utc,
            timedelta(days=398),
        )

        ensure_tls_certificates(tls_dir, names)
        self.assertEqual(ca_cert.read_bytes(), ca_before)
        self.assertEqual(server_cert.read_bytes(), server_cert_before)

    def test_new_certificates_identify_the_host_and_preserve_existing_ca(self):
        tls_dir = self.tls_dir / "host-names"
        with patch("bureau.services.tls.socket.gethostname", return_value="host-one"):
            ca_cert, server_cert, _ = ensure_tls_certificates(tls_dir, [])
        ca_before = ca_cert.read_bytes()
        ca = x509.load_pem_x509_certificate(ca_before)
        server = x509.load_pem_x509_certificate(server_cert.read_bytes())
        self.assertEqual(
            ca.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
            "Bureau host-one",
        )
        self.assertEqual(
            server.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
            "Bureau host-one",
        )
        with patch("bureau.services.tls.socket.gethostname", return_value="host-two"):
            ensure_tls_certificates(tls_dir, ["DNS:host-two"])
        self.assertEqual(ca_cert.read_bytes(), ca_before)
        server = x509.load_pem_x509_certificate(server_cert.read_bytes())
        self.assertEqual(server.issuer, ca.subject)
        self.assertEqual(
            server.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
            "Bureau host-two",
        )

    def test_long_hostnames_produce_distinct_valid_common_names(self):
        names = []
        for hostname in ("a" * 70 + "1", "a" * 70 + "2"):
            with patch("bureau.services.tls.socket.gethostname", return_value=hostname):
                ca_cert, _, _ = ensure_tls_certificates(
                    self.tls_dir / hostname, [],
                )
            ca = x509.load_pem_x509_certificate(ca_cert.read_bytes())
            names.append(ca.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
        self.assertNotEqual(*names)
        self.assertTrue(all(len(name) <= 64 for name in names))

    def test_existing_legacy_ca_is_reused_unchanged(self):
        tls_dir = self.tls_dir / "legacy-ca"
        with patch("bureau.services.tls._host_common_name", return_value="Bureau Local CA"):
            ca_cert, server_cert, _ = ensure_tls_certificates(tls_dir, [])
        ca_before = ca_cert.read_bytes()
        with patch("bureau.services.tls.socket.gethostname", return_value="host-one"):
            ensure_tls_certificates(tls_dir, ["DNS:host-one"])
        self.assertEqual(ca_cert.read_bytes(), ca_before)
        ca = x509.load_pem_x509_certificate(ca_before)
        server = x509.load_pem_x509_certificate(server_cert.read_bytes())
        self.assertEqual(server.issuer, ca.subject)
        self.assertEqual(
            server.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
            "Bureau host-one",
        )

    def test_local_server_certificate_is_regenerated_when_san_changes(self):
        names = ["DNS:server.example"]
        tls_dir = self.tls_dir / "changed-san"
        ca_cert, server_cert, server_key = ensure_tls_certificates(tls_dir, names)
        ca_before = ca_cert.read_bytes()
        ca_key_before = (tls_dir / "ca.key").read_bytes()
        server_key_before = server_key.read_bytes()
        server_cert_before = server_cert.read_bytes()

        ensure_tls_certificates(tls_dir, ["DNS:server.example", "DNS:bureau.local"])

        self.assertEqual(ca_cert.read_bytes(), ca_before)
        self.assertEqual((tls_dir / "ca.key").read_bytes(), ca_key_before)
        self.assertEqual(server_key.read_bytes(), server_key_before)
        self.assertNotEqual(server_cert.read_bytes(), server_cert_before)
        certificate = x509.load_pem_x509_certificate(server_cert.read_bytes())
        self.assertEqual(
            set(certificate.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value.get_values_for_type(x509.DNSName)),
            {"localhost", "server.example", "bureau.local"},
        )

    def test_local_server_certificate_is_regenerated_when_san_is_missing(self):
        names = ["DNS:server.example"]
        tls_dir = self.tls_dir / "missing-san"
        ca_cert, server_cert, server_key = ensure_tls_certificates(tls_dir, names)
        ca_key = serialization.load_pem_private_key(
            (tls_dir / "ca.key").read_bytes(), password=None,
        )
        private_server_key = serialization.load_pem_private_key(
            server_key.read_bytes(), password=None,
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        certificate_without_san = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, "Bureau"),
            ]))
            .issuer_name(x509.load_pem_x509_certificate(ca_cert.read_bytes()).subject)
            .public_key(private_server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .sign(ca_key, hashes.SHA256())
        )
        server_cert.write_bytes(
            certificate_without_san.public_bytes(serialization.Encoding.PEM)
        )
        ca_before = ca_cert.read_bytes()
        server_cert_before = server_cert.read_bytes()

        ensure_tls_certificates(tls_dir, names)

        self.assertEqual(ca_cert.read_bytes(), ca_before)
        self.assertNotEqual(server_cert.read_bytes(), server_cert_before)
        regenerated = x509.load_pem_x509_certificate(server_cert.read_bytes())
        self.assertEqual(
            set(regenerated.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value.get_values_for_type(x509.DNSName)),
            {"localhost", "server.example"},
        )

    def test_resolve_server_certificate_uses_provided_pair_without_generating_a_ca(self):
        provided = self.tls_dir / "provided"
        ca_cert, server_cert, server_key = ensure_tls_certificates(
            provided, ["DNS:example.invalid"]
        )
        unused_dir = self.tls_dir / "unused"
        result_ca, result_cert, result_key = resolve_server_certificate(
            unused_dir, ["DNS:example.invalid"],
            cert_file=server_cert, key_file=server_key,
        )
        self.assertIsNone(result_ca)
        self.assertEqual(result_cert, Path(server_cert))
        self.assertEqual(result_key, Path(server_key))
        self.assertFalse(unused_dir.exists())

    def test_resolve_server_certificate_requires_both_cert_and_key(self):
        with self.assertRaises(RuntimeError):
            resolve_server_certificate(self.tls_dir, [], cert_file="only-cert")
        with self.assertRaises(RuntimeError):
            resolve_server_certificate(self.tls_dir, [], key_file="only-key")

    def test_resolve_server_certificate_rejects_missing_files(self):
        with self.assertRaises(RuntimeError):
            resolve_server_certificate(
                self.tls_dir, [],
                cert_file=str(self.tls_dir / "missing.crt"),
                key_file=str(self.tls_dir / "missing.key"),
            )

    def test_resolve_server_certificate_rejects_an_invalid_pair(self):
        invalid = self.tls_dir / "invalid"
        invalid.mkdir(parents=True, exist_ok=True)
        cert_file = invalid / "server.crt"
        key_file = invalid / "server.key"
        cert_file.write_text("not a certificate")
        key_file.write_text("not a key")
        with self.assertRaises(RuntimeError):
            resolve_server_certificate(invalid, [], cert_file=str(cert_file), key_file=str(key_file))

    def test_start_https_listener_fails_without_a_plaintext_fallback(self):
        with patch(
            "bureau.services.tls.ensure_tls_certificates",
            side_effect=RuntimeError("errore TLS"),
        ):
            with self.assertRaises(RuntimeError):
                start_https_listener(self.backend.app, self.tls_dir / "broken", 0)

    def test_build_https_server_serves_over_tls_until_stopped(self):
        tls_dir = self.tls_dir / "listener"
        app = isolated_env.create_test_app(home=Path(self.home.name) / "listener")
        server = build_https_server(app, tls_dir, 0)
        server.config.host = "127.0.0.1"
        result_codes = []
        events = None

        def listen():
            result_codes.append(start_https_listener(app, tls_dir, 0))

        with patch("bureau.services.tls.build_https_server", return_value=server):
            worker = threading.Thread(target=listen)
            worker.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and worker.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(server.started)
                if sys.platform == "win32":
                    async def server_loop():
                        return asyncio.get_running_loop()

                    loop = app.state.runtime.ASYNC_HOST.run(server_loop)
                    self.assertIsInstance(loop, asyncio.ProactorEventLoop)
                port = server.servers[0].sockets[0].getsockname()[1]
                url = f"https://127.0.0.1:{port}/api/tls/ca"
                context = ssl.create_default_context(cafile=str(tls_dir / "ca.crt"))
                with self.assertRaises(urllib.error.HTTPError) as result:
                    urllib.request.urlopen(url, context=context, timeout=3)
                self.assertEqual(result.exception.code, 401)
                result.exception.close()
                login = urllib.request.urlopen(urllib.request.Request(
                    f"https://127.0.0.1:{port}/api/login", method="POST",
                    data=json.dumps({"password": isolated_env.TEST_PASSWORD}).encode(),
                    headers={"Content-Type": "application/json"},
                ), context=context, timeout=3)
                with login:
                    cookie = login.headers["Set-Cookie"].split(";", 1)[0]
                # An open browser page must not hold the restart.
                events = urllib.request.urlopen(urllib.request.Request(
                    f"https://127.0.0.1:{port}/api/chat/events", headers={"Cookie": cookie},
                ), context=context, timeout=10)
                self.addCleanup(events.close)
                self.assertIn(b"id: ", events.readline())
            finally:
                if server.started:
                    app.state.request_shutdown(1)
                    if events is not None:
                        # Read through EOF, as a browser does, to finish TLS shutdown.
                        events.read()
                else:
                    server.should_exit = True
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
        self.assertEqual(result_codes, [1])
        self.assertFalse(app.state.runtime.ASYNC_HOST.started)

    def test_occupied_port_fails_startup_and_closes_the_runtime(self):
        app = isolated_env.create_test_app(home=Path(self.home.name) / "occupied")
        with socket.socket() as listener:
            listener.bind(("0.0.0.0", 0))
            listener.listen()
            with self.assertRaises(SystemExit) as failure:
                start_https_listener(app, self.tls_dir / "occupied", listener.getsockname()[1])
        self.assertNotEqual(failure.exception.code, 0)
        self.assertFalse(app.state.runtime.ASYNC_HOST.started)


if __name__ == "__main__":
    unittest.main()
