import json, struct, zipfile

APK_IN  = "/mnt/c/Users/Administrator/Downloads/port/work/HyperBridge_signed.apk"
MAP_IN  = "/tmp/hb_vi_map.json"
APK_OUT = "/tmp/hb_vi_raw.apk"

RES_TABLE_TYPE        = 0x0002
RES_STRING_POOL_TYPE  = 0x0001
RES_TABLE_PACKAGE_TYPE= 0x0200
RES_TABLE_TYPE_TYPE   = 0x0201
RES_TABLE_TYPE_SPEC   = 0x0202
UTF8_FLAG             = 1 << 8

def read_len_utf8(buf, off):
    v = buf[off]
    if v & 0x80:
        return ((v & 0x7F) << 8) | buf[off + 1], off + 2
    return v, off + 1

def read_len_utf16(buf, off):
    v = struct.unpack_from("<H", buf, off)[0]
    if v & 0x8000:
        v2 = struct.unpack_from("<H", buf, off + 2)[0]
        return ((v & 0x7FFF) << 16) | v2, off + 4
    return v, off + 2

def encode_len_utf8(n):
    if n < 0x80:
        return bytes([n])
    return bytes([(n >> 8) | 0x80, n & 0xFF])

def encode_len_utf16(n):
    if n < 0x8000:
        return struct.pack("<H", n)
    return struct.pack("<HH", (n >> 16) | 0x8000, n & 0xFFFF)

def parse_string_pool(chunk):
    ctype, hdr_sz, chunk_sz = struct.unpack_from("<HHI", chunk, 0)
    assert ctype == RES_STRING_POOL_TYPE
    str_cnt, style_cnt, flags, str_start, style_start = struct.unpack_from("<5I", chunk, 8)
    is_utf8 = bool(flags & UTF8_FLAG)
    offsets = struct.unpack_from(f"<{str_cnt}I", chunk, hdr_sz)
    style_offsets = struct.unpack_from(f"<{style_cnt}I", chunk, hdr_sz + 4 * str_cnt) if style_cnt else ()
    strings = []
    for i in range(str_cnt):
        off = str_start + offsets[i]
        if is_utf8:
            _, p = read_len_utf8(chunk, off)
            byte_len, p = read_len_utf8(chunk, p)
            s = chunk[p:p + byte_len].decode("utf-8", "replace")
        else:
            char_len, p = read_len_utf16(chunk, off)
            s = chunk[p:p + char_len * 2].decode("utf-16le", "replace")
        strings.append(s)
    styles_blob = chunk[style_start:] if style_cnt and style_start else b""
    return {
        "hdr_sz": hdr_sz,
        "flags": flags,
        "is_utf8": is_utf8,
        "strings": strings,
        "style_offsets": style_offsets,
        "styles_blob": styles_blob,
    }

def build_string_pool(pool):
    is_utf8 = pool["is_utf8"]
    strings = pool["strings"]
    str_cnt = len(strings)
    style_cnt = len(pool["style_offsets"])
    hdr_sz = pool["hdr_sz"]
    str_data = bytearray()
    offsets = []
    for s in strings:
        offsets.append(len(str_data))
        if is_utf8:
            b = s.encode("utf-8")
            u16_len = len(s.encode("utf-16le")) // 2
            str_data.extend(encode_len_utf8(u16_len))
            str_data.extend(encode_len_utf8(len(b)))
            str_data.extend(b)
            str_data.append(0)
        else:
            b = s.encode("utf-16le")
            str_data.extend(encode_len_utf16(len(b) // 2))
            str_data.extend(b)
            str_data.extend(b"\x00\x00")
    while len(str_data) % 4 != 0:
        str_data.append(0)

    offsets_sz = 4 * (str_cnt + style_cnt)
    str_start = hdr_sz + offsets_sz
    style_start = (str_start + len(str_data)) if style_cnt else 0
    total_sz = str_start + len(str_data) + len(pool["styles_blob"])

    hdr = struct.pack("<HHI5I", RES_STRING_POOL_TYPE, hdr_sz, total_sz, str_cnt, style_cnt, pool["flags"], str_start, style_start)
    if hdr_sz > 28:
        hdr += b"\x00" * (hdr_sz - 28)
    off_bytes = struct.pack(f"<{str_cnt}I", *offsets)
    if style_cnt:
        off_bytes += struct.pack(f"<{style_cnt}I", *pool["style_offsets"])
    return hdr + off_bytes + bytes(str_data) + pool["styles_blob"]

def collect_string_indices(arsc):
    t_type, t_hdr, t_sz, pkg_cnt = struct.unpack_from("<HHII", arsc, 0)
    assert t_type == RES_TABLE_TYPE
    pos = t_hdr
    gp_start = pos
    gp_type, gp_hdr, gp_sz = struct.unpack_from("<HHI", arsc, pos)
    assert gp_type == RES_STRING_POOL_TYPE
    gp_end = pos + gp_sz
    pos = gp_end

    used_indices = set()
    while pos < len(arsc):
        ctype, chdr, csz = struct.unpack_from("<HHI", arsc, pos)
        if ctype == RES_TABLE_PACKAGE_TYPE:
            # Parse package inner chunks
            type_str_off, _, key_str_off = struct.unpack_from("<3I", arsc, pos + 12 + 256)
            # Parse type string pool to find "string" type id (1-based)
            tp = parse_string_pool(arsc[pos + type_str_off:])
            string_type_id = None
            for idx, name in enumerate(tp["strings"]):
                if name == "string":
                    string_type_id = idx + 1
                    break
            p2 = pos + chdr
            pkg_end = pos + csz
            while p2 < pkg_end:
                st, sh, ss = struct.unpack_from("<HHI", arsc, p2)
                if st == RES_TABLE_TYPE_TYPE and string_type_id is not None:
                    tid = arsc[p2 + 8]
                    if tid == string_type_id:
                        entry_cnt = struct.unpack_from("<I", arsc, p2 + 12)[0]
                        entries_start = struct.unpack_from("<I", arsc, p2 + 16)[0]
                        # Read config language (char[2] at p2+20+8)
                        lang = arsc[p2 + 28:p2 + 30]
                        if lang in (b"\x00\x00", b"en"):
                            e_offs = struct.unpack_from(f"<{entry_cnt}I", arsc, p2 + sh)
                            for eo in e_offs:
                                if eo == 0xFFFFFFFF:
                                    continue
                                ep = p2 + entries_start + eo
                                esz, eflags = struct.unpack_from("<HH", arsc, ep)
                                if not (eflags & 0x0001):  # not complex bag
                                    # Res_value follows entry (8 bytes): size(2), res0(1), dataType(1), data(4)
                                    val_off = ep + esz
                                    _, _, dtype, dval = struct.unpack_from("<HBBI", arsc, val_off)
                                    if dtype == 0x03:  # TYPE_STRING
                                        used_indices.add(dval)
                p2 += ss
        pos += csz
    return gp_start, gp_end, used_indices

vi_map = json.load(open(MAP_IN, "r", encoding="utf-8"))
with zipfile.ZipFile(APK_IN, "r") as zin:
    arsc = zin.read("resources.arsc")

gp_start, gp_end, str_indices = collect_string_indices(arsc)
pool = parse_string_pool(arsc[gp_start:gp_end])
replaced = 0
for idx in str_indices:
    if idx < len(pool["strings"]):
        orig = pool["strings"][idx]
        if orig in vi_map and vi_map[orig] != orig:
            pool["strings"][idx] = vi_map[orig]
            replaced += 1

new_gp = build_string_pool(pool)
new_arsc = bytearray(arsc[:gp_start] + new_gp + arsc[gp_end:])
struct.pack_into("<I", new_arsc, 4, len(new_arsc))
new_arsc = bytes(new_arsc)
print(f"Patched {replaced}/{len(str_indices)} string resources in resources.arsc (old={len(arsc)}, new={len(new_arsc)})")

with zipfile.ZipFile(APK_IN, "r") as zin, zipfile.ZipFile(APK_OUT, "w") as zout:
    for info in zin.infolist():
        fn = info.filename
        if fn.startswith("META-INF/") and (fn.endswith(".SF") or fn.endswith(".RSA") or fn.endswith(".DSA") or fn.endswith(".EC") or fn == "META-INF/MANIFEST.MF"):
            continue
        data = new_arsc if fn == "resources.arsc" else zin.read(fn)
        ctype = zipfile.ZIP_STORED if fn == "resources.arsc" else info.compress_type
        zi = zipfile.ZipInfo(fn)
        zi.date_time = info.date_time
        zi.compress_type = ctype
        zi.external_attr = info.external_attr
        zout.writestr(zi, data, compress_type=ctype)
print("Wrote", APK_OUT)
