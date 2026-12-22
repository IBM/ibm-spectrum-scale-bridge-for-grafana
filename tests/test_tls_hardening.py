import datetime
import shutil
import socket
import ssl
import tempfile
import threading
import unittest
import warnings
from unittest import mock

from cheroot import server as cheroot_server
from cheroot import wsgi as cheroot_wsgi

from source import zimonGrafanaIntf as intf

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
except ImportError:  # pragma: no cover
    x509 = None

TLS = ssl.TLSVersion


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


def _wsgi_app(environ, start_response):
    start_response('200 OK', [('Content-Type', 'text/plain')])
    return [b'ok']


class _ClientCannotOffer(Exception):
    """The local TLS client itself cannot offer the requested version/cipher."""


@unittest.skipIf(x509 is None, 'cryptography package not installed')
class TlsHardeningTest(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        _write_self_signed(self.tmpdir)
        self.cert = self.tmpdir + '/cert.pem'
        self.key = self.tmpdir + '/privkey.pem'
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

    def _serve(self, cp_server):
        """Serve a trivial WSGI app over TLS using the settings the bridge put on cp_server.

        This mirrors what CherryPy does with ssl_context (cheroot builtin adapter
        with adapter.context replaced), without starting the global CherryPy engine.
        Returns the port the server listens on.
        """
        adapter_class = cheroot_server.get_ssl_adapter_class(cp_server.ssl_module)
        adapter = adapter_class(cp_server.ssl_certificate, cp_server.ssl_private_key,
                                cp_server.ssl_certificate_chain, cp_server.ssl_ciphers)
        adapter.context = cp_server.ssl_context
        httpd = cheroot_wsgi.Server(('127.0.0.1', 0), _wsgi_app)
        httpd.error_log = lambda *args, **kwargs: None  # refused handshakes are expected here
        httpd.ssl_adapter = adapter
        httpd.prepare()
        thread = threading.Thread(target=httpd.serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(httpd.stop)
        return httpd.bind_addr[1]

    def _handshake(self, port, min_version, max_version, ciphers=None):
        """Try a TLS handshake. Returns (version, cipher) or None if the server refused."""
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', DeprecationWarning)
                ctx.minimum_version = min_version
                ctx.maximum_version = max_version
            if ciphers:
                ctx.set_ciphers(ciphers)
        except (ValueError, ssl.SSLError) as e:
            raise _ClientCannotOffer(str(e))
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=5) as raw:
                with ctx.wrap_socket(raw, server_hostname='localhost') as tls:
                    return tls.version(), tls.cipher()[0]
        except ssl.SSLError as e:
            if 'NO_PROTOCOLS_AVAILABLE' in str(e) or 'NO_CIPHERS_AVAILABLE' in str(e):
                raise _ClientCannotOffer(str(e))
            return None
        except (ConnectionResetError, ConnectionAbortedError, socket.timeout):
            return None

    def _assert_refused(self, port, min_version, max_version, ciphers=None):
        """Assert the server refuses this handshake.

        If the local TLS client cannot even make the probe (for example a crypto
        policy that forbids TLS 1.0/1.1), nothing can be concluded about the server,
        so that single probe is skipped instead of the whole test.
        """
        try:
            result = self._handshake(port, min_version, max_version, ciphers)
        except _ClientCannotOffer:
            return
        self.assertIsNone(result, 'server unexpectedly accepted the handshake: %s' % (result,))

    def _assert_accepted(self, port, min_version, max_version, ciphers=None):
        result = self._handshake(port, min_version, max_version, ciphers)
        self.assertIsNotNone(result, 'server refused a handshake it should accept')
        return result

    # --- context built by create_ssl_context() ---

    def test_ssl_context_is_hardened(self):
        ctx = intf.create_ssl_context(self.cert, self.key)
        self.assertGreaterEqual(ctx.minimum_version, TLS.TLSv1_2)
        self.assertTrue(ctx.options & ssl.OP_NO_RENEGOTIATION)

    def test_ssl_context_tls12_ciphers_are_ecdhe_aead_only(self):
        # A default context also offers CBC and non-ECDHE TLS 1.2 suites, so this
        # fails if the cipher restriction is removed, on any host/OpenSSL version.
        ctx = intf.create_ssl_context(self.cert, self.key)
        tls12 = [c['name'] for c in ctx.get_ciphers() if c['protocol'] == 'TLSv1.2']
        self.assertTrue(tls12, 'no TLS 1.2 ciphers enabled')
        for name in tls12:
            self.assertTrue(name.startswith('ECDHE-'), name)
            self.assertTrue('GCM' in name or 'CHACHA20' in name, name)

    # --- servers get the context ---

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

    # --- real handshakes against each server ---

    def _check_handshakes(self, binder):
        port = self._serve(self._bind(binder, self.https_args))
        self._assert_accepted(port, TLS.TLSv1_2, TLS.TLSv1_2)
        self._assert_accepted(port, TLS.TLSv1_3, TLS.TLSv1_3)
        self._assert_accepted(port, TLS.TLSv1_2, TLS.TLSv1_2, 'ECDHE-RSA-AES128-GCM-SHA256')
        self._assert_refused(port, TLS.TLSv1, TLS.TLSv1)
        self._assert_refused(port, TLS.TLSv1_1, TLS.TLSv1_1)
        # Suites a default OpenSSL 3.x server context still accepts, but the bridge must not:
        # CBC with ECDHE, and AEAD without ECDHE. Older suites such as AES128-SHA are already
        # off by default, so they would not catch a regression.
        for suite in ('ECDHE-RSA-AES128-SHA256', 'ECDHE-RSA-AES256-SHA384',
                      'DHE-RSA-AES128-GCM-SHA256', 'DHE-RSA-AES256-GCM-SHA384'):
            self._assert_refused(port, TLS.TLSv1_2, TLS.TLSv1_2, suite)
        self._assert_refused(port, TLS.TLSv1_2, TLS.TLSv1_2, 'AES128-SHA')

    def test_opentsdb_server_handshakes(self):
        self._check_handshakes(intf.bind_opentsdb_server)

    def test_prometheus_server_handshakes(self):
        self._check_handshakes(intf.bind_prometheus_server)


if __name__ == '__main__':
    unittest.main()
