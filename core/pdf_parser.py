import difflib
import io
import os
import re
import statistics
import time
import pdfplumber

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

_OCR_INSTANCE = None

BOBOT_KE_HURUF = {
    "4": "A",
    "3": "B",
    "2": "C",
    "1": "D",
    "0": "E",
}

SKOR_HURUF = {"A": 4, "B": 3, "C": 2, "D": 1, "E": 0}

LABEL_MK = {
    "matematika_diskrit": "Matematika Diskrit",
    "algoritma_pemrograman": "Algoritma & Pemrograman Terstruktur",
    "struktur_data": "Struktur Data",
    "sistem_basis_data": "Sistem Basis Data / SMBD",
    "sistem_operasi": "Sistem Operasi",
    "statistika": "Statistika & Probabilitas",
    "imk": "Interaksi Manusia & Komputer (IMK)",
    "apsi": "Analisis & Perancangan SI (APSI)",
    "pbwb": "Pemrograman Berbasis Web Dasar (PBWB)",
    "pbo": "Pemrograman Berorientasi Objek (PBO)",
    "tata_kelola_ti": "Tata Kelola TI (IT Governance)",
    "erp": "Enterprise Resource Planning (ERP)",
}

# Kode MK unik Kurikulum 2021 & 2025 (01070210 dikecualikan karena ganda: SIM & Sistem Operasi)
KODE_MK_UNIK = {
    "01070203": "matematika_diskrit",
    "25010702204": "matematika_diskrit",
    "01070202": "algoritma_pemrograman",
    "25010702203": "algoritma_pemrograman",
    "01070211": "struktur_data",
    "25010702206": "struktur_data",
    "01070206": "sistem_basis_data",
    "25010702207": "sistem_basis_data",
    "25010702208": "sistem_operasi",
    "01070266": "statistika",
    "25010702209": "statistika",
    "01070220": "imk",
    "25010702215": "imk",
    "01070212": "apsi",
    "01070217": "pbwb",
    "01070227": "pbo",
    "25010702213": "pbo",
    "01070234": "tata_kelola_ti",
    "01070267": "erp",
}

ALIAS_MK = {
    "matematika_diskrit": [
        "matematika diskrit",
    ],
    "algoritma_pemrograman": [
        "algoritma dan pemrograman terstruktur",
        "algoritma pemrograman terstruktur",
        "algoritma dan pemrograman",
    ],
    "struktur_data": [
        "struktur data",
    ],
    "sistem_basis_data": [
        "sistem manajemen basis data",
        "sistem basis data",
    ],
    "sistem_operasi": [
        "sistem operasi",
    ],
    "statistika": [
        "statistika dan probabilitas",
        "statistika probabilitas",
        "statistika",
    ],
    "imk": [
        "interaksi manusia dan komputer",
        "interaksi manusia komputer",
    ],
    "apsi": [
        "analisis dan perancangan sistem informasi",
        "analisis perancangan sistem informasi",
    ],
    "pbwb": [
        "pemrograman berbasis web dasar",
    ],
    "pbo": [
        "pemrograman berorientasi objek",
    ],
    "tata_kelola_ti": [
        "tata kelola teknologi informasi",
        "tata kelola ti",
        "it governance",
    ],
    "erp": [
        "enterprise resource planning",
    ],
}

ALIAS_MKP_BERJALAN = {
    "Path 1: Data Analytics & Data Science": [
        "big data analytics",
        "data mining",
        "data science",
    ],
    "Path 2: Kecerdasan Buatan & Sistem Cerdas": [
        "artificial intelligence",
        "machine learning",
        "expert system",
    ],
    "Path 3: Cloud Computing, Aplikasi Web & SIG": [
        "cloud computing",
        "google programming",
        "sistem informasi geografis",
    ],
    "Path 4: Multimedia & Aplikasi Interaktif": [
        "multimedia",
        "aplikasi edukasi interaktif",
        "augmented and virtual reality",
    ],
}


def _get_ocr_engine():
    """Inisialisasi RapidOCR sekali saja dengan konfigurasi optimal CPU."""
    global _OCR_INSTANCE
    if _OCR_INSTANCE is None and RapidOCR is not None:
        threads = min(4, os.cpu_count() or 2)
        try:
            _OCR_INSTANCE = RapidOCR(
                det_limit_side_len=1024,
                use_cls=False,
                intra_op_num_threads=threads,
            )
        except TypeError:
            try:
                _OCR_INSTANCE = RapidOCR(det_limit_side_len=1024, use_cls=False)
            except TypeError:
                _OCR_INSTANCE = RapidOCR()
    return _OCR_INSTANCE


def _normalisasi(teks):
    if not teks:
        return ""
    s = str(teks).lower().replace("&", " dan ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _bersihkan_teks_nama(teks_norm):
    s = re.sub(r"\b\d+\b", " ", teks_norm)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _larangan_kunci(key, teks_norm):
    """Mencegah tabrakan antar mata kuliah yang namanya mirip."""
    if key == "sistem_basis_data" and "lanjut" in teks_norm:
        return True
    if key == "pbwb" and "lanjut" in teks_norm:
        return True
    if key == "sistem_operasi" and any(w in teks_norm for w in ("informasi", "manajemen", "basis")):
        return True
    return False


def _cocokkan_key_mk(teks_norm, izinkan_fuzzy=False, abaikan_keys=None):
    """
    Mencocokkan baris dengan 12 MK prasyarat:
    - Mode exact (izinkan_fuzzy=False): Exact substring alias & Kode MK unik
    - Mode fuzzy (izinkan_fuzzy=True): Fuzzy matching ketat (>= 0.86) hanya untuk MK yang belum ketemu
    """
    if not teks_norm:
        return None, None, None

    abaikan_keys = abaikan_keys or set()

    if not izinkan_fuzzy:
        # Jalur 1: Exact substring alias
        for key, daftar_alias in ALIAS_MK.items():
            if key in abaikan_keys or _larangan_kunci(key, teks_norm):
                continue
            for alias in daftar_alias:
                if alias in teks_norm:
                    return key, alias, "exact"

        # Jalur 2: Kode MK unik
        for kode_match in re.findall(r"\b(010702\d{2,3}|25010702\d{3})\b", teks_norm):
            if kode_match in KODE_MK_UNIK:
                key = KODE_MK_UNIK[kode_match]
                if key not in abaikan_keys and not _larangan_kunci(key, teks_norm):
                    return key, ALIAS_MK[key][0], "exact"
        return None, None, None

    # Jalur 3: Fuzzy matching ketat (>= 0.86) khusus untuk MK yang belum ketemu di pass exact
    teks_huruf = _bersihkan_teks_nama(teks_norm)
    if len(teks_huruf) < 8:
        return None, None, None

    kata_baris = teks_huruf.split()
    best_key = None
    best_alias = None
    best_score = 0.0

    for key, daftar_alias in ALIAS_MK.items():
        if key in abaikan_keys or _larangan_kunci(key, teks_huruf):
            continue

        for alias in daftar_alias:
            n_kata = len(alias.split())
            kandidat_teks = [teks_huruf]
            if len(kata_baris) >= n_kata:
                for i in range(len(kata_baris) - n_kata + 1):
                    kandidat_teks.append(" ".join(kata_baris[i:i + n_kata]))

            for kand in kandidat_teks:
                if abs(len(kand) - len(alias)) > max(4, len(alias) * 0.25):
                    continue
                skor = difflib.SequenceMatcher(None, kand, alias).ratio()
                if skor > best_score:
                    best_score = skor
                    best_key = key
                    best_alias = alias

    if best_score >= 0.86:
        return best_key, best_alias, "fuzzy"

    return None, None, None


def _cocokkan_mkp_berjalan(teks_norm):
    for nama_path, daftar_mkp in ALIAS_MKP_BERJALAN.items():
        for mkp in daftar_mkp:
            if mkp in teks_norm:
                return nama_path
    return None


def _simpan_nilai(nilai_dict, sumber_dict, key_mk, huruf_baru, kualitas="exact"):
    """
    Menyimpan nilai mutu dengan prioritas kualitas kecocokan:
    - Kecocokan 'exact' selalu menimpa 'fuzzy'
    - Dalam kualitas yang sama (misal MK diulang), ambil nilai mutu terbaik
    """
    if not key_mk or huruf_baru not in SKOR_HURUF:
        return

    kualitas_lama = sumber_dict.get(key_mk)
    if kualitas_lama is None:
        nilai_dict[key_mk] = huruf_baru
        sumber_dict[key_mk] = kualitas
    elif kualitas == "exact" and kualitas_lama == "fuzzy":
        nilai_dict[key_mk] = huruf_baru
        sumber_dict[key_mk] = "exact"
    elif kualitas == kualitas_lama and SKOR_HURUF[huruf_baru] > SKOR_HURUF[nilai_dict[key_mk]]:
        nilai_dict[key_mk] = huruf_baru


def _ekstrak_huruf_prioritas_bobot(teks_ekor):
    """Membaca nilai mutu dari kiri ke kanan: prioritaskan Bobot (4.00/3,00) sebelum huruf tunggal."""
    if not teks_ekor:
        return None

    bersih = re.sub(r"\([^)]*\)", " ", teks_ekor).strip()

    # Prioritas 1: Bobot desimal 4.00 / 3,00 / 4.0O
    m_bobot = re.search(r"\b([0-4])\s*[.,]\s*[0oO]{2}\b", bersih)
    if m_bobot:
        return BOBOT_KE_HURUF[m_bobot.group(1)]

    # Prioritas 2: Huruf mutu tunggal A-E
    m_huruf = re.search(r"(?:^|\s)([ABCDE])(?:\s|$)", bersih)
    if m_huruf:
        return m_huruf.group(1).upper()

    # Prioritas 3: Bobot 1 desimal (4.0 / 3,0)
    m_bobot_1 = re.search(r"\b([0-4])\s*[.,]\s*[0oO]\b", bersih)
    if m_bobot_1:
        return BOBOT_KE_HURUF[m_bobot_1.group(1)]

    return None


def _ambil_ekor_setelah_alias(baris_asli, alias_norm):
    for kata in reversed(alias_norm.split()):
        if len(kata) < 3:
            continue
        m = re.search(re.escape(kata), baris_asli, flags=re.IGNORECASE)
        if m:
            return baris_asli[m.end():]
    return baris_asli


def _ekstrak_ipk_dari_teks(teks):
    pola_ipk = [
        r"(?:indeks\s+prestas\w*\s+kumulat\w*|kumulat\w*[\s\S]{0,20}?ipk)[\s\S]{0,80}?([0-4]\s*[.,]\s*\d{2})",
        r"\(?\s*[i1l]pk\s*\)?[\s:\-]{0,30}([0-4]\s*[.,]\s*\d{2})",
    ]
    for pola in pola_ipk:
        m = re.search(pola, teks, flags=re.IGNORECASE)
        if m:
            angka = re.sub(r"\s+", "", m.group(1)).replace(",", ".")
            val = round(float(angka), 2)
            if 0.0 <= val <= 4.0:
                return val
    return None


def _ekstrak_ipk_dari_boxes(boxes, median_h):
    label_boxes = []
    for b in boxes:
        norm = _normalisasi(b["text"])
        if "kumulat" in norm or re.search(r"\b[i1l]pk\b", norm):
            label_boxes.append(b)

    for lb in label_boxes:
        kandidat = [
            b for b in boxes
            if b["x_left"] >= lb["x_left"] - 10
            and abs(b["y"] - lb["y"]) <= max(14.0, median_h * 1.6)
        ]
        kandidat.sort(key=lambda it: it["x_left"])
        gabung = " ".join(it["text"] for it in kandidat)
        m = re.search(r"\b([0-4]\s*[.,]\s*\d{2})\b", gabung)
        if m:
            val = round(float(re.sub(r"\s+", "", m.group(1)).replace(",", ".")), 2)
            if 0.0 <= val <= 4.0:
                return val
    return None


def _kelompokkan_baris_kiri(boxes, img_width, toleransi_y):
    kiri = [b for b in boxes if b["x_left"] < img_width * 0.62]
    kiri.sort(key=lambda item: item["y"])
    baris_list = []

    for b in kiri:
        ditempatkan = False
        for grup in baris_list:
            if abs(b["y"] - grup["y_anchor"]) <= toleransi_y:
                grup["items"].append(b)
                ditempatkan = True
                break
        if not ditempatkan:
            baris_list.append({"y_anchor": b["y"], "items": [b]})

    hasil = []
    for grup in baris_list:
        grup["items"].sort(key=lambda it: it["x_left"])
        y_nama = statistics.median(it["y"] for it in grup["items"])
        x_kanan_nama = max(it["x_right"] for it in grup["items"])
        hasil.append({
            "y": y_nama,
            "x_right": x_kanan_nama,
            "items": grup["items"],
            "teks": " ".join(it["text"] for it in grup["items"]),
        })
    return hasil


def _cari_nilai_sejajar_y(all_boxes, target_y, min_x, img_width, median_h):
    batas_x = max(min_x - 4, img_width * 0.55)
    tol_ketat = max(5.0, median_h * 0.60)

    kanan = [
        b for b in all_boxes
        if b["x_left"] >= batas_x and abs(b["y"] - target_y) <= tol_ketat
    ]
    kanan.sort(key=lambda it: it["x_left"])
    if not kanan:
        return None

    return _ekstrak_huruf_prioritas_bobot(" ".join(it["text"] for it in kanan))


def _proses_halaman_spasial(all_boxes, img_width, median_h, nilai_mk, sumber_mk):
    """Pemindaian 2-Pass: Pass 1 khusus Exact/Kode MK, Pass 2 Fuzzy ketat hanya untuk MK tersisa."""
    mkp_terdeteksi = None
    tol_y = max(4.5, median_h * 0.45)
    baris_kiri = _kelompokkan_baris_kiri(all_boxes, img_width, tol_y)

    # Pass 1: Exact alias & Kode MK unik
    baris_belum_cocok = []
    for b in baris_kiri:
        norm = _normalisasi(b["teks"])
        if not norm:
            continue
        if not mkp_terdeteksi:
            mkp_terdeteksi = _cocokkan_mkp_berjalan(norm)

        key_mk, _, kualitas = _cocokkan_key_mk(norm, izinkan_fuzzy=False)
        if key_mk:
            huruf = _cari_nilai_sejajar_y(all_boxes, b["y"], b["x_right"], img_width, median_h)
            if huruf:
                _simpan_nilai(nilai_mk, sumber_mk, key_mk, huruf, kualitas=kualitas)
        else:
            baris_belum_cocok.append((b, norm))

    # Pass 2: Fuzzy ketat (>= 0.86) hanya untuk MK yang belum ditemukan di Pass 1
    if len(nilai_mk) < len(LABEL_MK):
        sudah_ketemu = set(nilai_mk.keys())
        for b, norm in baris_belum_cocok:
            key_mk, _, kualitas = _cocokkan_key_mk(norm, izinkan_fuzzy=True, abaikan_keys=sudah_ketemu)
            if key_mk:
                huruf = _cari_nilai_sejajar_y(all_boxes, b["y"], b["x_right"], img_width, median_h)
                if huruf:
                    _simpan_nilai(nilai_mk, sumber_mk, key_mk, huruf, kualitas=kualitas)
                    sudah_ketemu.add(key_mk)

    return mkp_terdeteksi


# ==========================================================
# LAPIS 1 (TERCEPAT ~0.02s): PYMUPDF SPATIAL WORDS
# ==========================================================
def _lapis_1_pymupdf_spatial(file_bytes, nilai_mk, sumber_mk):
    if pymupdf is None:
        return None, None, False

    semua_teks = []
    mkp_terdeteksi = None
    ipk = None
    total_kata = 0

    with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
        for page in doc:
            words = page.get_text("words") or []
            total_kata += len(words)
            if not words:
                continue

            boxes = [
                {
                    "y": (w[1] + w[3]) / 2.0,
                    "x_left": w[0],
                    "x_right": w[2],
                    "h": max(1.0, w[3] - w[1]),
                    "text": w[4],
                }
                for w in words
            ]
            median_h = statistics.median(b["h"] for b in boxes)
            semua_teks.append(" ".join(b["text"] for b in boxes))

            mkp_hal = _proses_halaman_spasial(boxes, page.rect.width, median_h, nilai_mk, sumber_mk)
            if mkp_hal and not mkp_terdeteksi:
                mkp_terdeteksi = mkp_hal

            if ipk is None:
                ipk = _ekstrak_ipk_dari_boxes(boxes, median_h)

    if ipk is None and semua_teks:
        ipk = _ekstrak_ipk_dari_teks("\n".join(semua_teks))

    punya_teks_asli = total_kata >= 15
    return ipk, mkp_terdeteksi, punya_teks_asli


# ==========================================================
# LAPIS 2: PDFPLUMBER (HANYA JIKA PDF PUNYA TEKS ASLI)
# ==========================================================
def _lapis_2_pdfplumber(file_bytes, nilai_mk, sumber_mk):
    semua_teks = []
    mkp_terdeteksi = None

    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            teks_hal = page.extract_text() or ""
            if not teks_hal.strip():
                continue
            semua_teks.append(teks_hal)

            # Hindari extract_tables() jika halaman dipenuhi ribuan vektor
            if (len(page.lines) + len(page.rects)) < 600:
                for table in (page.extract_tables() or []):
                    for row in table:
                        if not row:
                            continue
                        sel_bersih = [str(c).replace("\n", " ").strip() if c else "" for c in row]
                        for idx, isi_sel in enumerate(sel_bersih):
                            norm = _normalisasi(isi_sel)
                            if not norm:
                                continue
                            if not mkp_terdeteksi:
                                mkp_terdeteksi = _cocokkan_mkp_berjalan(norm)
                            key_mk, _, kualitas = _cocokkan_key_mk(norm, izinkan_fuzzy=False)
                            if key_mk:
                                ekor = " ".join(sel_bersih[idx + 1:])
                                huruf = _ekstrak_huruf_prioritas_bobot(ekor)
                                if huruf:
                                    _simpan_nilai(nilai_mk, sumber_mk, key_mk, huruf, kualitas=kualitas)
                                break

            for baris in teks_hal.splitlines():
                norm_b = _normalisasi(baris)
                if not norm_b:
                    continue
                if not mkp_terdeteksi:
                    mkp_terdeteksi = _cocokkan_mkp_berjalan(norm_b)
                key_mk, alias, kualitas = _cocokkan_key_mk(norm_b, izinkan_fuzzy=False)
                if key_mk and key_mk not in nilai_mk:
                    ekor = _ambil_ekor_setelah_alias(baris, alias)
                    huruf = _ekstrak_huruf_prioritas_bobot(ekor)
                    if huruf:
                        _simpan_nilai(nilai_mk, sumber_mk, key_mk, huruf, kualitas=kualitas)

    ipk = _ekstrak_ipk_dari_teks("\n".join(semua_teks)) if semua_teks else None
    return ipk, mkp_terdeteksi


# ==========================================================
# LAPIS 3: OCR LOKAL (SINGLE-PASS 135 DPI + AUTO-CROP)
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
    y0 = max(0, int(ys[0]) - pad)
    y1 = min(img_rgb.shape[0], int(ys[-1]) + pad)
    x0 = max(0, int(xs[0]) - pad)
    x1 = min(img_rgb.shape[1], int(xs[-1]) + pad)
    return img_rgb[y0:y1, x0:x1]


def _lapis_3_ocr_lokal(file_bytes, nilai_mk, sumber_mk):
    if pymupdf is None or RapidOCR is None or np is None:
        return None, None

    ocr_engine = _get_ocr_engine()
    if ocr_engine is None:
        return None, None

    semua_teks = []
    mkp_terdeteksi = None
    ipk = None

    with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
        for page in doc:
            # 135 DPI seimbang antara kecepatan CPU dan ketajaman huruf tabel transkrip
            pix = page.get_pixmap(dpi=135, colorspace=pymupdf.csRGB)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            img = _crop_margin_putih(img)
            img_w = img.shape[1]

            try:
                ocr_result, _ = ocr_engine(img, use_det=True, use_cls=False, use_rec=True)
            except TypeError:
                ocr_result, _ = ocr_engine(img)

            if not ocr_result:
                continue

            boxes = []
            for box_pts, teks, _score in ocr_result:
                if not teks:
                    continue
                xs = [pt[0] for pt in box_pts]
                ys = [pt[1] for pt in box_pts]
                boxes.append({
                    "y": (min(ys) + max(ys)) / 2.0,
                    "x_left": min(xs),
                    "x_right": max(xs),
                    "h": max(1.0, max(ys) - min(ys)),
                    "text": str(teks).strip(),
                })

            if not boxes:
                continue

            median_h = statistics.median(b["h"] for b in boxes)
            semua_teks.append(" ".join(
                b["text"] for b in sorted(boxes, key=lambda it: (round(it["y"] / 15), it["x_left"]))
            ))

            mkp_hal = _proses_halaman_spasial(boxes, img_w, median_h, nilai_mk, sumber_mk)
            if mkp_hal and not mkp_terdeteksi:
                mkp_terdeteksi = mkp_hal

            if ipk is None:
                ipk = _ekstrak_ipk_dari_boxes(boxes, median_h)

    if ipk is None and semua_teks:
        ipk = _ekstrak_ipk_dari_teks("\n".join(semua_teks))
    return ipk, mkp_terdeteksi


def ekstrak_transkrip_pdf(file_bytes):
    """
    Parser Transkrip Nilai Hybrid 3 Lapis (100% Lokal di Memori):
    1. PyMuPDF Spatial (~0.02 dtk — cek langsung apakah PDF memiliki teks asli)
    2. pdfplumber (hanya jika PDF punya teks asli tetapi belum lengkap)
    3. RapidOCR Lokal (langsung dijalankan tanpa pdfplumber bila PDF berupa gambar/vektor)
    """
    nilai_mk = {}
    sumber_mk = {}
    ipk = None
    mkp_terdeteksi = None
    metode_dipakai = []
    waktu_detail = {}

    try:
        # Lapis 1: PyMuPDF Spatial (sangat cepat)
        t0 = time.time()
        ipk_1, mkp_1, punya_teks_asli = _lapis_1_pymupdf_spatial(file_bytes, nilai_mk, sumber_mk)
        waktu_detail["pymupdf"] = round(time.time() - t0, 2)

        if ipk_1 is not None:
            ipk = ipk_1
        if mkp_1:
            mkp_terdeteksi = mkp_1
        if ipk is not None or len(nilai_mk) > 0:
            metode_dipakai.append("Spatial PDF")

        # Lapis 2: pdfplumber (HANYA jika PDF benar-benar punya teks asli dan data belum lengkap)
        if punya_teks_asli and (len(nilai_mk) < len(LABEL_MK) or ipk is None):
            t1 = time.time()
            sebelum = len(nilai_mk)
            ipk_2, mkp_2 = _lapis_2_pdfplumber(file_bytes, nilai_mk, sumber_mk)
            waktu_detail["pdfplumber"] = round(time.time() - t1, 2)

            if ipk is None and ipk_2 is not None:
                ipk = ipk_2
            if not mkp_terdeteksi and mkp_2:
                mkp_terdeteksi = mkp_2
            if len(nilai_mk) > sebelum or (ipk_1 is None and ipk_2 is not None):
                metode_dipakai.append("Teks Langsung")

        # Lapis 3: OCR Lokal (hanya jika masih belum lengkap; langsung lompat ke sini untuk PDF vektor/gambar)
        if (len(nilai_mk) < len(LABEL_MK) or ipk is None) and pymupdf is not None and RapidOCR is not None:
            t2 = time.time()
            sebelum = len(nilai_mk)
            ipk_3, mkp_3 = _lapis_3_ocr_lokal(file_bytes, nilai_mk, sumber_mk)
            waktu_detail["ocr_lokal"] = round(time.time() - t2, 2)

            if ipk is None and ipk_3 is not None:
                ipk = ipk_3
            if not mkp_terdeteksi and mkp_3:
                mkp_terdeteksi = mkp_3
            if len(nilai_mk) > sebelum or (ipk_1 is None and ipk_3 is not None):
                metode_dipakai.append("OCR Lokal")

    except Exception as e:
        return {
            "sukses": False,
            "pesan": f"Gagal memproses berkas PDF: {str(e)}",
        }

    mk_belum_ditemukan = [
        {"key": k, "label": LABEL_MK[k]}
        for k in LABEL_MK
        if k not in nilai_mk
    ]

    if ipk is None and len(nilai_mk) == 0:
        return {
            "sukses": False,
            "pesan": (
                "Tidak ditemukan data IPK maupun mata kuliah prasyarat pada PDF ini. "
                "Pastikan file yang diunggah adalah Transkrip Nilai Sementara dari Portal SIA."
            ),
        }

    label_metode = " + ".join(metode_dipakai) if metode_dipakai else "Hybrid"
    return {
        "sukses": True,
        "ipk": ipk,
        "nilai_mk": nilai_mk,
        "jumlah_terdeteksi": len(nilai_mk),
        "total_mk_wajib": len(LABEL_MK),
        "mk_belum_ditemukan": mk_belum_ditemukan,
        "mkp_terdeteksi": mkp_terdeteksi,
        "metode": label_metode,
        "waktu_detail": waktu_detail,
        "pesan": (
            f"Berhasil membaca {len(nilai_mk)}/{len(LABEL_MK)} mata kuliah prasyarat"
            + (f" dan IPK {ipk:.2f}" if ipk is not None else " (IPK tidak terdeteksi, isi manual)")
            + f" [Metode: {label_metode}]."
        ),
    }