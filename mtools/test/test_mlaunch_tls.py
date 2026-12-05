import pytest

from mtools.mlaunch.mlaunch import MLaunchTool
from mtools.mlaunch.tls_args import (
    NIST_TLS12_CIPHERS,
    NIST_TLS13_SUITES,
    TlsArgsMixin,
)
from mtools.util.cmdlinetool import BaseCmdLineTool


def test_tls_methods_stay_on_mlaunch():
    assert issubclass(MLaunchTool, TlsArgsMixin)
    for name in ('_get_ssl_server_args', '_get_ssl_pymongo_options',
                 '_get_tls_server_args', '_get_tls_pymongo_options'):
        assert callable(getattr(MLaunchTool, name))


def _parsed_tool(arg_str, tmp_path, server_version='6.0.0'):
    """Parse init arguments without starting mongod."""
    tool = MLaunchTool.__new__(MLaunchTool)
    BaseCmdLineTool.__init__(tool)
    tool.current_version = server_version
    tool.init = lambda: None
    tool.run('%s --dir %s' % (arg_str, tmp_path))
    return tool


@pytest.mark.parametrize('mode,prefix', [
    ('requireTLS', 'tls'),
    ('preferTLS', 'tls'),
    ('requireSSL', 'ssl'),
    ('preferSSL', 'ssl'),
    ('disabled', 'tls'),
    ('disabled', 'ssl'),
])
def test_security_mode_argv_and_pymongo(tmp_path, mode, prefix):
    flag = '--%sMode' % prefix
    tool = _parsed_tool('init --single %s %s' % (flag, mode), tmp_path)
    argv = getattr(tool, '_get_%s_server_args' % prefix)()
    options = getattr(tool, '_get_%s_pymongo_options' % prefix)(tool.args)
    assert argv == ' --%sMode "%s"' % (prefix, mode)
    expected = {'tls': True}
    if prefix == 'ssl':
        expected['tlsAllowInvalidCertificates'] = True
    assert options == expected
    other = 'ssl' if prefix == 'tls' else 'tls'
    assert getattr(tool, '_get_%s_server_args' % other)() == ''
    assert getattr(tool, '_get_%s_pymongo_options' % other)(tool.args) == {}


def test_tls_file_options_keep_their_pymongo_names(tmp_path):
    ca = tmp_path / 'ca.pem'
    client = tmp_path / 'client.pem'
    ca.write_text('ca\n')
    client.write_text('client\n')
    tool = _parsed_tool(
        'init --single --tlsMode requireTLS --tlsCAFile %s '
        '--tlsClientCertificateKeyFile %s' % (ca, client), tmp_path)
    assert ' --tlsMode "requireTLS"' in tool._get_tls_server_args()
    assert ' --tlsCAFile "%s"' % ca in tool._get_tls_server_args()
    assert 'tlsClientCertificateKeyFile' not in tool._get_tls_server_args()
    assert tool._get_tls_pymongo_options(tool.args) == {
        'tls': True,
        'tlsCAFile': str(ca),
        'tlsCertificateKeyFile': str(client),
    }


def test_ssl_file_options_use_the_tls_pymongo_names(tmp_path):
    ca = tmp_path / 'ca.pem'
    client = tmp_path / 'client.pem'
    ca.write_text('ca\n')
    client.write_text('client\n')
    tool = _parsed_tool(
        'init --single --sslMode requireSSL --sslCAFile %s '
        '--sslClientCertificate %s' % (ca, client), tmp_path)
    assert ' --sslMode "requireSSL"' in tool._get_ssl_server_args()
    assert ' --sslCAFile "%s"' % ca in tool._get_ssl_server_args()
    assert tool._get_ssl_pymongo_options(tool.args) == {
        'tls': True,
        'tlsAllowInvalidCertificates': True,
        'tlsCAFile': str(ca),
        'tlsCertificateKeyFile': str(client),
    }


def _init_help(tool):
    parser = tool.argparser._subparsers._group_actions[0].choices['init']
    return parser.format_help()


def test_deprecated_ssl_flags_reach_the_server_argv(tmp_path):
    tool = _parsed_tool(
        'init --single --sslOnNormalPorts --sslWeakCertificateValidation',
        tmp_path)
    assert tool._get_ssl_server_args() == (
        ' --sslOnNormalPorts --sslWeakCertificateValidation')
    assert tool._get_tls_server_args() == ''


def test_ssl_flags_and_tls1_3_are_in_help(tmp_path):
    tool = _parsed_tool('init --single', tmp_path)
    help_text = _init_help(tool)
    assert '--sslOnNormalPorts' in help_text
    assert '--sslWeakCertificateValidation' in help_text
    assert '[TLS1_0,TLS1_1,TLS1_2,TLS1_3]' in help_text
    assert '--sslOnNormalPorts' not in tool._get_ssl_server_args()


def test_nist_ciphers_become_startup_parameters(tmp_path):
    tool = _parsed_tool(
        'init --single --tlsMode requireTLS --nistCiphers', tmp_path)
    argv = tool._get_tls_server_args()
    assert '--nistCiphers' not in argv
    assert '--opensslCipherConfig "' not in argv
    assert (' --setParameter "opensslCipherConfig=%s"' %
            NIST_TLS12_CIPHERS) in argv
    assert (' --setParameter "opensslCipherSuiteConfig=%s"' %
            NIST_TLS13_SUITES) in argv
    assert ' --tlsMode "requireTLS"' in argv
    assert tool._get_tls_pymongo_options(tool.args) == {'tls': True}


def test_explicit_suite_replaces_the_tls13_half(tmp_path):
    tool = _parsed_tool(
        'init --single --nistCiphers '
        '--opensslCipherSuiteConfig TLS_AES_128_GCM_SHA256', tmp_path)
    argv = tool._get_tls_server_args()
    assert 'opensslCipherSuiteConfig=TLS_AES_128_GCM_SHA256' in argv
    assert NIST_TLS13_SUITES not in argv
    assert 'opensslCipherConfig=%s' % NIST_TLS12_CIPHERS in argv


def test_explicit_cipher_without_the_nist_flag(tmp_path):
    tool = _parsed_tool(
        'init --single --opensslCipherConfig HIGH', tmp_path)
    assert tool._get_tls_server_args() == (
        ' --setParameter "opensslCipherConfig=HIGH"')
    assert tool._get_tls_pymongo_options(tool.args) == {}


def test_nist_ciphers_before_5_0_skip_tls13(tmp_path):
    tool = _parsed_tool(
        'init --single --nistCiphers', tmp_path, server_version='4.4.0')
    argv = tool._get_tls_server_args()
    assert 'opensslCipherConfig=%s' % NIST_TLS12_CIPHERS in argv
    assert 'opensslCipherSuiteConfig' not in argv
    assert '--opensslCipherSuiteConfig' not in _init_help(tool)


def test_cipher_flags_are_in_help(tmp_path):
    tool = _parsed_tool('init --single', tmp_path)
    help_text = _init_help(tool)
    assert '--nistCiphers' in help_text
    assert '--opensslCipherConfig' in help_text
    assert '--opensslCipherSuiteConfig' in help_text


def test_omitted_cipher_flags_are_absent_from_parsed_args(tmp_path):
    """An upgrade must not add default keys to a saved init command."""
    tool = _parsed_tool('init --single', tmp_path)
    for key in ('nistCiphers', 'opensslCipherConfig',
                'opensslCipherSuiteConfig'):
        assert key not in tool.args
    # A pre-upgrade .mlaunch_startup has no cipher keys. Re-parsing the
    # same command must still compare equal.
    saved = {k: v for k, v in tool.args.items()}
    again = _parsed_tool('init --single', tmp_path)
    assert again.args == saved


def test_nist_ciphers_on_4_0_become_tls12_setparameter(tmp_path):
    tool = _parsed_tool(
        'init --single --nistCiphers', tmp_path, server_version='4.0.0')
    assert tool.unknown_args == []
    argv = tool._get_tls_server_args()
    assert 'opensslCipherConfig=%s' % NIST_TLS12_CIPHERS in argv
    assert 'opensslCipherSuiteConfig' not in argv
    assert '--nistCiphers' not in argv
    assert '--nistCiphers' in _init_help(tool)
    assert '--opensslCipherSuiteConfig' not in _init_help(tool)


def test_explicit_cipher_on_4_0_is_not_forwarded_verbatim(tmp_path):
    tool = _parsed_tool(
        'init --single --opensslCipherConfig HIGH', tmp_path,
        server_version='4.0.0')
    assert tool.unknown_args == []
    assert tool._get_tls_server_args() == (
        ' --setParameter "opensslCipherConfig=HIGH"')
