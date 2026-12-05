#!/usr/bin/env python3
"""TLS and SSL argument builders for mlaunch."""

from packaging import version

# TLS 1.3 AEAD suites. AES-256 is the suite a completed ML-DSA handshake
# negotiated, and AES-128 stays approved. ChaCha20-Poly1305 is not a NIST
# cipher. TLS 1.2 keeps ECDHE with AES-GCM: no SHA-1, DSA, CBC, or static
# RSA key exchange.
NIST_TLS13_SUITES = 'TLS_AES_256_GCM_SHA384:TLS_AES_128_GCM_SHA256'
NIST_TLS12_CIPHERS = (
    'ECDHE-ECDSA-AES256-GCM-SHA384:'
    'ECDHE-RSA-AES256-GCM-SHA384:'
    'ECDHE-ECDSA-AES128-GCM-SHA256:'
    'ECDHE-RSA-AES128-GCM-SHA256'
)

# These argparse dests are mongod startup parameters, not --tls flags.
# mongod accepts them only as --setParameter and only on Linux and BSD.
_CIPHER_PARAMETER_DESTS = {
    'nistCiphers',
    'opensslCipherConfig',
    'opensslCipherSuiteConfig',
}

# PyMongo stores these as True. Every other mapped option keeps its value.
_PYMONGO_TRUE_FLAGS = {
    'ssl': (
        'sslAllowInvalidCertificates',
        'sslAllowInvalidHostnames',
    ),
    'tls': (
        'tlsAllowInvalidCertificates',
        'tlsAllowInvalidHostnames',
    ),
}

# SSL names are the pre-4.2 spellings. TLS names are the client-side options
# that PyMongo accepts under a different key.
_PYMONGO_RENAMES = {
    'ssl': {
        'sslClientCertificate': 'tlsCertificateKeyFile',
        'sslClientPEMKeyPassword': 'tlsCertificateKeyFilePassword',
        'sslAllowInvalidCertificates': 'tlsAllowInvalidCertificates',
        'sslAllowInvalidHostnames': 'tlsAllowInvalidHostnames',
        'sslCAFile': 'tlsCAFile',
        'sslCRLFile': 'tlsCRLFile',
    },
    'tls': {
        'tlsClientCertificateKeyFile': 'tlsCertificateKeyFile',
        'tlsClientCertificateKeyFilePassword': 'tlsCertificateKeyFilePassword',
        'tlsAllowInvalidCertificates': 'tlsAllowInvalidCertificates',
        'tlsAllowInvalidHostnames': 'tlsAllowInvalidHostnames',
        'tlsCAFile': 'tlsCAFile',
        'tlsCRLFile': 'tlsCRLFile',
    },
}


class TlsArgsMixin(object):
    """Build mongod argv and PyMongo options from the TLS/SSL parsers."""

    def _get_ssl_server_args(self):
        return self._security_server_args('ssl')

    def _get_tls_server_args(self):
        return self._security_server_args('tls')

    def _get_ssl_pymongo_options(self, args):
        return self._security_pymongo_options(args, 'ssl')

    def _get_tls_pymongo_options(self, args):
        return self._security_pymongo_options(args, 'tls')

    def _security_server_args(self, prefix):
        """Join set TLS/SSL options into a mongod argument string."""
        s = ''
        server_args = getattr(self, '%s_server_args' % prefix, None)
        if not server_args:
            # MongoDB < 4.2 has no TLS argument group. Still emit
            # cipher setParameters from independently registered flags.
            if prefix == 'tls':
                return self._cipher_set_parameters()
            return s

        shared_args = getattr(self, '%s_args' % prefix)
        for parser in shared_args, server_args:
            for action in parser._group_actions:
                name = action.dest
                if name in _CIPHER_PARAMETER_DESTS:
                    continue
                value = self.args.get(name)
                if value:
                    if value is True:
                        s += ' --%s' % (name,)
                    else:
                        s += ' --%s "%s"' % (name, value)

        if prefix == 'tls':
            s += self._cipher_set_parameters()
        return s

    def _cipher_set_parameters(self):
        """Return NIST or explicit cipher lists as mongod startup parameters.

        ``--nistCiphers`` fills whichever half the user did not set.
        ``opensslCipherSuiteConfig`` is MongoDB 5.0 or newer.
        """
        args = self.args or {}
        cipher = args.get('opensslCipherConfig')
        suite = args.get('opensslCipherSuiteConfig')
        if args.get('nistCiphers'):
            if not cipher:
                cipher = NIST_TLS12_CIPHERS
            if not suite and self._tls13_cipher_suites_supported():
                suite = NIST_TLS13_SUITES
        parts = []
        if cipher:
            parts.append(self._set_parameter('opensslCipherConfig', cipher))
        if suite:
            parts.append(
                self._set_parameter('opensslCipherSuiteConfig', suite))
        return ''.join(parts)

    def _tls13_cipher_suites_supported(self):
        """opensslCipherSuiteConfig arrived in MongoDB 5.0."""
        current = getattr(self, 'current_version', None) or '0.0.0'
        if current == '0.0.0':
            return True
        return version.parse(current) >= version.parse('5.0.0')

    @staticmethod
    def _set_parameter(name, value):
        return ' --setParameter "%s=%s"' % (name, value)

    def _security_pymongo_options(self, args, prefix):
        """Map parsed TLS/SSL options onto PyMongo client keyword names."""
        opts = {}
        server_args = getattr(self, '%s_server_args' % prefix, None)
        if not server_args:
            return opts

        renames = _PYMONGO_RENAMES[prefix]
        true_flags = _PYMONGO_TRUE_FLAGS[prefix]
        for action in server_args._group_actions:
            if action.dest in _CIPHER_PARAMETER_DESTS:
                continue
            value = args.get(action.dest)
            if value:
                opts['tls'] = True
                # A set SSL server option implies this PyMongo flag.
                if prefix == 'ssl':
                    opts['tlsAllowInvalidCertificates'] = True

        shared_args = getattr(self, '%s_args' % prefix)
        client_args = getattr(self, '%s_client_args' % prefix)
        for parser in shared_args, client_args:
            for action in parser._group_actions:
                name = action.dest
                value = args.get(name)
                if value:
                    opts['tls'] = True
                    if name in renames:
                        renamed = renames[name]
                        if name in true_flags:
                            opts[renamed] = True
                        else:
                            opts[renamed] = value

        return opts
