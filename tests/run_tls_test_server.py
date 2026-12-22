import os
import sys
import cherrypy

# Add bridge source directory to sys.path
sys.path.insert(0, '/opt/IBM/bridge')
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'source')))

try:
    import zimonGrafanaIntf as intf
except ImportError:
    from source import zimonGrafanaIntf as intf

cert_path = os.environ.get('TLS_CERT', '/etc/bridge_ssl/certs/cert.pem')
key_path = os.environ.get('TLS_KEY', '/etc/bridge_ssl/certs/privkey.pem')
port = int(os.environ.get('TLS_PORT', '8443'))


class Root:
    @cherrypy.expose
    def index(self):
        return 'ok'


if __name__ == '__main__':
    cherrypy.config.update({
        'server.socket_host': '0.0.0.0',
        'server.socket_port': port,
        'server.ssl_module': 'builtin',
        'server.ssl_certificate': cert_path,
        'server.ssl_private_key': key_path,
        'server.ssl_context': intf.create_ssl_context(cert_path, key_path),
        'engine.autoreload.on': False,
    })

    print(f"Starting test CherryPy TLS server on port {port} with cert={cert_path}...")
    sys.stdout.flush()
    cherrypy.quickstart(Root(), '/')
