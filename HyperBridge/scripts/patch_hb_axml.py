import zipfile

src = "/mnt/c/Users/Administrator/Downloads/port/os4/HyperBridge_v_0_6_1.apk"
dst = "/tmp/hb_patched_raw.apk"

old_s = "android.intent.category.LAUNCHER"
new_s = "android.intent.category.NO_LAUNC"
assert len(old_s) == len(new_s)

with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dst, "w") as zout:
    for info in zin.infolist():
        fn = info.filename
        if fn.startswith("META-INF/") and (fn.endswith(".SF") or fn.endswith(".RSA") or fn.endswith(".DSA") or fn.endswith(".EC") or fn == "META-INF/MANIFEST.MF"):
            continue
        data = zin.read(fn)
        if fn == "AndroidManifest.xml":
            u8_old, u8_new = old_s.encode("utf-8"), new_s.encode("utf-8")
            u16_old, u16_new = old_s.encode("utf-16le"), new_s.encode("utf-16le")
            c8, c16 = data.count(u8_old), data.count(u16_old)
            print(f"AndroidManifest.xml: u8={c8}, u16={c16}")
            assert c8 + c16 == 1, f"Expected 1 occurrence, got u8={c8}, u16={c16}"
            if c8:
                data = data.replace(u8_old, u8_new, 1)
            if c16:
                data = data.replace(u16_old, u16_new, 1)
        zi = zipfile.ZipInfo(fn)
        zi.date_time = info.date_time
        zi.compress_type = info.compress_type
        zi.external_attr = info.external_attr
        zout.writestr(zi, data, compress_type=info.compress_type)

print("Wrote", dst)
