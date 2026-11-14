"""Private installation CA and TLS listener support (Python 3.10+).

One protected tls-identity.pem atomically holds both key/certificate pairs. Keeping
an identity in one file prevents interrupted renewal/reset from mixing pairs.
Only ca_pem is public. No filesystem work occurs at import time.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import ipaddress
import os
from pathlib import Path
import re
import ssl
import tempfile
from http.server import ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import private_files

IDENTITY = 'tls-identity.pem'
PUBLIC_CA = 'mondocraft-ca.crt'
PEM = re.compile(rb'-----BEGIN ([A-Z ]+)-----.*?-----END \1-----\s*', re.S)


def _now(value=None):
    value = value or datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _date(cert, field):
    # cryptography 41 is supported; newer versions expose aware UTC properties.
    if hasattr(cert, field + '_utc'):
        return getattr(cert, field + '_utc')
    return getattr(cert, field).replace(tzinfo=timezone.utc)


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


def _private(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _public(key):
    return key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)


def _name(text):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def addresses(hosts):
    return frozenset(ipaddress.IPv4Address(h) for h in hosts)


@dataclass
class Identity:
    ca_key: object
    ca: x509.Certificate
    key: object
    leaf: x509.Certificate

    @property
    def ca_pem(self):
        return self.ca.public_bytes(serialization.Encoding.PEM)

    @property
    def fingerprint(self):
        return ':'.join(f'{b:02X}' for b in self.ca.fingerprint(hashes.SHA256()))

    def encode(self):
        # SSLContext reads the first private key and the leaf-first certificate chain.
        return (_private(self.key) + self.leaf.public_bytes(serialization.Encoding.PEM)
                + self.ca_pem + _private(self.ca_key))

    @classmethod
    def decode(cls, data):
        blocks = list(PEM.finditer(data))
        if len(blocks) != 4 or b''.join(m.group() for m in blocks).strip() != data.strip():
            raise ValueError('Invalid TLS identity. Reset certificate on the Mondocraft computer.')
        kinds = [m.group(1) for m in blocks]
        if kinds != [b'PRIVATE KEY', b'CERTIFICATE', b'CERTIFICATE', b'PRIVATE KEY']:
            raise ValueError('Invalid TLS identity layout.')
        key, leaf, ca, ca_key = [m.group() for m in blocks]
        result = cls(serialization.load_pem_private_key(ca_key, None), x509.load_pem_x509_certificate(ca),
                     serialization.load_pem_private_key(key, None), x509.load_pem_x509_certificate(leaf))
        result.validate()
        return result

    def validate(self, now=None, hosts=None, leaf_time=False):
        now = _now(now)
        for key, cert in ((self.ca_key, self.ca), (self.key, self.leaf)):
            if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 3072 or _public(key) != _public(cert):
                raise ValueError('TLS certificate and RSA key do not match.')
            if cert.signature_hash_algorithm.name != 'sha256':
                raise ValueError('Invalid TLS signature algorithm.')
            self.ca.public_key().verify(cert.signature, cert.tbs_certificate_bytes,
                                        padding.PKCS1v15(), cert.signature_hash_algorithm)
        if self.ca.issuer != self.ca.subject or self.leaf.issuer != self.ca.subject:
            raise ValueError('Invalid TLS certificate issuer.')
        ca_basic = self.ca.extensions.get_extension_for_class(x509.BasicConstraints).value
        leaf_basic = self.leaf.extensions.get_extension_for_class(x509.BasicConstraints).value
        ca_usage = self.ca.extensions.get_extension_for_class(x509.KeyUsage).value
        leaf_usage = self.leaf.extensions.get_extension_for_class(x509.KeyUsage).value
        if (not ca_basic.ca or ca_basic.path_length != 0 or leaf_basic.ca or not ca_usage.key_cert_sign
                or not ca_usage.crl_sign or not leaf_usage.digital_signature or not leaf_usage.key_encipherment
                or leaf_usage.key_cert_sign or leaf_usage.crl_sign
                or ExtendedKeyUsageOID.SERVER_AUTH not in self.leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value):
            raise ValueError('Invalid TLS certificate constraints.')
        if not _date(self.ca, "not_valid_before") <= now < _date(self.ca, "not_valid_after"):
            raise ValueError('TLS CA is expired or not yet valid. Reset certificate and import the new CA on clients.')
        if _date(self.leaf, "not_valid_after") > _date(self.ca, "not_valid_after"):
            raise ValueError('TLS leaf outlives its CA.')
        if leaf_time and not _date(self.leaf, "not_valid_before") <= now < _date(self.leaf, "not_valid_after"):
            raise ValueError('TLS server certificate is expired or not yet valid.')
        sans = self.leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if any(not isinstance(v, x509.IPAddress) for v in sans):
            raise ValueError('TLS identity must use IP addresses.')
        if hosts is not None and frozenset(sans.get_values_for_type(x509.IPAddress)) != addresses(hosts):
            raise ValueError('TLS certificate addresses do not match the listener.')

    def renew(self, hosts, now=None):
        now = _now(now)
        self.validate(now)
        key = _key()
        leaf = (x509.CertificateBuilder().subject_name(_name('Mondocraft LAN')).issuer_name(self.ca.subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(min(now + timedelta(days=90), _date(self.ca, "not_valid_after")))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, False, False), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(a) for a in sorted(addresses(hosts))]), critical=False)
                .sign(self.ca_key, hashes.SHA256()))
        result = Identity(self.ca_key, self.ca, key, leaf)
        result.validate(now, hosts, leaf_time=True)
        return result


def create(hosts, now=None):
    now = _now(now)
    key = _key()
    name = _name('Mondocraft private installation CA')
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
          .not_valid_after(now + timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .sign(key, hashes.SHA256()))
    leaf_key = _key()
    leaf = (x509.CertificateBuilder().subject_name(_name('Mondocraft LAN')).issuer_name(name)
            .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, False, False), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(a) for a in sorted(addresses(hosts))]), False)
            .sign(key, hashes.SHA256()))
    result = Identity(key, ca, leaf_key, leaf)
    result.validate(now, hosts, leaf_time=True)
    return result


def read(directory):
    directory = Path(directory).absolute()
    with private_files.secret_directory(directory) as checked:
        path = checked / IDENTITY
        private_files.protect_existing(path, checked)
        return Identity.decode(path.read_bytes())


def export_ca(directory, identity):
    """Keep a public, transferable certificate beside secrets/, without rewriting unchanged bytes."""
    path = Path(directory).absolute().parent / PUBLIC_CA
    if not path.is_symlink() and path.is_file() and path.read_bytes() == identity.ca_pem:
        return
    stage = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.mondocraft-ca-', suffix='.tmp', delete=False) as f:
            stage = Path(f.name)
            f.write(identity.ca_pem)
        os.replace(stage, path)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def prepare(directory, hosts, reset=False):
    """Return a validated identity; normal renewal retains the CA. No implicit CA replacement."""
    directory = Path(directory).absolute()
    path = directory / IDENTITY
    with private_files.secret_directory(directory) as checked:
        private_files.protect_existing(path, checked)
        if reset:
            identity = create(hosts)
        elif path.exists():
            identity = read(directory)
            sans = identity.leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            leaf_end = _date(identity.leaf, "not_valid_after")
            ca_end = _date(identity.ca, "not_valid_after")
            # A leaf already bounded by CA expiry cannot gain lifetime by renewal.
            # Keep it until expiry instead of rewriting it on every lifecycle poll.
            due = leaf_end - _now() < timedelta(days=30) and leaf_end < ca_end
            if due or frozenset(sans.get_values_for_type(x509.IPAddress)) != addresses(hosts):
                identity = identity.renew(hosts)
            else:
                identity.validate(hosts=hosts, leaf_time=True)
                export_ca(directory, identity)
                return identity
        else:
            if any(checked.glob('tls-*')):
                raise ValueError('Incomplete TLS identity. Reset certificate on the Mondocraft computer.')
            identity = create(hosts)
        # Validate serialization and SSL loading before replacing the current identity.
        Identity.decode(identity.encode()).validate(hosts=hosts, leaf_time=True)
        context_from_identity(directory, identity)
        private_files.atomic_write(path, identity.encode(), checked)
        export_ca(directory, identity)
        return identity


def context_from_identity(directory, identity):
    """Load through a protected, exclusive stage; never leave a mismatched key/cert on disk."""
    import secrets
    identity.validate(leaf_time=True)
    directory = Path(directory).absolute()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with private_files.secret_directory(directory) as checked:
        path = checked / ('tls-context.' + secrets.token_hex(8) + '.tmp')
        private_files.stage(path, identity.encode(), checked)
        try:
            context.load_cert_chain(str(path))
        finally:
            path.unlink(missing_ok=True)
    return context


class TLSServer(ThreadingHTTPServer):
    """Accept immediately; bounded TLS handshakes run in connection workers."""
    daemon_threads = True

    def __init__(self, address, handler, context):
        self.context = context
        super().__init__(address, handler)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(5)
            request = self.context.wrap_socket(request, server_side=True)
            request.settimeout(60)
        except (OSError, ssl.SSLError):
            request.close()
            return
        super().process_request_thread(request, client_address)
