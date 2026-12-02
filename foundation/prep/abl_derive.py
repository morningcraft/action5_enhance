"""Derive the reviewed engineering ABL candidate from this machine's stock ABL.

The self-built preparation route no longer asks the user for a pre-built
candidate image.  After the EDL session has twice-read and verified ``abl_a``,
this module:

1. fail-closes unless the bytes are exactly the supported stock baseline;
2. parses the Qualcomm ELF -> FV -> FFS -> GUIDed LZMA -> PE layout;
3. decompresses the UEFI payload and applies the two reviewed 4-byte patches;
4. recompresses the payload, rebuilds the 1 MiB FV/FFS image and recomputes the
   FV header checksum, the FFS header checksum and the PH2 SHA-384(PH1) entry;
5. re-parses the result and verifies the pinned payload digest, the partition
   size, both checksums, the PH2 hash entry and that the patched bytes landed.

Only the patched *payload* digest is a stable contract.  The 1 MiB output digest
also depends on the host LZMA encoder, so it is reported and pinned per session
but not required to equal the historical reference candidate byte for byte.

Nothing here is official or signed by the vendor.  The PH2 ECDSA P-384
signature cannot be regenerated offline; whether XBL enforces it is not
decidable from the host.  The candidate must only be written on a device whose
stock ABL matches the pinned baseline.
"""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from abl import abl_common as ac  # noqa: E402
from abl import abl_patch  # noqa: E402

SCHEMA = 1
STOCK_ABL_BYTES = 1048576
# Stock 1 MiB partition dump (ELF + 0x00 padding) from the reviewed baseline.
STOCK_ABL_SHA256 = 'c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469'
# Decompressed stock UEFI payload (528584 bytes) of the same baseline.
STOCK_PAYLOAD_SHA256 = '19e7e3c2f9ff464a3896d0747cc188d5b82171c8e8e171e12adf289d558a1f70'
# The one stable contract for every derived candidate.
DERIVED_PAYLOAD_SHA256 = '70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec'
DERIVED_PAYLOAD_BYTES = 528584
SPEC_PATH = HERE / 'abl' / 'specs' / 'cand_c_w22_minimal.json'
STOCK_BASELINE_ERROR = 'ABL 不是本路线支持的 stock 基线'


class AblDeriveError(RuntimeError):
    """The supplied ABL is not the pinned stock baseline or derivation failed."""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def load_spec(path=None):
    """Load and validate the pinned patch specification.

    The code constants and the shipped JSON must agree; a spec that drifts from
    either pinned digest is rejected instead of being applied.
    """
    target = Path(path) if path else SPEC_PATH
    try:
        spec = json.loads(target.read_text())
    except (OSError, ValueError) as error:
        raise AblDeriveError('ABL 派生 spec 不可读: %s' % (target,)) from error
    if not isinstance(spec, dict) or spec.get('schema') != SCHEMA:
        raise AblDeriveError('ABL 派生 spec schema 不匹配')
    expected = spec.get('expected')
    if not isinstance(expected, dict):
        raise AblDeriveError('ABL 派生 spec 缺少 expected 摘要')
    pinned = {
        'stock_abl_sha256': STOCK_ABL_SHA256,
        'stock_abl_bytes': STOCK_ABL_BYTES,
        'stock_payload_sha256': STOCK_PAYLOAD_SHA256,
        'patched_payload_sha256': DERIVED_PAYLOAD_SHA256,
        'patched_payload_size': DERIVED_PAYLOAD_BYTES,
    }
    for key, value in pinned.items():
        if expected.get(key) != value:
            raise AblDeriveError('ABL 派生 spec 的 %s 与代码基线不一致' % key)
    patches = spec.get('patches')
    if not isinstance(patches, list) or not patches:
        raise AblDeriveError('ABL 派生 spec 没有补丁')
    for index, patch in enumerate(patches):
        if not isinstance(patch, dict):
            raise AblDeriveError('ABL 补丁 #%d 不是对象' % index)
        if ('pe_rva' in patch) == ('offset' in patch):
            raise AblDeriveError('ABL 补丁 #%d 必须且只能给出 pe_rva 或 offset' % index)
        replacement = patch.get('hex')
        if not isinstance(replacement, str) or not replacement:
            raise AblDeriveError('ABL 补丁 #%d 缺少 hex 替换字节' % index)
        try:
            bytes.fromhex(replacement)
        except ValueError as error:
            raise AblDeriveError('ABL 补丁 #%d 的 hex 非法' % index) from error
        old = patch.get('old_hex')
        if not isinstance(old, str) or len(old) != len(replacement):
            raise AblDeriveError('ABL 补丁 #%d 缺少等长 old_hex 锚点' % index)
        try:
            bytes.fromhex(old)
        except ValueError as error:
            raise AblDeriveError('ABL 补丁 #%d 的 old_hex 非法' % index) from error
    return spec


def _check_stock(stock):
    if not isinstance(stock, (bytes, bytearray, memoryview)):
        raise AblDeriveError(STOCK_BASELINE_ERROR)
    stock = bytes(stock)
    if len(stock) != STOCK_ABL_BYTES or _digest(stock) != STOCK_ABL_SHA256:
        raise AblDeriveError(STOCK_BASELINE_ERROR)
    return stock


def _verify_ph2(out, metadata):
    """Prove the rebuilt PH2 hash table carries SHA-384 of the new PH1."""
    ph2 = out[metadata['auth_offset']:metadata['auth_offset'] + metadata['auth_size']]
    ph1 = out[metadata['fv_offset']:metadata['fv_offset'] + metadata['fv_length']]
    digest = hashlib.sha384(ph1).digest()
    if metadata['new_sha384_ph1'] != digest.hex():
        raise AblDeriveError('ABL 派生失败: PH1 SHA-384 记录不一致')
    if ph2.find(digest) < 0:
        raise AblDeriveError('ABL 派生失败: PH2 未包含新的 SHA-384(PH1)')
    return True


def _verify_derived(stock, out, spec, patched, applied, meta):
    """Re-open the rebuilt image and reject any structural inconsistency."""
    expected = spec['expected']
    if len(out) != STOCK_ABL_BYTES:
        raise AblDeriveError('ABL 派生失败: 输出不是 1 MiB 分区镜像')
    try:
        reparsed = ac.parse_image(out)
        recovered = ac._decompress_payload_from_image(reparsed, out)
    except ac.AblError as error:
        raise AblDeriveError('ABL 派生失败: 重新解析输出失败: %s' % error) from error
    if recovered != patched:
        raise AblDeriveError('ABL 派生失败: 重建 payload 回读不一致')
    if _digest(recovered) != expected['patched_payload_sha256']:
        raise AblDeriveError('ABL 派生失败: patched payload 摘要不符')
    if len(recovered) != expected['patched_payload_size']:
        raise AblDeriveError('ABL 派生失败: patched payload 长度不符')
    if not reparsed['fv']['checksum_valid']:
        raise AblDeriveError('ABL 派生失败: FV 头校验和不正确')
    files = reparsed['fv']['files']
    if not files or not files[0]['header_checksum_valid']:
        raise AblDeriveError('ABL 派生失败: FFS 头校验和不正确')
    if reparsed['fv']['fv_length'] != meta['sizes']['fv']:
        raise AblDeriveError('ABL 派生失败: FV 长度发生变化')
    for patch in applied:
        offset, size = patch['offset'], patch['size']
        if recovered[offset:offset + size] != bytes.fromhex(patch['new_hex']):
            raise AblDeriveError('ABL 派生失败: 补丁 #%d 的字节未落盘' % patch['index'])
    # Everything after the logical ELF extent is the partition pad and must not
    # be invented: compare it with the stock pad (both 0x00) and require zeros.
    elf_len = ac._find_elf_extent(out)
    if out[elf_len:] != stock[elf_len:] or any(out[elf_len:]):
        raise AblDeriveError('ABL 派生失败: 1 MiB 分区尾部 padding 发生变化')
    auth = meta['auth']
    if not auth.get('hash_updated') or not auth.get('hash_entries_updated'):
        raise AblDeriveError('ABL 派生失败: PH2 SHA-384(PH1) 未更新')
    _verify_ph2(out, {
        'auth_offset': reparsed['layout']['auth']['offset'],
        'auth_size': reparsed['layout']['auth']['size'],
        'fv_offset': reparsed['layout']['fv']['offset'],
        'fv_length': reparsed['layout']['fv']['size'],
        'new_sha384_ph1': auth['new_sha384_ph1'],
    })
    return {
        'size_1mib': True,
        'payload_roundtrip': True,
        'fv_checksum': True,
        'ffs_header_checksum': True,
        'ph2_hash_updated': True,
        'partition_tail_zero': True,
        'patched_bytes_present': True,
    }


def derive_abl(stock, spec=None, spec_path=None):
    """Derive the engineering ABL from one verified stock ``abl_a`` backup.

    Accepts the 1 MiB stock partition bytes and returns ``{'image', metadata}``
    as a dict.  Every failure raises :class:`AblDeriveError` before the caller
    programs anything.
    """
    stock = _check_stock(stock)
    spec = spec if spec is not None else load_spec(spec_path)
    expected = spec['expected']
    try:
        parsed = ac.parse_image(stock)
        payload = ac._decompress_payload_from_image(parsed, stock)
    except ac.AblError as error:
        raise AblDeriveError('ABL 派生失败: stock 结构无法解析: %s' % error) from error
    if _digest(payload) != expected['stock_payload_sha256']:
        raise AblDeriveError('ABL 派生失败: stock payload 摘要与基线不一致')
    try:
        patched, applied = abl_patch.apply_patches(parsed, payload, spec)
    except ac.AblError as error:
        raise AblDeriveError('ABL 派生失败: 补丁未应用: %s' % error) from error
    if _digest(patched) != expected['patched_payload_sha256']:
        raise AblDeriveError('ABL 派生失败: patched payload 摘要不符')
    if len(patched) != expected['patched_payload_size']:
        raise AblDeriveError('ABL 派生失败: patched payload 长度不符')
    try:
        out, meta = ac.rebuild_image(stock, patched, auth_mode='update',
                                     out_partition=True)
    except ac.AblError as error:
        raise AblDeriveError('ABL 派生失败: 重建镜像失败: %s' % error) from error
    checks = _verify_derived(stock, out, spec, patched, applied, meta)
    compression = meta['compression']
    auth = meta['auth']
    result = {
        'source_sha256': _digest(stock),
        'stock_payload_sha256': _digest(payload),
        'payload_sha256': _digest(patched),
        'derived_sha256': _digest(out),
        'derived_bytes': len(out),
        'payload_bytes': len(patched),
        'compression': {'mode': compression['mode'],
                        'lzma_stream_size': compression['lzma_stream_size'],
                        'delta': compression['delta']},
        'auth': {'mode': auth['mode'],
                 'hash_updated': auth.get('hash_updated'),
                 'hash_entries_updated': auth.get('hash_entries_updated'),
                 'sha384_ph1': auth.get('new_sha384_ph1'),
                 'previous_sha384_ph1': auth.get('old_sha384_ph1'),
                 'signature_valid': auth.get('signature_valid'),
                 'signature_note': auth.get('signature_note')},
        'patches': [{'index': item['index'], 'offset': item['offset'],
                     'size': item['size'], 'locator': item['locator'],
                     'old_hex': item['old_hex'], 'new_hex': item['new_hex'],
                     'comment': item.get('comment', '')} for item in applied],
        'checks': checks,
        'matches_reference_candidate':
            _digest(out) == expected.get('reference_candidate_sha256'),
        'spec': spec.get('name'),
    }
    result['image'] = out
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock', type=Path, required=True,
                        help='1 MiB stock abl_a dump to derive from')
    parser.add_argument('--out', type=Path, required=True,
                        help='write the derived 1 MiB image here')
    parser.add_argument('--meta', type=Path,
                        help='optional JSON metadata output path')
    args = parser.parse_args()
    try:
        result = derive_abl(args.stock.read_bytes())
    except Exception as error:  # noqa: BLE001 - a CLI must not print a traceback
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)},
                         ensure_ascii=False))
        return 1
    args.out.write_bytes(result.pop('image'))
    if args.meta:
        args.meta.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                        sort_keys=True) + '\n')
    print(json.dumps({key: result[key] for key in
                      ('source_sha256', 'payload_sha256', 'derived_sha256',
                       'compression', 'matches_reference_candidate')},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
