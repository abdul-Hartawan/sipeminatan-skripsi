import io
import os
import re
import statistics
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from werkzeug.security import generate_password_hash
import pdfplumber

try:
    from docx import Document
except ImportError:
    Document = None

try:
    import pymupdf
except ImportError:
    pymupdf = None

try:
    import numpy as np
except ImportError:
    np = None

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None

_OCR_IMPORTER = None

# Kamus alias header (termasuk singkatan sem, smt, angk, nm, npm, pa, dpa, wali, pw)
ALIAS_KOLOM = {
    "nim": (
        "nim", "npm", "stb", "stambuk", "no induk", "nomor induk",
        "no pokok", "nomor pokok", "no mhs", "id mhs", "id mahasiswa",
    ),
    "nama_lengkap": (
        "nama lengkap", "nama mahasiswa", "nama mhs", "nm lengkap",
        "nm mahasiswa", "nm mhs", "nama", "nm", "mahasiswa", "peserta",
    ),
    "semester": (
        "semester", "sem", "smt", "smtr", "semster", "smester", "tingkat",
    ),
    "angkatan": (
        "angkatan", "angk", "akt", "thn masuk", "tahun masuk",
        "thn angkatan", "tahun angkatan", "tahun", "thn", "th",
    ),
    "dosen_pa": (
        "dosen pa", "dosen pembimbing akademik", "pembimbing akademik",
        "dosen pembimbing", "dosen wali", "wali akademik", "nama pa",
        "pembimbing", "dpa", "pa", "wali",
    ),
    "password": (
        "password", "pass", "pw", "pwd", "sandi", "kata sandi", "pin",
    ),
}

ROMAWI_KE_ANGKA = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7,
    "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12, "XIII": 13, "XIV": 14,
}

KATA_NOISE_NAMA = (
    "universitas", "fakultas", "program studi", "daftar hadir", "daftar mahasiswa",
    "ketua prodi", "ketua program", "jumlah mahasiswa", "halaman", "matakuliah",
    "mata kuliah", "dosen pengampu", "tanda tangan", "paraf", "nip",
)

# Pola gelar akademik & sapaan untuk pencocokan nama Dosen PA tanpa gelar
POLA_GELAR = re.compile(
    r"\b(?:"
    r"prof|dr|drs|dra|ir|hj|kh|ust|ustadz|bapak|ibu|pak|bu|"
    r"s\.?\s*kom|s\.?\s*si|s\.?\s*t|s\.?\s*pd|s\.?\s*ag|s\.?\s*e|s\.?\s*h|s\.?\s*sos|s\.?\s*psi|"
    r"m\.?\s*kom|m\.?\s*ti|m\.?\s*cs|m\.?\s*sc|m\.?\s*si|m\.?\s*t|m\.?\s*pd|m\.?\s*ag|m\.?\s*m|"
    r"m\.?\s*eng|m\.?\s*hum|m\.?\s*stat|ph\.?\s*d|skom|mkom|mti|ssi|msi|spd|mpd"
    r")\b\.?",
    flags=re.IGNORECASE,
)


def _get_ocr_engine():
    global _OCR_IMPORTER
    if _OCR_IMPORTER is None and RapidOCR is not None:
        threads = min(4, os.cpu_count() or 2)
        try:
            _OCR_IMPORTER = RapidOCR(det_limit_side_len=1200, use_cls=False, intra_op_num_threads=threads)
        except TypeError:
            try:
                _OCR_IMPORTER = RapidOCR(det_limit_side_len=1200, use_cls=False)
            except TypeError:
                _OCR_IMPORTER = RapidOCR()
    return _OCR_IMPORTER


def _norm_header(teks):
    s = str(teks or "").lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _deteksi_peta_header(row_cells):
    """Mencocokkan baris header terhadap kamus alias (termasuk singkatan sem/smt/angk/pa/dpa)."""
    peta = {}
    for idx, sel in enumerate(row_cells):
        norm = _norm_header(sel)
        if not norm:
            continue
        for field, aliases in ALIAS_KOLOM.items():
            if field in peta:
                continue
            cocok = False
            for al in aliases:
                if norm == al or norm.startswith(al + " ") or (" " + al + " ") in (" " + norm + " "):
                    cocok = True
                    break
            if cocok:
                peta[field] = idx
                break

    if "nim" in peta and "nama_lengkap" in peta:
        return peta
    return None


def _bersihkan_nim(val):
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        s = str(int(val))
    else:
        s = str(val).strip()
        if re.match(r"^\d+\.0+$", s):
            s = s.split(".")[0]
    s = re.sub(r"[\s\-'\"`]", "", s)
    return s


def _kapitalisasi_nama(teks):
    """Mengubah nama menjadi Capitalize Each Word, rapi untuk tanda petik (Syafi'i), titik (M.), dan hubung (Al-Fatih)."""
    if not teks:
        return ""
    hasil_kata = []
    for kata in teks.split():
        bagian = re.split(r"([.\-])", kata)
        bagian_rapi = [
            b if (b in (".", "-") or not b) else (b[0].upper() + b[1:].lower())
            for b in bagian
        ]
        hasil_kata.append("".join(bagian_rapi))
    return " ".join(hasil_kata)


def _bersihkan_nama(val):
    s = str(val or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"^\d+[\.\)\-\s]+", "", s).strip()
    s = s.strip("|:-., ")
    return _kapitalisasi_nama(s)


def _bersihkan_gelar(teks):
    """Menghapus gelar akademik, sapaan, dan tanda baca agar nama inti Dosen PA mudah dicocokkan."""
    s = str(teks or "").strip()
    s = POLA_GELAR.sub(" ", s)
    s = re.sub(r"[^a-zA-Z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    # Buang token 1 huruf sisa (misal sisa 'h' dari 'H.') kecuali jika hanya itu
    tokens = [t for t in s.split() if len(t) > 1]
    return " ".join(tokens) if tokens else s


def _bangun_indeks_pa(daftar_pa):
    """Menyiapkan indeks pencarian cepat untuk pencocokan 3 lapis Dosen PA."""
    indeks = []
    for pa in (daftar_pa or []):
        core_name = _bersihkan_gelar(pa.get("nama_lengkap", ""))
        indeks.append({
            "id": int(pa["id"]),
            "username": str(pa.get("username") or "").strip().lower(),
            "nidn": str(pa.get("nidn") or "").strip().lower(),
            "nama_lengkap": str(pa.get("nama_lengkap") or "").strip(),
            "nama_low": str(pa.get("nama_lengkap") or "").strip().lower(),
            "core_name": core_name,
            "core_tokens": set(core_name.split()) if core_name else set(),
        })
    return indeks


def _cocokkan_dosen_pa(raw_text, indeks_pa):
    """
    Pencocokan pintar 3 lapis Dosen PA:
    1. Cocok persis username / NIDN / nama lengkap bergelar
    2. Cocok nama inti tanpa gelar (persis atau semua kata cocok unik)
    3. Kembalikan status ('kosong', 'cocok', 'tidak_cocok')
    """
    teks = str(raw_text or "").strip()
    if not teks or teks in ("-", "--", "belum", "none", "null"):
        return None, "kosong"

    low = teks.lower().lstrip("@").strip()

    # Lapis 1: Exact match username, nidn, atau nama lengkap
    for pa in indeks_pa:
        if low == pa["username"] or (pa["nidn"] and low == pa["nidn"]) or low == pa["nama_low"]:
            return pa["id"], "cocok"

    # Lapis 2: Cocok nama inti tanpa gelar
    core_in = _bersihkan_gelar(teks)
    if not core_in:
        return None, "tidak_cocok"

    for pa in indeks_pa:
        if core_in == pa["core_name"]:
            return pa["id"], "cocok"

    # Lapis 3: Kecocokan parsial / token unik (misal "Ahmad Fauzi" -> "Dr. Ahmad Fauzi, M.Kom")
    in_tokens = set(core_in.split())
    kandidat = []
    for pa in indeks_pa:
        if not pa["core_name"]:
            continue
        if (len(core_in) >= 4 and (core_in in pa["core_name"] or pa["core_name"] in core_in)):
            kandidat.append(pa["id"])
        elif len(in_tokens) >= 2 and in_tokens.issubset(pa["core_tokens"]):
            kandidat.append(pa["id"])
        elif len(in_tokens) >= 2 and pa["core_tokens"].issubset(in_tokens):
            kandidat.append(pa["id"])

    if len(kandidat) == 1:
        return kandidat[0], "cocok"

    return None, "tidak_cocok"


def _parse_semester(val, default_semester):
    if val is None or str(val).strip() == "":
        return int(default_semester)
    teks = str(val).strip().upper()
    m_num = re.search(r"\b(\d{1,2})\b", teks)
    if m_num:
        angka = int(m_num.group(1))
        if 1 <= angka <= 14:
            return angka
    for rom, angka in sorted(ROMAWI_KE_ANGKA.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{rom}\b", teks):
            return angka
    return int(default_semester)


def _infer_angkatan_dari_nim(nim):
    """Mendeteksi tahun angkatan otomatis dari pola NIM UINSU (misal 0702242129 -> 2024)."""
    m = re.match(r"^0702(1[89]|2[0-9]|30)\d+", str(nim or ""))
    if m:
        return 2000 + int(m.group(1))
    return None


def _parse_angkatan(val, nim, default_angkatan):
    if val is not None and str(val).strip() != "":
        teks = str(val).strip()
        m4 = re.search(r"\b(20[1-3]\d)\b", teks)
        if m4:
            return int(m4.group(1))
        m2 = re.search(r"\b(1[89]|2[0-9]|30)\b", teks)
        if m2:
            return 2000 + int(m2.group(1))

    if str(default_angkatan).strip().lower() == "auto":
        inf = _infer_angkatan_dari_nim(nim)
        return inf if inf else 2024

    try:
        return int(default_angkatan)
    except (TypeError, ValueError):
        return _infer_angkatan_dari_nim(nim) or 2024


def _nama_terindikasi_noise(nama):
    low = nama.lower()
    if len(low) < 2:
        return True
    if any(k in low for k in KATA_NOISE_NAMA):
        return True
    if not re.search(r"[a-zA-Z]{2,}", low):
        return True
    return False


def _pisahkan_pa_dari_teks_baris(kandidat_teks, indeks_pa):
    """Jika baris non-tabel (PDF/Word/OCR) memuat nama/username Dosen PA di bagian akhir, pisahkan agar tidak mengotori nama mahasiswa."""
    if not kandidat_teks or not indeks_pa:
        return kandidat_teks, ""

    # Cek pola eksplisit seperti "PA: Ahmad Fauzi" atau "DPA: dosenpa1"
    m_pa_label = re.search(
        r"(?:\||-|,)?\s*\b(?:dosen\s+pa|dpa|pa|wali)\s*[:\-]\s*(.+)$",
        kandidat_teks,
        flags=re.IGNORECASE,
    )
    if m_pa_label:
        return kandidat_teks[:m_pa_label.start()].strip(), m_pa_label.group(1).strip()

    # Cek kemunculan nama lengkap, nama inti tanpa gelar, atau username PA di sisi kanan baris
    for pa in indeks_pa:
        pola_kandidat = [pa["nama_lengkap"], pa["core_name"], pa["username"]]
        for target in pola_kandidat:
            if not target or len(target) < 4:
                continue
            m = re.search(r"(?:^|\s|\||-)(" + re.escape(target) + r")\b.*$", kandidat_teks, flags=re.IGNORECASE)
            if m and m.start() >= 3:
                sisa_kiri = kandidat_teks[:m.start()].strip(" |-,")
                if len(sisa_kiri) >= 3:
                    return sisa_kiri, m.group(0).strip(" |-,")

    return kandidat_teks, ""


def _ekstrak_dari_baris_teks(baris, indeks_pa=None):
    """Ekstraksi heuristik 1 baris teks berisi NIM (8-15 digit) + Nama (+ opsional Angkatan/Sem/Dosen PA)."""
    teks = re.sub(r"\s+", " ", str(baris or "")).strip()
    if not teks:
        return None

    m_nim = re.search(r"\b(\d{8,15})\b", teks)
    if not m_nim:
        return None

    nim = m_nim.group(1)
    if len(nim) >= 16:
        return None

    sebelum = teks[:m_nim.start()].strip()
    sesudah = teks[m_nim.end():].strip()

    kandidat_nama = sesudah if re.search(r"[a-zA-Z]{3,}", sesudah) else sebelum
    if not kandidat_nama:
        return None

    angkatan_raw = None
    sem_raw = None

    # Pisahkan info Dosen PA terlebih dahulu jika terdeteksi di ujung baris
    kandidat_nama, pa_raw = _pisahkan_pa_dari_teks_baris(kandidat_nama, indeks_pa or [])

    m_sem = re.search(r"\b(?:sem(?:ester)?|smt)\.?\s*(\d{1,2}|[IVX]{1,4})\b", kandidat_nama, flags=re.IGNORECASE)
    if m_sem:
        sem_raw = m_sem.group(1)
        kandidat_nama = kandidat_nama[:m_sem.start()] + " " + kandidat_nama[m_sem.end():]

    m_angk = re.search(r"\b(20[1-3]\d)\b", kandidat_nama)
    if m_angk:
        angkatan_raw = m_angk.group(1)
        kandidat_nama = kandidat_nama[:m_angk.start()] + " " + kandidat_nama[m_angk.end():]

    m_tail_sem = re.search(r"\s+(\d{1,2})\s*$", kandidat_nama)
    if m_tail_sem and sem_raw is None:
        angka_ujung = int(m_tail_sem.group(1))
        if 1 <= angka_ujung <= 14:
            sem_raw = str(angka_ujung)
            kandidat_nama = kandidat_nama[:m_tail_sem.start()]

    nama = _bersihkan_nama(kandidat_nama)
    if _nama_terindikasi_noise(nama):
        return None

    return {
        "nim": nim,
        "nama_lengkap": nama,
        "angkatan_raw": angkatan_raw,
        "semester_raw": sem_raw,
        "dosen_pa_raw": pa_raw,
        "password_raw": "",
    }


def _ekstrak_dari_matriks_tabel(rows_matrix, indeks_pa=None):
    """Membaca matriks baris-kolom (dari Excel, Word Table, atau PDF Table)."""
    hasil = []
    peta = None
    start_idx = 0

    for idx, row in enumerate(rows_matrix[:12]):
        peta_ketemu = _deteksi_peta_header(row)
        if peta_ketemu:
            peta = peta_ketemu
            start_idx = idx + 1
            break

    if peta:
        for row in rows_matrix[start_idx:]:
            if not row or all(str(c or "").strip() == "" for c in row):
                continue
            if _deteksi_peta_header(row):
                continue

            nim = _bersihkan_nim(row[peta["nim"]] if peta["nim"] < len(row) else "")
            nama = _bersihkan_nama(row[peta["nama_lengkap"]] if peta["nama_lengkap"] < len(row) else "")
            sem_raw = row[peta["semester"]] if ("semester" in peta and peta["semester"] < len(row)) else None
            angk_raw = row[peta["angkatan"]] if ("angkatan" in peta and peta["angkatan"] < len(row)) else None
            pa_raw = row[peta["dosen_pa"]] if ("dosen_pa" in peta and peta["dosen_pa"] < len(row)) else ""
            pw_raw = row[peta["password"]] if ("password" in peta and peta["password"] < len(row)) else ""

            if not nim and not nama:
                continue
            if _nama_terindikasi_noise(nama) and not re.match(r"^\d{6,15}$", nim):
                continue

            hasil.append({
                "nim": nim,
                "nama_lengkap": nama,
                "angkatan_raw": angk_raw,
                "semester_raw": sem_raw,
                "dosen_pa_raw": str(pa_raw or "").strip(),
                "password_raw": str(pw_raw or "").strip(),
            })
        return hasil

    for row in rows_matrix:
        teks_baris = " ".join(str(c or "").strip() for c in row if str(c or "").strip())
        item = _ekstrak_dari_baris_teks(teks_baris, indeks_pa=indeks_pa)
        if item:
            hasil.append(item)
    return hasil


# ==========================================================
# PARSER 1: EXCEL (.XLSX)
# ==========================================================
def _parse_excel(file_bytes, indeks_pa=None):
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = wb.active
    matriks = [list(r) for r in ws.iter_rows(values_only=True)]
    return _ekstrak_dari_matriks_tabel(matriks, indeks_pa=indeks_pa), "Excel (.xlsx)"


# ==========================================================
# PARSER 2: WORD (.DOCX)
# ==========================================================
def _parse_word(file_bytes, indeks_pa=None):
    if Document is None:
        raise RuntimeError("Pustaka python-docx belum terpasang. Jalankan pip install python-docx.")

    doc = Document(io.BytesIO(file_bytes))
    hasil = []

    for tbl in doc.tables:
        matriks = [[cell.text.replace("\n", " ").strip() for cell in row.cells] for row in tbl.rows]
        hasil.extend(_ekstrak_dari_matriks_tabel(matriks, indeks_pa=indeks_pa))

    if not hasil:
        for p in doc.paragraphs:
            item = _ekstrak_dari_baris_teks(p.text, indeks_pa=indeks_pa)
            if item:
                hasil.append(item)

    return hasil, "Word (.docx)"


# ==========================================================
# PARSER 3: PDF (TEKS + FALLBACK OCR LOKAL RAPIDOCR)
# ==========================================================
def _crop_margin_putih(img_rgb):
    if np is None or img_rgb is None or img_rgb.size == 0:
        return img_rgb
    mask = np.any(img_rgb < 245, axis=2)
    if not mask.any():
        return img_rgb
    ys = np.where(mask.any(axis=1))[0]
    xs = np.where(mask.any(axis=0))[0]
    pad = 12
    return img_rgb[
        max(0, int(ys[0]) - pad):min(img_rgb.shape[0], int(ys[-1]) + pad),
        max(0, int(xs[0]) - pad):min(img_rgb.shape[1], int(xs[-1]) + pad),
    ]


def _kelompokkan_baris_y(boxes, tol_y):
    boxes_sorted = sorted(boxes, key=lambda b: b["y"])
    grup_list = []
    for b in boxes_sorted:
        masuk = False
        for g in grup_list:
            if abs(b["y"] - g["y_anchor"]) <= tol_y:
                g["items"].append(b)
                masuk = True
                break
        if not masuk:
            grup_list.append({"y_anchor": b["y"], "items": [b]})

    baris_teks = []
    for g in grup_list:
        g["items"].sort(key=lambda it: it["x"])
        baris_teks.append(" ".join(it["text"] for it in g["items"]))
    return baris_teks


def _parse_pdf(file_bytes, indeks_pa=None):
    hasil = []
    punya_teks = False

    if pymupdf is not None:
        with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
            total_words = 0
            semua_baris = []
            for page in doc:
                words = page.get_text("words") or []
                total_words += len(words)
                if not words:
                    continue
                boxes = [
                    {"y": (w[1] + w[3]) / 2.0, "x": w[0], "h": max(1.0, w[3] - w[1]), "text": w[4]}
                    for w in words
                ]
                med_h = statistics.median(b["h"] for b in boxes)
                semua_baris.extend(_kelompokkan_baris_y(boxes, max(4.0, med_h * 0.55)))

            if total_words >= 12:
                punya_teks = True

        if punya_teks:
            try:
                with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                    for page in pdf.pages:
                        if (len(page.lines) + len(page.rects)) < 800:
                            for tbl in (page.extract_tables() or []):
                                matriks = [[str(c or "").replace("\n", " ").strip() for c in r] for r in tbl if r]
                                hasil.extend(_ekstrak_dari_matriks_tabel(matriks, indeks_pa=indeks_pa))
            except Exception:
                pass

            if not hasil:
                for b in semua_baris:
                    item = _ekstrak_dari_baris_teks(b, indeks_pa=indeks_pa)
                    if item:
                        hasil.append(item)

            if hasil:
                return hasil, "PDF Teks"

    # Fallback OCR Lokal (RapidOCR) untuk PDF scan / gambar
    if pymupdf is not None and RapidOCR is not None and np is not None:
        ocr = _get_ocr_engine()
        if ocr is not None:
            with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
                for page in doc:
                    pix = page.get_pixmap(dpi=140, colorspace=pymupdf.csRGB)
                    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                    img = _crop_margin_putih(img)
                    try:
                        ocr_res, _ = ocr(img, use_det=True, use_cls=False, use_rec=True)
                    except TypeError:
                        ocr_res, _ = ocr(img)

                    if not ocr_res:
                        continue

                    boxes = []
                    for pts, teks, _score in ocr_res:
                        if not teks:
                            continue
                        xs = [p[0] for p in pts]
                        ys = [p[1] for p in pts]
                        boxes.append({
                            "y": (min(ys) + max(ys)) / 2.0,
                            "x": min(xs),
                            "h": max(1.0, max(ys) - min(ys)),
                            "text": str(teks).strip(),
                        })

                    if not boxes:
                        continue
                    med_h = statistics.median(b["h"] for b in boxes)
                    for b in _kelompokkan_baris_y(boxes, max(5.0, med_h * 0.50)):
                        item = _ekstrak_dari_baris_teks(b, indeks_pa=indeks_pa)
                        if item:
                            hasil.append(item)

            return hasil, "PDF OCR Lokal"

    return hasil, "PDF"


# ==========================================================
# FUNGSI UTAMA TAHAP 1: PARSE & PRATINJAU (DUPLIKAT DI ATAS + PA)
# ==========================================================
def pratinjau_impor_mahasiswa(
    conn,
    filename,
    file_bytes,
    default_semester=4,
    default_angkatan="auto",
    default_dosen_pa_id=None,
    timpa_default=False,
):
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in (".xlsx", ".docx", ".pdf"):
        return {
            "sukses": False,
            "pesan": "Format file tidak didukung. Unggah berkas Excel (.xlsx), Word (.docx), atau PDF (.pdf).",
        }

    # Muat daftar Dosen PA aktif untuk pencocokan pintar tanpa gelar
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT id, username, nama_lengkap, nidn
        FROM dosen_pa
        WHERE deleted_at IS NULL
        ORDER BY nama_lengkap ASC
    """)
    daftar_pa = cursor.fetchall()
    cursor.close()

    indeks_pa = _bangun_indeks_pa(daftar_pa)
    pa_by_id = {int(p["id"]): p["nama_lengkap"] for p in daftar_pa}

    def_pa_id = int(default_dosen_pa_id) if (default_dosen_pa_id and int(default_dosen_pa_id) in pa_by_id) else None

    try:
        if ext == ".xlsx":
            raw_rows, metode = _parse_excel(file_bytes, indeks_pa=indeks_pa)
        elif ext == ".docx":
            raw_rows, metode = _parse_word(file_bytes, indeks_pa=indeks_pa)
        else:
            raw_rows, metode = _parse_pdf(file_bytes, indeks_pa=indeks_pa)
    except Exception as e:
        return {"sukses": False, "pesan": f"Gagal membaca dokumen: {str(e)}"}

    if not raw_rows:
        return {
            "sukses": False,
            "pesan": (
                f"Tidak ditemukan data mahasiswa (NIM & Nama) pada berkas {filename}. "
                "Pastikan dokumen memiliki kolom NIM dan Nama, atau gunakan Template Excel."
            ),
        }

    # Deduplikasi internal dalam 1 file
    unik_rows = []
    seen_nim = set()
    duplikat_internal = 0

    for raw in raw_rows:
        nim = _bersihkan_nim(raw.get("nim"))
        nama = _bersihkan_nama(raw.get("nama_lengkap"))
        if nim and nim in seen_nim:
            duplikat_internal += 1
            continue
        if nim:
            seen_nim.add(nim)

        sem = int(default_semester) if timpa_default else _parse_semester(raw.get("semester_raw"), default_semester)
        angk = (
            _parse_angkatan(None, nim, default_angkatan)
            if timpa_default
            else _parse_angkatan(raw.get("angkatan_raw"), nim, default_angkatan)
        )
        pw = str(raw.get("password_raw") or "").strip() or nim

        pa_raw = str(raw.get("dosen_pa_raw") or "").strip()
        if timpa_default and def_pa_id is not None:
            pa_id, pa_status = def_pa_id, "default"
        else:
            pa_id, pa_status = _cocokkan_dosen_pa(pa_raw, indeks_pa)
            if pa_id is None and def_pa_id is not None:
                pa_id = def_pa_id
                if pa_status == "kosong":
                    pa_status = "default"

        unik_rows.append({
            "nim": nim,
            "nama_lengkap": nama,
            "angkatan": angk,
            "semester": sem,
            "dosen_pa_id": pa_id,
            "dosen_pa_raw": pa_raw,
            "dosen_pa_status": pa_status,
            "password": pw,
        })

    # Cek keberadaan NIM di database (termasuk relasi Dosen PA lama)
    existing_map = {}
    nim_valid_list = [r["nim"] for r in unik_rows if r["nim"]]
    if nim_valid_list:
        cursor = conn.cursor(dictionary=True)
        placeholders = ",".join(["%s"] * len(nim_valid_list))
        cursor.execute(
            f"""
            SELECT m.id, m.nim, m.nama_lengkap, m.angkatan, m.semester, m.dosen_pa_id, m.deleted_at,
                   d.nama_lengkap AS nama_dosen_pa
            FROM mahasiswa m
            LEFT JOIN dosen_pa d ON m.dosen_pa_id = d.id AND d.deleted_at IS NULL
            WHERE m.nim IN ({placeholders})
            """,
            tuple(nim_valid_list),
        )
        for ex in cursor.fetchall():
            existing_map[str(ex["nim"])] = ex
        cursor.close()

    preview_rows = []
    counts = {"baru": 0, "duplikat_aktif": 0, "duplikat_terhapus": 0, "tidak_valid": 0, "pa_terdeteksi": 0}

    for r in unik_rows:
        nim = r["nim"]
        nama = r["nama_lengkap"]
        pa_id = r["dosen_pa_id"]
        pa_status = r["dosen_pa_status"]
        info_lama = None

        if len(nim) < 6 or len(nama) < 2:
            status = "tidak_valid"
            catatan = "NIM minimal 6 karakter dan Nama tidak boleh kosong."
            urutan = 2
        elif nim in existing_map:
            ex = existing_map[nim]
            info_lama = {
                "nama_lengkap": ex["nama_lengkap"],
                "angkatan": ex["angkatan"],
                "semester": ex["semester"],
                "dosen_pa_id": ex["dosen_pa_id"],
                "nama_dosen_pa": ex["nama_dosen_pa"],
            }
            # Jika file & default tidak menyebut PA, pertahankan PA lama mahasiswa agar tidak ikut terhapus
            if pa_id is None and ex["dosen_pa_id"] and int(ex["dosen_pa_id"]) in pa_by_id:
                pa_id = int(ex["dosen_pa_id"])
                if pa_status == "kosong":
                    pa_status = "pertahankan"

            pa_lama_txt = f" · PA: {ex['nama_dosen_pa']}" if ex.get("nama_dosen_pa") else ""
            if ex["deleted_at"] is None:
                status = "duplikat_aktif"
                catatan = f"Sudah aktif ({ex['nama_lengkap']} · Angk {ex['angkatan']} · Smt {ex['semester']}{pa_lama_txt})"
                urutan = 0
            else:
                status = "duplikat_terhapus"
                catatan = f"Pernah dinonaktifkan ({ex['nama_lengkap']} · Angk {ex['angkatan']}) — dapat diaktifkan ulang"
                urutan = 1
        else:
            status = "baru"
            catatan = "Siap ditambahkan (Password awal = NIM)"
            urutan = 3

        counts[status] += 1
        if pa_id is not None:
            counts["pa_terdeteksi"] += 1

        preview_rows.append({
            "nim": nim,
            "nama_lengkap": nama,
            "angkatan": r["angkatan"],
            "semester": r["semester"],
            "dosen_pa_id": pa_id,
            "dosen_pa_raw": r["dosen_pa_raw"],
            "dosen_pa_status": pa_status,
            "password": r["password"],
            "status": status,
            "catatan": catatan,
            "info_lama": info_lama,
            "_urutan": urutan,
        })

    # URUTKAN: Duplikat Aktif -> Duplikat Terhapus -> Tidak Valid -> Baru
    preview_rows.sort(key=lambda x: (x["_urutan"], x["nim"]))
    for row in preview_rows:
        row.pop("_urutan", None)

    return {
        "sukses": True,
        "metode": metode,
        "total_baris": len(preview_rows),
        "duplikat_internal": duplikat_internal,
        "daftar_pa": [{"id": int(p["id"]), "nama_lengkap": p["nama_lengkap"], "username": p["username"]} for p in daftar_pa],
        "ringkasan": {
            "baru": counts["baru"],
            "duplikat_total": counts["duplikat_aktif"] + counts["duplikat_terhapus"],
            "duplikat_aktif": counts["duplikat_aktif"],
            "duplikat_terhapus": counts["duplikat_terhapus"],
            "tidak_valid": counts["tidak_valid"],
            "pa_terdeteksi": counts["pa_terdeteksi"],
        },
        "rows": preview_rows,
        "pesan": (
            f"Berhasil membaca {len(preview_rows)} data mahasiswa ({metode}). "
            f"Ditemukan {counts['duplikat_aktif'] + counts['duplikat_terhapus']} NIM duplikat (paling atas) "
            f"dan {counts['pa_terdeteksi']} baris terpetakan ke Dosen PA."
        ),
    }


# ==========================================================
# FUNGSI UTAMA TAHAP 2: SIMPAN MASSAL KE MYSQL (+ DOSEN PA)
# ==========================================================
def simpan_impor_mahasiswa(conn, rows, aksi_duplikat="perbarui"):
    if not rows:
        return {"sukses": False, "pesan": "Tidak ada baris mahasiswa yang dipilih untuk disimpan."}

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM dosen_pa WHERE deleted_at IS NULL")
    valid_pa_ids = {int(r["id"]) for r in cursor.fetchall()}

    ditambah = 0
    diperbarui = 0
    diaktifkan = 0
    dilewati = 0
    gagal = 0
    seen_nim = set()

    for item in rows:
        nim = _bersihkan_nim(item.get("nim"))
        nama = _bersihkan_nama(item.get("nama_lengkap"))
        if len(nim) < 6 or len(nama) < 2 or nim in seen_nim:
            gagal += 1
            continue
        seen_nim.add(nim)

        try:
            angkatan = int(item.get("angkatan", 2024))
            semester = max(1, min(14, int(item.get("semester", 4))))
        except (TypeError, ValueError):
            angkatan = 2024
            semester = 4

        raw_pa_id = item.get("dosen_pa_id")
        dosen_pa_id = None
        if raw_pa_id is not None and str(raw_pa_id).strip().isdigit():
            cand = int(str(raw_pa_id).strip())
            if cand in valid_pa_ids:
                dosen_pa_id = cand

        password_plain = str(item.get("password") or "").strip() or nim

        cursor.execute("SELECT id, deleted_at FROM mahasiswa WHERE nim = %s", (nim,))
        existing = cursor.fetchone()

        if existing is None:
            cursor.execute("""
                INSERT INTO mahasiswa (nim, nama_lengkap, angkatan, semester, dosen_pa_id, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (nim, nama, angkatan, semester, dosen_pa_id, generate_password_hash(password_plain)))
            ditambah += 1
        elif aksi_duplikat == "lewati":
            dilewati += 1
        else:
            if existing["deleted_at"] is not None:
                cursor.execute("""
                    UPDATE mahasiswa
                    SET nama_lengkap = %s, angkatan = %s, semester = %s,
                        dosen_pa_id = %s, password_hash = %s, deleted_at = NULL
                    WHERE id = %s
                """, (nama, angkatan, semester, dosen_pa_id, generate_password_hash(password_plain), existing["id"]))
                diaktifkan += 1
            else:
                cursor.execute("""
                    UPDATE mahasiswa
                    SET nama_lengkap = %s, angkatan = %s, semester = %s, dosen_pa_id = %s
                    WHERE id = %s
                """, (nama, angkatan, semester, dosen_pa_id, existing["id"]))
                diperbarui += 1

    conn.commit()
    cursor.close()

    return {
        "sukses": True,
        "ditambah": ditambah,
        "diperbarui": diperbarui,
        "diaktifkan": diaktifkan,
        "dilewati": dilewati,
        "gagal": gagal,
        "pesan": (
            f"Impor selesai: {ditambah} akun baru ditambahkan, {diperbarui} akun diperbarui, "
            f"{diaktifkan} akun diaktifkan ulang, {dilewati} dilewati."
        ),
    }


# ==========================================================
# GENERATOR TEMPLATE EXCEL RESMI PRODI (+ KOLOM DOSEN PA)
# ==========================================================
def buat_template_excel_mahasiswa(daftar_pa=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Template Mahasiswa"

    headers = ["NIM", "Nama Lengkap", "Angkatan", "Sem", "Dosen PA", "Password (Opsional)"]
    col_widths = [18, 32, 12, 9, 28, 22]

    fill_hdr = PatternFill("solid", fgColor="2E1E2B")
    fill_note = PatternFill("solid", fgColor="FFF5F8")
    border_thin = Side(border_style="thin", color="E2CED8")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    for idx, (h, w) in enumerate(zip(headers, col_widths), start=1):
        c = ws.cell(row=1, column=idx, value=h)
        c.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        c.fill = fill_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = cell_border
        ws.column_dimensions[chr(64 + idx)].width = w
    ws.row_dimensions[1].height = 28

    pa1 = daftar_pa[0]["nama_lengkap"] if daftar_pa else "Dr. Ahmad Fauzi, M.Kom"
    pa2 = daftar_pa[1]["username"] if (daftar_pa and len(daftar_pa) > 1) else "dosenpa2"

    contoh = [
        ("0702242101", "Alya Rahmadani Putri", 2024, 5, pa1, ""),
        ("0702252044", "Muhammad Fadlan Siregar", 2025, 3, pa2, ""),
    ]
    for r_i, row_data in enumerate(contoh, start=2):
        ws.row_dimensions[r_i].height = 22
        for c_i, val in enumerate(row_data, start=1):
            cell = ws.cell(row=r_i, column=c_i, value=val)
            cell.font = Font(name="Calibri", size=10.5, color="2E1E2B")
            cell.border = cell_border
            if c_i == 1:
                cell.number_format = "@"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c_i in (3, 4):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    for r_i in range(4, 201):
        ws.cell(row=r_i, column=1).number_format = "@"

    ws.merge_cells("A5:F5")
    note = ws["A5"]
    note.value = (
        "Catatan: Kolom Dosen PA dapat diisi nama lengkap, nama tanpa gelar (misal: Ahmad Fauzi), atau username PA. "
        "Kosongkan Password agar otomatis sama dengan NIM. Hapus 2 baris contoh sebelum mengunggah."
    )
    note.font = Font(name="Calibri", size=9.5, italic=True, color="9E325D")
    note.fill = fill_note
    note.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
    ws.row_dimensions[5].height = 30

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf