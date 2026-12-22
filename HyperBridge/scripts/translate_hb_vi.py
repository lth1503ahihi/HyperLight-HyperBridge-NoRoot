import json, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

EN_XML = "/tmp/hb_str_check/res/values/strings.xml"
VI_XML = "/tmp/hb_str_check/res/values-vi/strings.xml"
OUT_JSON = "/tmp/hb_vi_map.json"

vi_existing = set()
try:
    for e in ET.parse(VI_XML).getroot():
        if e.tag == "string" and "name" in e.attrib:
            vi_existing.add(e.attrib["name"])
except Exception:
    pass

en_root = ET.parse(EN_XML).getroot()
to_translate = {}
FMT_RE = re.compile(r'%(?:\d+\$)?[sdfoxegc%]')

def is_skippable(name, txt):
    if not txt or not txt.strip():
        return True
    if name in vi_existing or name.startswith("androidx_") or name.startswith("m3c_") or name.startswith("abc_"):
        return True
    t = txt.strip()
    if t.startswith("http://") or t.startswith("https://") or t.startswith("@"):
        return True
    if re.fullmatch(r'[\d\s\W_%]+', t):
        return True
    if re.fullmatch(r'[a-z]+(\.[a-z0-9_]+){2,}', t):
        return True
    return False

for e in en_root:
    if e.tag == "string" and "name" in e.attrib:
        name = e.attrib["name"]
        txt = "".join(e.itertext())
        if not is_skippable(name, txt):
            to_translate.setdefault(txt, []).append(name)

unique_texts = list(to_translate.keys())
print(f"Total unique HyperBridge strings: {len(unique_texts)}", flush=True)

PROTECT_TERMS = [
    "HyperBridge", "Hyper Island", "HyperOS", "Shizuku", "Live Updates",
    "Dynamic Island", "Xiaomi", "Android", "PenguinOS"
]

def protect(s):
    tokens = []
    def repl_fmt(m):
        tokens.append(m.group(0))
        return f"[[F{len(tokens)-1}]]"
    s2 = s.replace("\\n", "\n").replace("\\t", "\t")
    s2 = s2.replace("\n", " [[NL]] ").replace("\t", " ")
    s2 = FMT_RE.sub(repl_fmt, s2)
    for term in PROTECT_TERMS:
        if term in s2:
            tokens.append(term)
            s2 = s2.replace(term, f"[[F{len(tokens)-1}]]")
    return s2, tokens

def restore(s, tokens):
    s = re.sub(r'\s*\[\[\s*NL\s*\]\]\s*', '\n', s)
    for i, tok in enumerate(tokens):
        s = re.sub(rf'\[\[\s*F\s*{i}\s*\]\]', lambda _: tok, s)
    return s

def mm_get(q):
    url = "https://api.mymemory.translated.net/get?q=" + urllib.parse.quote(q) + "&langpair=en|vi"
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            if data.get("responseStatus") == 200:
                return data["responseData"]["translatedText"]
        except Exception:
            time.sleep(0.2 * (attempt + 1))
    return None

POLISH = [
    ("Ốc đảo", "Đảo"),
    ("ốc đảo", "đảo"),
    ("Cầu siêu", "HyperBridge"),
    ("Cầu nối", "HyperBridge"),
    ("tự động khởi động", "tự khởi chạy"),
    ("Tự động khởi động", "Tự khởi chạy"),
    ("Thông báo trực tiếp", "Live Updates"),
    ("Đảo động", "Dynamic Island"),
]

def polish_and_check(orig, vi):
    if not vi:
        return orig
    for a, b in POLISH:
        vi = vi.replace(a, b)
    if FMT_RE.findall(orig) != FMT_RE.findall(vi):
        return orig
    return vi

def translate_chunk(chunk):
    if not chunk:
        return {}
    prot_list = [protect(t) for t in chunk]
    joined = "\n".join(p for p, _ in prot_list)
    if len(joined) <= 450:
        out = mm_get(joined)
        if out:
            lines = out.strip("\n").split("\n")
            if len(lines) == len(chunk):
                res = {}
                for orig, (_, toks), vi_p in zip(chunk, prot_list, lines):
                    vi = restore(vi_p.strip(), toks)
                    res[orig] = polish_and_check(orig, vi)
                return res
    if len(chunk) == 1:
        orig = chunk[0]
        p, toks = prot_list[0]
        out = mm_get(p[:450])
        vi = restore(out.strip(), toks) if out else orig
        return {orig: polish_and_check(orig, vi)}
    mid = len(chunk) // 2
    res = {}
    res.update(translate_chunk(chunk[:mid]))
    res.update(translate_chunk(chunk[mid:]))
    return res

# Pack chunks under 400 chars
batches = []
cur = []
cur_len = 0
for t in unique_texts:
    p, _ = protect(t)
    if cur and (cur_len + len(p) + 1 > 400 or len(cur) >= 10):
        batches.append(cur)
        cur = [t]
        cur_len = len(p)
    else:
        cur.append(t)
        cur_len += len(p) + 1
if cur:
    batches.append(cur)

print(f"Packed into {len(batches)} MyMemory batches", flush=True)
result = {}
with ThreadPoolExecutor(max_workers=12) as ex:
    for idx, part in enumerate(ex.map(translate_chunk, batches), 1):
        result.update(part)
        if idx % 30 == 0 or idx == len(batches):
            print(f"Translated {idx}/{len(batches)} batches ({len(result)} strings)", flush=True)

with open(OUT_JSON, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print(f"DONE: saved {len(result)} translations to {OUT_JSON}", flush=True)
