#!/usr/bin/env python3
"""Menyusun log pengujian berformat rapi untuk dokumentasi laporan.

Masukan : folder artefak mentah (white_box.jsonl, ui_black_box.jsonl, *-junit.xml,
          *.env.txt) + templat Excel (untuk ID, skenario, hasil yang diharapkan).
Keluaran: LOG_WHITE_BOX.txt, LOG_BLACK_BOX.txt, LOG_RINGKASAN.txt

Pemakaian:
  python tools_ci/log_profesional.py --input tools_ci/in --excel tools_ci/templat/Hasil_Pengujian.xlsx \
      --output tools_ci/out/log --run-url URL --commit SHA
"""
import argparse
import json
import re
import xml.etree.ElementTree as ET
from collections import OrderedDict, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

WITA = timezone(timedelta(hours=8), "WITA")
LEBAR = 100
BB_RE = re.compile(r"\b(BB-(?:\d{1,3}|TAMBAHAN-\d{1,3}))\b", re.I)
STATUS = {"berhasil": "LULUS", "gagal": "GAGAL", "dilewati": "DILEWATI"}


def garis(c="="):
    return c * LEBAR


def judul(t, c="="):
    return [garis(c), t.center(LEBAR).rstrip(), garis(c)]


def bungkus(teks, indent, lebar=LEBAR):
    kata, baris, out = teks.split(), "", []
    for k in kata:
        if len(baris) + len(k) + 1 > lebar - indent and baris:
            out.append(" " * indent + baris)
            baris = k
        else:
            baris = (baris + " " + k).strip()
    if baris:
        out.append(" " * indent + baris)
    return out


def baris_item(awalan, teks):
    isi = bungkus(teks, len(awalan))
    if not isi:
        return [awalan.rstrip()]
    return [awalan + isi[0].lstrip()] + isi[1:]


def bersih(s):
    s = re.sub(r"\x1b\[[0-9;]*m", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


def ringkas_galat(s, n=320):
    s = bersih(s)
    # buang stack trace panjang
    s = re.split(r" (?:#\d+ |package:flutter_test|at Object\.|at async |at [\w.$<>\[\] ]+ \(|at process)", s)[0]
    s = s.replace("Error: Expected request to fail, but it succeeded.",
                  "Server MENERIMA permintaan yang seharusnya DITOLAK (aturan keamanan terlalu longgar).")
    s = re.sub(r"^(?:FirebaseError: )?7 PERMISSION_DENIED:.*", "Server MENOLAK permintaan yang seharusnya "
               "DITERIMA (PERMISSION_DENIED).", s)
    return (s[: n - 3] + "...") if len(s) > n else s


def dur(ms):
    if ms is None:
        return "    -   "
    return f"{ms/1000:7.2f}s" if ms >= 1000 else f"{int(ms):5d} ms"


# ------------------------------------------------------------------ parser
def baca_flutter(path):
    suites, tests, done, err, mulai = {}, {}, {}, defaultdict(list), None
    cetak = defaultdict(list)
    for baris in open(path, encoding="utf-8", errors="replace"):
        baris = baris.strip()
        if not baris or baris[0] not in "[{":
            continue
        try:
            data = json.loads(baris)
        except json.JSONDecodeError:
            continue
        for ev in data if isinstance(data, list) else [data]:
            if not isinstance(ev, dict):
                continue
            t = ev.get("type")
            if t == "start" and mulai is None:
                mulai = ev.get("time", 0)
            elif t == "suite":
                suites[ev["suite"]["id"]] = ev["suite"].get("path", "")
            elif t == "testStart":
                tests[ev["test"]["id"]] = (ev["test"], ev.get("time"))
            elif t == "error":
                err[ev["testID"]].append(ev.get("error", ""))
            elif t == "print":
                cetak[ev["testID"]].append(ev.get("message", ""))
            elif t == "testDone":
                done[ev["testID"]] = ev
    hasil, gagal_muat = [], {}
    for tid, (tt, t0) in tests.items():
        p = suites.get(tt.get("suiteID"), "")
        berkas = p[p.find("test/"):] if "test/" in p else (p[p.find("integration_test/"):] if "integration_test/" in p else p)
        if "integration_test/" in p:
            berkas = p[p.find("integration_test/"):]
        d = done.get(tid)
        if d is None:
            if not tt["name"].startswith("loading "):
                hasil.append(dict(berkas=berkas, nama=bersih(tt["name"]), status="gagal", ms=None,
                                  galat="Tes tidak selesai (proses terputus/batas waktu)"))
            continue
        g = d.get("result") in ("failure", "error")
        if d.get("hidden"):
            if g:
                gagal_muat[berkas] = ringkas_galat(" ".join(err.get(tid, [])))
            continue
        st = "dilewati" if d.get("skipped") else ("gagal" if g else "berhasil")
        ms = (d.get("time") - t0) if (d.get("time") is not None and t0 is not None) else None
        hasil.append(dict(berkas=berkas, nama=bersih(tt["name"]), status=st, ms=ms,
                          galat=penyebab(cetak.get(tid, []), err.get(tid, [])) if g else ""))
    return hasil, gagal_muat


def penyebab(prints, errors):
    """Ambil inti pengecualian dari blok 'EXCEPTION CAUGHT BY ...' Flutter."""
    teks = "\n".join(prints)
    m = re.search(r"The following (.+?) was thrown(?: [^:\n]*)?:\n(.+?)(?:\n\n|\nWhen the exception|\nThe relevant|$)", teks, re.S)
    if m:
        return ringkas_galat(f"{m.group(1)}: {m.group(2)}", 300)
    m = re.search(r"(Expected: .+?\n\s*Actual: .+?)(?:\n\s*Which: (.+?))?\n", teks, re.S)
    if m:
        return ringkas_galat(m.group(1) + (" Which: " + m.group(2) if m.group(2) else ""), 300)
    e = " | ".join(errors[:1])
    m = re.search(r"(Expected: .+?Actual: .+?)(?:\n\n|$)", e, re.S)
    return ringkas_galat(m.group(1) if m else e, 300)


def baca_junit(path):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, FileNotFoundError):
        return [], None
    out = []
    for tc in root.iter("testcase"):
        el = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
        st = "gagal" if el is not None else ("dilewati" if tc.find("skipped") is not None else "berhasil")
        try:
            ms = float(tc.get("time") or 0) * 1000
        except ValueError:
            ms = None
        out.append(dict(kelompok=bersih(tc.get("classname")), nama=bersih(tc.get("name")), status=st, ms=ms,
                        galat=ringkas_galat((el.get("message") or el.text) if el is not None else "")))
    ts = None
    for s in root.iter("testsuite"):
        ts = ts or s.get("timestamp")
    return out, ts


def baca_excel(path):
    wb_meta, bb_meta = {}, OrderedDict()
    if not path or not Path(path).exists():
        return wb_meta, bb_meta
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["White Box"]
    hdr = next(r for r in range(1, 15) if str(ws.cell(r, 2).value or "").strip().lower() == "berkas uji")
    for r in range(hdr + 1, ws.max_row + 1):
        no, berkas, fitur, jenis, nama, cek = (ws.cell(r, c).value for c in range(1, 7))
        if nama:
            wb_meta[(bersih(berkas), bersih(nama))] = dict(no=int(no), fitur=fitur, jenis=jenis, cek=bersih(cek))
    ws = wb["Black Box"]
    hdr = next(r for r in range(1, 15) if str(ws.cell(r, 1).value or "").strip().upper() == "ID")
    for r in range(hdr + 1, ws.max_row + 1):
        v = [ws.cell(r, c).value for c in range(1, 9)]
        if v[0]:
            bb_meta[str(v[0]).strip().upper()] = dict(uc=v[1], use_case=v[2], aktor=v[3], skenario=bersih(v[4]),
                                                      harap=bersih(v[7]))
    return wb_meta, bb_meta


def baca_env(base):
    env = {}
    for p in sorted(Path(base).rglob("*.env.txt")):
        nama = p.name
        k = "white_box" if nama.startswith("white_box") else "ui" if nama.startswith("ui") else "server"
        env[k] = [l.rstrip() for l in open(p, encoding="utf-8", errors="replace") if l.strip()]
    return env


# ------------------------------------------------------------------ penyusun
def kepala(nama_log, info, env_keys, env):
    L = judul("SISTEM INFORMASI MANAJEMEN OPERASIONAL PT CIPTA VERA MANDIRI") + [
        f"  Dokumen   : {nama_log}",
        f"  Dijalankan: {info['waktu']}",
        f"  Pelaksana : GitHub Actions (otomatis, tanpa campur tangan manusia)",
        f"  Run       : {info['run_url'] or '-'}",
        f"  Commit    : {info['commit'] or '-'}",
    ]
    ada = [k for k in env_keys if k in env]
    if ada:
        L.append("")
        L.append("  LINGKUNGAN PENGUJIAN")
        for k in ada:
            for l in env[k]:
                L.append(f"    {l}"[:LEBAR])
    L.append(garis())
    return L


def tabel_ringkas(baris, total=True):
    lebar = [max(len(str(r[i])) for r in baris) for i in range(len(baris[0]))]
    sep = "  +" + "+".join("-" * (w + 2) for w in lebar) + "+"
    out = [sep]
    for j, r in enumerate(baris):
        out.append("  |" + "|".join(f" {str(c):<{lebar[i]}} " if i == 0 else f" {str(c):>{lebar[i]}} "
                                      for i, c in enumerate(r)) + "|")
        if j == 0 or (total and j == len(baris) - 2):
            out.append(sep)
    out.append(sep) if out[-1] != sep else None
    return out


def log_white(tes, gagal_muat, meta, info, env):
    tes = [t for t in tes if t["berkas"].startswith("test/")]
    L = kepala("LOG PENGUJIAN WHITE BOX (flutter test)", info, ["white_box"], env)
    L += ["", "  Perintah  : flutter test --machine", f"  Cakupan   : {len(tes)} fungsi uji pada "
          f"{len({t['berkas'] for t in tes})} berkas di folder test/", ""]
    def nomor(t):
        m = meta.get((t["berkas"], t["nama"]))
        if m is None:
            k = [v for (b, n), v in meta.items() if b == t["berkas"] and t["nama"].endswith(n)]
            m = k[0] if len(k) == 1 else None
        return m
    per_berkas = OrderedDict()
    for t in sorted(tes, key=lambda t: ((nomor(t) or {}).get("no", 999), t["berkas"], t["nama"])):
        per_berkas.setdefault(t["berkas"], []).append(t)
    total_ms = 0
    for berkas, daftar in per_berkas.items():
        m0 = nomor(daftar[0]) or {}
        L.append(f"  >> {berkas}   [{m0.get('fitur', '-')} | {m0.get('jenis', '-')}]")
        for t in daftar:
            m = nomor(t) or {}
            idt = f"WB-{m['no']:02d}" if m else "WB-??"
            total_ms += t["ms"] or 0
            L += baris_item(f"     [{STATUS[t['status']]:<6}] {idt}  {dur(t['ms'])}  ", t["nama"])
            if t["status"] == "gagal":
                L += bungkus("Penyebab: " + t["galat"], 24)
        L.append("")
    for berkas, pesan in gagal_muat.items():
        L.append(f"  [GAGAL MUAT] {berkas}: {pesan}")
    lulus = sum(t["status"] == "berhasil" for t in tes)
    gagal = sum(t["status"] == "gagal" for t in tes)
    lewat = sum(t["status"] == "dilewati" for t in tes)
    L += judul("RINGKASAN WHITE BOX", "-")
    rows = [("Kelompok Fitur", "Jumlah", "Lulus", "Gagal")]
    grup = OrderedDict()
    for t in tes:
        f = (nomor(t) or {}).get("fitur", "Lainnya")
        g = grup.setdefault(f, [0, 0, 0])
        g[0] += 1
        g[1] += t["status"] == "berhasil"
        g[2] += t["status"] == "gagal"
    urut = {}
    for t in tes:
        f = (nomor(t) or {}).get("fitur", "Lainnya"); urut.setdefault(f, (nomor(t) or {}).get("no", 999))
        urut[f] = min(urut[f], (nomor(t) or {}).get("no", 999))
    for f, (n, a, b) in sorted(grup.items(), key=lambda kv: urut[kv[0]]):
        rows.append((f, n, a, b))
    rows.append(("TOTAL", len(tes), lulus, gagal))
    L += tabel_ringkas(rows)
    pct = 100 * lulus / len(tes) if tes else 0
    L += ["", f"  Persentase lulus : {pct:.2f}% ({lulus}/{len(tes)})" + (f", dilewati {lewat}" if lewat else ""),
          f"  Durasi total uji : {total_ms/1000:.2f} detik", garis()]
    return L, dict(total=len(tes), lulus=lulus, gagal=gagal)


def log_black(ui, server, meta, info, env, ts_server):
    L = kepala("LOG PENGUJIAN BLACK BOX OTOMATIS", info, ["ui", "server"], env)
    L += ["", "  Lapisan uji:",
          "    [UI]     integration_test Flutter pada emulator Android + Firebase Emulator (proyek demo-cvm)",
          "    [SERVER] Aturan keamanan Firestore/Storage (Firebase Emulator) dan logika Cloud Functions (Jest)",
          "  Status kasus = LULUS bila seluruh tes otomatis yang terkait lulus.", ""]
    per_id = defaultdict(list)
    tanpa_id = []
    for t in ui:
        ids = {i.upper() for i in BB_RE.findall(t["nama"])}
        for i in ids or [None]:
            (per_id[i] if i else tanpa_id).append(("UI", t))
    for t in server:
        ids = {i.upper() for i in BB_RE.findall(t["nama"] + " " + t["kelompok"])}
        for i in ids or [None]:
            (per_id[i] if i else tanpa_id).append(("SERVER", t))

    def kunci(i):
        m = re.match(r"BB-(\d+)$", i)
        return (0, int(m.group(1))) if m else (1, i)

    urutan = [i for i in meta if i in per_id] + sorted([i for i in per_id if i not in meta], key=kunci)
    hasil_kasus = OrderedDict()
    uc_lalu = None
    for i in urutan:
        m = meta.get(i, {})
        if m.get("uc") != uc_lalu:
            uc_lalu = m.get("uc")
            L += [garis("-"), f"  {m.get('uc') or 'Tambahan'}  {m.get('use_case') or 'Kasus tambahan di luar tabel'}"
                  + (f"  (Aktor: {m['aktor']})" if m.get("aktor") else ""), garis("-")]
        daftar = per_id[i]
        st = "gagal" if any(t["status"] == "gagal" for _, t in daftar) else "berhasil"
        hasil_kasus[i] = st
        L += baris_item(f"  [{STATUS[st]:<6}] {i}  ", m.get("skenario", "") or BB_RE.sub("", daftar[0][1]["nama"]).strip(" |:-/"))
        if m.get("harap"):
            L += bungkus("Diharapkan : " + m["harap"], 13)
        for sisi, t in daftar:
            nama = BB_RE.sub("", t["nama"]).strip(" |:-/")
            L += baris_item(f"             - [{sisi:<6}] {STATUS[t['status']]:<6} {dur(t['ms'])}  ", nama)
            if t["status"] == "gagal":
                L += bungkus("Temuan: " + t["galat"], 26)
        L.append("")
    manual = [i for i in meta if i not in per_id]
    lulus = sum(v == "berhasil" for v in hasil_kasus.values())
    gagal = sum(v == "gagal" for v in hasil_kasus.values())
    di_tabel = [i for i in hasil_kasus if i in meta]
    L += judul("RINGKASAN BLACK BOX", "-")
    n_ui = sum(1 for d in per_id.values() for s, _ in d if s == "UI")
    n_sv = sum(1 for d in per_id.values() for s, _ in d if s == "SERVER")
    rows = [("Keterangan", "Jumlah"),
            ("Kasus uji pada tabel Black Box", len(meta)),
            ("Kasus diuji otomatis", len(di_tabel)),
            ("  - Lulus", sum(hasil_kasus[i] == "berhasil" for i in di_tabel)),
            ("  - Gagal (temuan)", sum(hasil_kasus[i] == "gagal" for i in di_tabel)),
            ("Kasus tambahan di luar tabel", len(hasil_kasus) - len(di_tabel)),
            ("Tes otomatis UI / server", f"{n_ui} / {n_sv}"),
            ("Kasus perlu pengujian manual", len(manual))]
    L += tabel_ringkas(rows, total=False)
    if manual:
        L += ["", "  Kasus yang perlu diuji manual oleh penguji (tidak dapat diotomatisasi):"]
        L += bungkus(", ".join(manual), 4)
    gagal_ids = [i for i, v in hasil_kasus.items() if v == "gagal"]
    if gagal_ids:
        L += ["", "  Kasus dengan temuan: " + ", ".join(gagal_ids)]
    if tanpa_id:
        L += ["", f"  Catatan: {len(tanpa_id)} tes server tambahan (aturan keamanan tanpa ID kasus) tercatat pada "
                  "LOG_SERVER_TAMBAHAN.txt."]
    L.append(garis())
    return L, dict(kasus=len(hasil_kasus), lulus=lulus, gagal=gagal, manual=len(manual), tanpa_id=tanpa_id,
                   gagal_ids=gagal_ids)


def log_tambahan(tanpa_id, info, env):
    L = kepala("LOG PENGUJIAN SERVER TAMBAHAN (aturan keamanan tanpa ID Black Box)", info, ["server"], env)
    per_kel = OrderedDict()
    for sisi, t in tanpa_id:
        per_kel.setdefault(t.get("kelompok") or t.get("berkas", "-"), []).append(t)
    for k, daftar in per_kel.items():
        L += ["", f"  >> {k}"]
        for t in daftar:
            L += baris_item(f"     [{STATUS[t['status']]:<6}] {dur(t['ms'])}  ", t["nama"])
            if t["status"] == "gagal":
                L += bungkus("Temuan: " + t["galat"], 24)
    n = len(tanpa_id)
    g = sum(t["status"] == "gagal" for _, t in tanpa_id)
    L += ["", garis("-"), f"  Total {n} tes: {n-g} lulus, {g} gagal (temuan).", garis()]
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--excel")
    ap.add_argument("--output", required=True)
    ap.add_argument("--run-url", default="")
    ap.add_argument("--commit", default="")
    ap.add_argument("--waktu", default="", help="ISO waktu UTC; default sekarang")
    a = ap.parse_args()
    base, out = Path(a.input), Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    wb_meta, bb_meta = baca_excel(a.excel)
    env = baca_env(base)
    t0 = datetime.fromisoformat(a.waktu.replace("Z", "+00:00")) if a.waktu else datetime.now(timezone.utc)
    info = dict(waktu=t0.astimezone(WITA).strftime("%d-%m-%Y %H:%M:%S WITA"), run_url=a.run_url, commit=a.commit[:12])

    wb_tes, wb_muat, ui_tes = [], {}, []
    for p in base.rglob("*.jsonl"):
        t, m = baca_flutter(p)
        if p.name.startswith("white_box"):
            wb_tes += t
            wb_muat.update(m)
        else:
            ui_tes += t
    sv_tes, ts = [], None
    for p in sorted(base.rglob("*.xml")):
        t, ts0 = baca_junit(p)
        sv_tes += t
        ts = ts or ts0

    L1, r1 = log_white(wb_tes, wb_muat, wb_meta, info, env)
    L2, r2 = log_black(ui_tes, sv_tes, bb_meta, info, env, ts)
    (out / "LOG_WHITE_BOX.txt").write_text("\n".join(L1) + "\n", encoding="utf-8")
    (out / "LOG_BLACK_BOX.txt").write_text("\n".join(L2) + "\n", encoding="utf-8")
    if r2["tanpa_id"]:
        (out / "LOG_SERVER_TAMBAHAN.txt").write_text("\n".join(log_tambahan(r2["tanpa_id"], info, env)) + "\n",
                                                     encoding="utf-8")
    R = judul("RINGKASAN PENGUJIAN OTOMATIS") + [
        f"  Waktu  : {info['waktu']}", f"  Run    : {info['run_url'] or '-'}", "",
        f"  White Box : {r1['total']} fungsi uji  -> {r1['lulus']} lulus, {r1['gagal']} gagal",
        f"  Black Box : {r2['kasus']} kasus otomatis -> {r2['lulus']} lulus, {r2['gagal']} gagal; "
        f"{r2['manual']} kasus perlu uji manual", garis()]
    (out / "LOG_RINGKASAN.txt").write_text("\n".join(R) + "\n", encoding="utf-8")
    print("\n".join(R))


if __name__ == "__main__":
    main()
