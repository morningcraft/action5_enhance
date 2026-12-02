"""Ed25519 verification through the system OpenSSL EVP API; no private keys."""
import base64
import ctypes as C
import ctypes.util
import re

SPKI = bytes.fromhex('302a300506032b6570032100')


def public_key(pem):
    match = re.fullmatch(rb'\s*-----BEGIN PUBLIC KEY-----\s+([A-Za-z0-9+/=\r\n]+)\s+-----END PUBLIC KEY-----\s*', pem)
    if not match:
        raise ValueError('expected an Ed25519 SPKI public key')
    try:
        der = base64.b64decode(re.sub(rb'\s', b'', match[1]), validate=True)
    except ValueError:
        raise ValueError('invalid public-key encoding') from None
    if len(der) != len(SPKI) + 32 or not der.startswith(SPKI):
        raise ValueError('only Ed25519 SPKI public keys are supported')
    return der[-32:]


def verify(data, signature, pem, library=None):
    raw = public_key(pem)
    if len(signature) != 64:
        raise ValueError('Ed25519 signature must contain 64 bytes')
    path = library or C.util.find_library('crypto')
    if not path:
        raise RuntimeError('system libcrypto with Ed25519 support is required')
    try:
        lib = C.CDLL(path)
        lib.EVP_MD_CTX_new.restype = C.c_void_p
        lib.EVP_MD_CTX_free.argtypes = [C.c_void_p]
        lib.EVP_PKEY_free.argtypes = [C.c_void_p]
        lib.EVP_DigestVerifyInit.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
        lib.EVP_DigestVerifyInit.restype = C.c_int
        lib.EVP_DigestVerify.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p, C.c_size_t]
        lib.EVP_DigestVerify.restype = C.c_int
        if hasattr(lib, 'EVP_PKEY_new_raw_public_key_ex'):
            f = lib.EVP_PKEY_new_raw_public_key_ex
            f.argtypes = [C.c_void_p, C.c_char_p, C.c_void_p, C.c_void_p, C.c_size_t]
            f.restype = C.c_void_p
            key = f(None, b'ED25519', None, raw, len(raw))
        else:
            f = lib.EVP_PKEY_new_raw_public_key
            f.argtypes = [C.c_int, C.c_void_p, C.c_void_p, C.c_size_t]
            f.restype = C.c_void_p
            key = f(1087, None, raw, len(raw))  # OpenSSL NID_ED25519 (1.1.1).
    except (OSError, AttributeError):
        raise RuntimeError('libcrypto Ed25519 verification backend unavailable') from None
    if not key:
        raise RuntimeError('libcrypto cannot create an Ed25519 verification key')
    ctx = lib.EVP_MD_CTX_new()
    try:
        if not ctx or lib.EVP_DigestVerifyInit(ctx, None, None, None, key) != 1:
            raise RuntimeError('libcrypto Ed25519 verifier initialization failed')
        if lib.EVP_DigestVerify(ctx, signature, len(signature), data, len(data)) != 1:
            raise ValueError('native capability signature verification failed')
    finally:
        if ctx:
            lib.EVP_MD_CTX_free(ctx)
        lib.EVP_PKEY_free(key)
    return True
