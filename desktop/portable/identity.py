"""Verify software versions and launcher upgrades with the existing RSA identity."""
import base64
from hashlib import file_digest, sha256
from pathlib import Path
import re
from xml.etree import ElementTree

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

VERSION_NAME = re.compile(r'[0-9]{1,4}(?:\.[0-9]{1,4}){2}')
LAUNCHER_DOMAIN = b'ArtArchive launcher v1\n'
LAUNCHER_LIMIT = 4 * 1024 ** 2


def public_key():
    xml = ElementTree.parse(Path(__file__).with_name('portable-public.xml')).getroot()
    n = int.from_bytes(base64.b64decode(xml.findtext('Modulus'), validate=True), 'big')
    e = int.from_bytes(base64.b64decode(xml.findtext('Exponent'), validate=True), 'big')
    return rsa.RSAPublicNumbers(e, n).public_key()


def manifest(path, version, domain=b'', limit=160 * 1024 ** 2):
    with path.open('rb') as stream:
        rows = stream.read(4097).splitlines()
    if (not VERSION_NAME.fullmatch(version) or len(rows) != 4 or rows[0] != version.encode('ascii')
            or not re.fullmatch(rb'[1-9][0-9]{0,8}', rows[1]) or int(rows[1]) > limit
            or not re.fullmatch(rb'[0-9a-f]{64}', rows[2])):
        raise ValueError('便携版发布清单无效')
    signature = base64.b64decode(rows[3], validate=True)
    public_key().verify(signature, domain + b'\n'.join(rows[:3]) + b'\n', padding.PKCS1v15(), hashes.SHA256())
    return int(rows[1]), rows[2].decode('ascii')


def verify_payload(folder, version):
    size, expected = manifest(folder / 'release.info', version)
    with (folder / 'ArtArchive.exe').open('rb') as stream:
        if (folder / 'ArtArchive.exe').stat().st_size != size or file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError('便携版程序校验不符')


def verified_launcher(folder, version):
    size, expected = manifest(folder / 'launcher.info', version, LAUNCHER_DOMAIN, LAUNCHER_LIMIT)
    with (folder / 'launcher.exe').open('rb') as stream:
        data = stream.read(size + 1)
    if len(data) != size or sha256(data).hexdigest() != expected:
        raise ValueError('启动器校验不符')
    return data
