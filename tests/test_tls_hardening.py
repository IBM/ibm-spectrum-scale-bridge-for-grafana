import datetime
import shutil
import ssl
import tempfile
import unittest
from unittest import mock

from source import zimonGrafanaIntf as intf

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
except ImportError:  # pragma: no cover
    x509 = None


def _write_self_signed(directory):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    with open(directory + '/cert.pem', 'wb') as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(directory + '/privkey.pem', 'wb') as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()))


@unittest.skipIf(x509 is None, 'cryptography package not installed')
class TlsHardeningTest(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        _write_self_signed(self.tmpdir)
        self.https_args = {'port': 8443, 'prometheus': 9250, 'protocol': 'https',
                           'tlsKeyPath': self.tmpdir,
                           'tlsCertFile': 'cert.pem', 'tlsKeyFile': 'privkey.pem'}

    def _bind(self, binder, args):
        """Run binder with a Server that records itself instead of subscribing."""
        created = []
        real_server = intf.cherrypy._cpserver.Server

        class FakeServer(real_server):
            def __init__(self):
                super().__init__()
                created.append(self)

            def subscribe(self):
                pass

        with mock.patch.object(intf.cherrypy._cpserver, 'Server', FakeServer):
            binder(args)
        return created[0]

    def test_ssl_context_is_hardened(self):
        ctx = intf.create_ssl_context(self.tmpdir + '/cert.pem', self.tmpdir + '/privkey.pem')
        self.assertGreaterEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertTrue(ctx.options & ssl.OP_NO_RENEGOTIATION)
        names = [c['name'] for c in ctx.get_ciphers()]
        self.assertFalse([n for n in names if 'DES' in n or 'RC4' in n or 'MD5' in n])

    def test_opentsdb_https_uses_ssl_context(self):
        server = self._bind(intf.bind_opentsdb_server, self.https_args)
        self.assertIsInstance(server.ssl_context, ssl.SSLContext)
        self.assertTrue(server.ssl_context.options & ssl.OP_NO_RENEGOTIATION)

    def test_prometheus_https_uses_ssl_context(self):
        server = self._bind(intf.bind_prometheus_server, self.https_args)
        self.assertIsInstance(server.ssl_context, ssl.SSLContext)
        self.assertTrue(server.ssl_context.options & ssl.OP_NO_RENEGOTIATION)

    def test_opentsdb_http_has_no_ssl_context(self):
        server = self._bind(intf.bind_opentsdb_server, {'port': 8080, 'protocol': 'http'})
        self.assertIsNone(server.ssl_context)

    def test_prometheus_http_has_no_ssl_context(self):
        server = self._bind(intf.bind_prometheus_server, {'prometheus': 9250, 'protocol': 'http'})
        self.assertIsNone(server.ssl_context)


if __name__ == '__main__':
    unittest.main()
