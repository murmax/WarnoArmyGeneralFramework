"""Object-indexed source locations emitted alongside ModGen transactions."""
import struct

import zstandard


def locations(raw, expected):
    if len(raw) < 8:
        raise ValueError('Truncated ModGen debug table')
    size, = struct.unpack_from('<I', raw)
    if size > 128 * 1024 * 1024:
        raise ValueError('Oversized ModGen debug table')
    try:
        data = zstandard.ZstdDecompressor().decompress(
            raw[4:], max_output_size=max(1, size), allow_extra_data=False)
    except zstandard.ZstdError as exc:
        raise ValueError('Invalid compressed debug table') from exc
    if len(data) != size:
        raise ValueError('Wrong ModGen debug table byte count')
    rows = data.splitlines(keepends=True)
    if len(rows) != expected or any(not row.endswith(b'\n') for row in rows):
        raise ValueError('Debug locations do not match transaction object count')
    return rows


def extend_locations(raw, before, after, source):
    """Preserve stock indices. Map appended objects to their AGF source record."""
    rows = locations(raw, len(before))
    if len(after) < len(before) or any(
            old['class'] != new['class'] or old['id'] != i or new['id'] != i
            for i, (old, new) in enumerate(zip(before, after))):
        raise ValueError('Changed object order requires an explicit debug remap')
    if len(before) == len(after):
        return raw
    if not source or any(c in source for c in ';\r\n\x00'):
        raise ValueError('Invalid debug source')
    for index in range(len(before), len(after)):
        if after[index]['id'] != index:
            raise ValueError('Non-contiguous transaction object IDs')
        rows.append(f';{source};{index + 1};1\n'.encode('utf-8'))
    data = b''.join(rows)
    return struct.pack('<I', len(data)) + zstandard.ZstdCompressor().compress(data)



def clone_locations(raw, count, source_ids):
    rows = locations(raw, count)
    if any(not 0 <= i < count for i in source_ids):
        raise ValueError('Invalid source object for debug table')
    data = b''.join(rows + [rows[i] for i in source_ids])
    return struct.pack('<I', len(data)) + zstandard.ZstdCompressor().compress(data)
