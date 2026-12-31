"""Local certificate generation and HTTPS listener startup."""

import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

logger = logging.getLogger(__name__)

_SERVER_CERT_VALIDITY_DAYS = 398


def _macos_network_identity():
    """Return the Bonjour name and interface addresses: macOS has no `ip` command."""
    outputs = []
    for command in (["/usr/sbin/scutil", "--get", "LocalHostName"], ["/sbin/ifconfig", "-a"]):
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", timeout=3,
            )
            outputs.append(result.stdout if result.returncode == 0 else "")
        except (OSError, subprocess.SubprocessError):
            logger.warning("Impossibile rilevare gli indirizzi di rete locali")
            outputs.append("")
    local_name, interfaces = outputs
    addresses = set(re.findall(r"^\s+inet6? (\S+)", interfaces, re.MULTILINE))
    return local_name.strip().lower(), addresses


def collect_tls_subject_alt_names():
    """Collect hostnames and private IP addresses used to reach the service."""
    names = {"DNS:localhost", "IP:127.0.0.1", "IP:::1"}
    for hostname in (socket.gethostname(), socket.getfqdn()):
        hostname = hostname.rstrip(".").lower()
        if len(hostname) <= 253 and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in hostname.split(".")
        ):
            names.add(f"DNS:{hostname}")

    addresses = set()
    if sys.platform == "darwin":
        local_name, addresses = _macos_network_identity()
        if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", local_name):
            names.add(f"DNS:{local_name}.local")
    try:
        for family, *_rest, sockaddr in socket.getaddrinfo(socket.gethostname(), None):
            if family in (socket.AF_INET, socket.AF_INET6):
                addresses.add(sockaddr[0])
    except OSError:
        logger.warning("Impossibile risolvere gli indirizzi del nome host")

    ip_command = shutil.which("ip")
    if ip_command:
        try:
            result = subprocess.run(
                [ip_command, "-j", "address", "show"],
                capture_output=True, text=True, encoding="utf-8", timeout=3,
            )
            if result.returncode == 0:
                for interface in json.loads(result.stdout):
                    for address in interface.get("addr_info", []):
                        addresses.add(address.get("local", ""))
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            logger.warning("Impossibile rilevare gli indirizzi di rete locali")

    shared_address_space = ipaddress.ip_network("100.64.0.0/10")  # RFC 6598 is not covered by is_private.
    for value in addresses:
        try:
            address = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError:
            continue
        if (
            address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_unspecified
        ):
            continue
        if address.is_private or address in shared_address_space:
            names.add(f"IP:{address}")
    return sorted(names)


def _serialize_private_key(private_key):
    return private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _host_common_name():
    hostname = socket.gethostname()
    name = f"Bureau {hostname}"
    if len(name) > 64:
        digest = hashlib.sha256(hostname.encode("utf-8")).hexdigest()[:10]
        name = f"{name[:53]}-{digest}"
    return name


def _create_ca(private_key):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _host_common_name())])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(private_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .sign(private_key, hashes.SHA256())
    )


def _normalize_subject_alt_names(subject_alt_names):
    names = sorted(set(subject_alt_names) | {
        "DNS:localhost", "IP:127.0.0.1", "IP:::1",
    })
    if any(not re.fullmatch(
        r"(?:DNS:[a-z0-9.-]{1,253}|IP:(?:[0-9a-fA-F:.]+))", name
    ) for name in names):
        raise ValueError("nome alternativo del certificato non valido")
    normalized = set()
    general_names = []
    for name in names:
        value = name[4:] if name.startswith("DNS:") else name[3:]
        if name.startswith("DNS:"):
            normalized.add(f"DNS:{value}")
            general_names.append(x509.DNSName(value))
        else:
            address = ipaddress.ip_address(value)
            normalized.add(f"IP:{address}")
            general_names.append(x509.IPAddress(address))
    return normalized, general_names


def _certificate_subject_alt_names(certificate):
    try:
        extension = certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound:
        return None
    names = set()
    for name in extension:
        if isinstance(name, x509.DNSName):
            names.add(f"DNS:{name.value}")
        elif isinstance(name, x509.IPAddress):
            names.add(f"IP:{name.value}")
        else:
            return None
    return names


def _create_server_certificate(ca_certificate, ca_key, server_key, general_names):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _host_common_name())])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_certificate.subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(
            now + timedelta(days=_SERVER_CERT_VALIDITY_DAYS) - timedelta(minutes=5)
        )
        .add_extension(x509.SubjectAlternativeName(general_names), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(server_key.public_key()),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )


def ensure_tls_certificates(tls_dir, subject_alt_names):
    """Create a persistent private CA and renew the certificate when SANs change."""
    tls_dir = Path(tls_dir)
    tls_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    tls_dir.chmod(0o700)
    ca_cert = tls_dir / "ca.crt"
    ca_key = tls_dir / "ca.key"
    server_cert = tls_dir / "server.crt"
    server_key = tls_dir / "server.key"
    if ca_cert.exists() != ca_key.exists():
        raise RuntimeError(f"configurazione CA incompleta in {tls_dir}")

    expected_names, general_names = _normalize_subject_alt_names(subject_alt_names)
    with tempfile.TemporaryDirectory(prefix=".tls-", dir=tls_dir) as temporary:
        temporary = Path(temporary)
        if not ca_cert.exists():
            generated_ca_key = temporary / "ca.key"
            generated_ca_cert = temporary / "ca.crt"
            private_ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
            certificate = _create_ca(private_ca_key)
            generated_ca_key.write_bytes(_serialize_private_key(private_ca_key))
            os.chmod(generated_ca_key, 0o600)
            generated_ca_cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
            os.replace(generated_ca_key, ca_key)
            os.replace(generated_ca_cert, ca_cert)

        try:
            private_ca_key = serialization.load_pem_private_key(
                ca_key.read_bytes(), password=None,
            )
            ca_certificate = x509.load_pem_x509_certificate(ca_cert.read_bytes())
        except (OSError, TypeError, ValueError) as exc:
            raise RuntimeError(f"CA non valida in {tls_dir}: {exc}") from exc
        if private_ca_key.public_key().public_numbers() != ca_certificate.public_key().public_numbers():
            raise RuntimeError(f"chiave e certificato CA non corrispondono in {tls_dir}")

        if not server_key.exists():
            generated_server_key = temporary / "server.key"
            private_server_key = rsa.generate_private_key(
                public_exponent=65537, key_size=2048,
            )
            generated_server_key.write_bytes(_serialize_private_key(private_server_key))
            os.chmod(generated_server_key, 0o600)
            os.replace(generated_server_key, server_key)
        else:
            try:
                private_server_key = serialization.load_pem_private_key(
                    server_key.read_bytes(), password=None,
                )
            except (OSError, TypeError, ValueError) as exc:
                raise RuntimeError(f"chiave server non valida in {server_key}: {exc}") from exc
        os.chmod(ca_key, 0o600)
        os.chmod(server_key, 0o600)

        existing_certificate = None
        if server_cert.is_file():
            try:
                existing_certificate = x509.load_pem_x509_certificate(
                    server_cert.read_bytes()
                )
            except ValueError:
                pass

        current_time = datetime.now(timezone.utc)
        certificate_matches = (
            existing_certificate is not None
            and _certificate_subject_alt_names(existing_certificate) == expected_names
            and existing_certificate.public_key().public_numbers()
            == private_server_key.public_key().public_numbers()
            and existing_certificate.issuer == ca_certificate.subject
            and existing_certificate.not_valid_before_utc <= current_time
            and existing_certificate.not_valid_after_utc > current_time
        )
        if not certificate_matches:
            generated_server_cert = temporary / "server.crt"
            certificate = _create_server_certificate(
                ca_certificate, private_ca_key, private_server_key, general_names,
            )
            generated_server_cert.write_bytes(
                certificate.public_bytes(serialization.Encoding.PEM)
            )
            os.replace(generated_server_cert, server_cert)
    return ca_cert, server_cert, server_key


def resolve_server_certificate(tls_dir, subject_alt_names, cert_file=None, key_file=None):
    """Resolve the certificate and key for the HTTPS server."""
    if bool(cert_file) != bool(key_file):
        raise RuntimeError(
            "certificato e chiave TLS vanno indicati entrambi o nessuno dei due"
        )
    if not cert_file:
        return ensure_tls_certificates(tls_dir, subject_alt_names)
    cert_file, key_file = Path(cert_file), Path(key_file)
    if not cert_file.is_file() or not key_file.is_file():
        raise RuntimeError(
            f"certificato o chiave TLS non trovati: {cert_file}, {key_file}"
        )
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(cert_file), str(key_file))
    except ssl.SSLError as exc:
        raise RuntimeError(f"certificato o chiave TLS non validi: {exc}") from exc
    return None, cert_file, key_file


class BureauServer(uvicorn.Server):
    """End idle event streams first: they never finish on their own and would
    hold every shutdown for the whole graceful timeout."""

    async def shutdown(self, sockets=None):
        close_event_streams = getattr(self.config.app.state, "close_event_streams", None)
        if close_event_streams is not None:
            close_event_streams()
        await super().shutdown(sockets)


def build_https_server(app, tls_dir, port, cert_file=None, key_file=None):
    """Build the HTTPS ASGI server without starting the listener."""
    ca_cert, server_cert, server_key = resolve_server_certificate(
        tls_dir, collect_tls_subject_alt_names(), cert_file, key_file,
    )
    loop = (
        "bureau.services.windows_loop:new_event_loop"
        if sys.platform == "win32" else "asyncio"
    )
    server = BureauServer(uvicorn.Config(
        app, host="0.0.0.0", port=port, loop=loop, http="h11",
        lifespan="on", workers=1, reload=False, proxy_headers=False,
        ws="none", access_log=False, log_config=None, timeout_graceful_shutdown=10,
        ssl_certfile=str(server_cert), ssl_keyfile=str(server_key),
    ))
    logger.info(
        "HTTPS in avvio sulla porta %s%s", port,
        f"; certificato CA: {ca_cert}" if ca_cert else "; certificato fornito",
    )
    return server


def start_https_listener(app, tls_dir, port, cert_file=None, key_file=None):
    """Start and block on the single HTTPS listener of the service."""
    server = build_https_server(app, tls_dir, port, cert_file, key_file)
    exit_code = 0

    def request_shutdown(code):
        nonlocal exit_code
        exit_code = code
        server.should_exit = True

    app.state.request_shutdown = request_shutdown
    try:
        server.run()
    finally:
        del app.state.request_shutdown
    return exit_code or int(not server.started)
