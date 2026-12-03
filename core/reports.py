import hashlib
import io
import json
import math
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.chat_analyzer import (
    KATEGORI_KENDALA,
    TINGKAT_URGENSI,
    analisis_kolektif_makro,
    analisis_sesi_mikro,
)
from core.db import parse_json_field
from core.pa_service import (
    STATUS_BIMBINGAN_META,
    ambil_laporan_bimbingan_pa,
    ambil_profil_pa,
)
from core.terminology import normalkan_istilah_teks

STATUS_LABELS = {
    "rekomendasi_tunggal": "Rekomendasi Tunggal",
    "konsultasi_konflik": "Konflik Multi-Peminatan (P5)",
    "konsultasi_ipk": "Prioritas IPK < 2,75 (P6)",
    "konsultasi_belum_memenuhi": "Belum Memenuhi Syarat",
}

PRIORITAS_LABELS = {
    "konsultasi_ipk": "Prioritas IPK < 2,75 (P6)",
    "konsultasi_konflik": "Konflik Multi-Peminatan (P5)",
    "konsultasi_belum_memenuhi": "Belum Memenuhi Syarat",
    "transisi_smt5": "Pengajuan Transisi Mata Kuliah Peminatan (Smt 5+)",
}

BULAN_ID = (
    "", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)


def ambil_daftar_angkatan(conn):
    """Mengambil daftar tahun angkatan aktif yang tersedia di database."""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT angkatan
        FROM mahasiswa
        WHERE deleted_at IS NULL AND angkatan IS NOT NULL
        ORDER BY angkatan DESC
    """)
    hasil = [int(row[0]) for row in cursor.fetchall() if row[0]]
    cursor.close()
    return hasil


def ambil_daftar_pa_aktif(conn):
    """Mengambil daftar Dosen PA aktif untuk dropdown filter Laporan Admin Prodi."""
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT id, username, nama_lengkap
        FROM dosen_pa
        WHERE deleted_at IS NULL
        ORDER BY nama_lengkap ASC
    """)
    hasil = cursor.fetchall()
    cursor.close()
    return hasil


def _format_tanggal_id(dt):
    if not dt:
        return "-"
    return f"{dt.day:02d} {BULAN_ID[dt.month]} {dt.year}"


def _format_waktu_id(dt):
    if not dt:
        return "-"
    return f"{dt.day:02d} {BULAN_ID[dt.month]} {dt.year} {dt.strftime('%H:%M')}"


def _ringkasan_filter_teks(filters, label_map):
    bagian = []
    tgl_m = filters.get("tgl_mulai", "").strip()
    tgl_s = filters.get("tgl_selesai", "").strip()
    if tgl_m and tgl_s:
        bagian.append(f"Periode: {tgl_m} s.d. {tgl_s}")
    elif tgl_m:
        bagian.append(f"Mulai Tanggal: {tgl_m}")
    elif tgl_s:
        bagian.append(f"Sampai Tanggal: {tgl_s}")

    for key, label in label_map.items():
        val = str(filters.get(key, "")).strip()
        if not val:
            continue
        if key == "status":
            val = STATUS_LABELS.get(val, val)
        elif key == "kategori" and val in PRIORITAS_LABELS:
            val = PRIORITAS_LABELS[val]
        elif key == "sumber":
            val = "Transkrip Nilai PDF SIA" if val == "pdf_transkrip" else "Input Manual Transkrip Nilai"
        elif key == "angkatan":
            val = f"Angkatan {val}"
        elif key == "semester":
            val = f"Semester {val}"
        elif key == "ipk_maks":
            val = f"IPK <= {val}"
        bagian.append(f"{label}: {val}")

    return " | ".join(bagian) if bagian else "Semua Data (Tanpa Filter)"


def _ambil_basis_konsultasi(conn, filters):
    """Mengambil baris dasar riwayat konsultasi + info Dosen PA & status validasinya."""
    cursor = conn.cursor(dictionary=True)
    sql = """
        SELECT r.id, r.hasil_keputusan, r.status_keputusan, r.detail_nilai_json,
               r.fakta_inferensi_json, r.trace_json, r.gap_analysis_json, r.created_at,
               m.nim, m.nama_lengkap, m.angkatan, m.semester, m.dosen_pa_id,
               d.nama_lengkap AS nama_dosen_pa,
               v.status_bimbingan, v.peminatan_disetujui, v.feedback_pa, v.updated_at AS tgl_validasi
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        LEFT JOIN dosen_pa d ON m.dosen_pa_id = d.id AND d.deleted_at IS NULL
        LEFT JOIN validasi_bimbingan_pa v ON v.riwayat_konsultasi_id = r.id
        WHERE 1=1
    """
    params = []

    if filters.get("tgl_mulai"):
        sql += " AND DATE(r.created_at) >= %s"
        params.append(filters["tgl_mulai"])
    if filters.get("tgl_selesai"):
        sql += " AND DATE(r.created_at) <= %s"
        params.append(filters["tgl_selesai"])
    if filters.get("angkatan"):
        try:
            sql += " AND m.angkatan = %s"
            params.append(int(filters["angkatan"]))
        except ValueError:
            pass
    if filters.get("semester"):
        try:
            sql += " AND m.semester = %s"
            params.append(int(filters["semester"]))
        except ValueError:
            pass

    sql += " ORDER BY r.created_at DESC"
    cursor.execute(sql, tuple(params))
    raw_rows = cursor.fetchall()
    cursor.close()

    hasil = []
    for row in raw_rows:
        detail = parse_json_field(row["detail_nilai_json"]) or {}
        fakta = parse_json_field(row["fakta_inferensi_json"]) or {}
        trace = parse_json_field(row["trace_json"]) or {}
        gap = parse_json_field(row["gap_analysis_json"]) or []

        for g in gap:
            g["peminatan"] = normalkan_istilah_teks(g.get("peminatan", ""))

        st_pa = row.get("status_bimbingan") or "menunggu_review"
        if st_pa not in STATUS_BIMBINGAN_META:
            st_pa = "menunggu_review"

        row["hasil_keputusan"] = normalkan_istilah_teks(row["hasil_keputusan"])
        row["detail_nilai"] = detail
        row["fakta"] = fakta
        row["trace"] = trace
        row["gap_analysis"] = gap
        row["angkatan"] = row.get("angkatan") or "-"
        row["nama_dosen_pa"] = row.get("nama_dosen_pa") or "Belum Di-Plot"
        row["status_pa_kode"] = st_pa
        row["status_pa_label"] = STATUS_BIMBINGAN_META[st_pa]["label"]
        row["status_pa_singkat"] = STATUS_BIMBINGAN_META[st_pa]["singkat"]
        row["status_pa_badge"] = STATUS_BIMBINGAN_META[st_pa]["badge"]
        row["peminatan_disetujui"] = normalkan_istilah_teks(row.get("peminatan_disetujui") or "")
        row["feedback_pa"] = row.get("feedback_pa") or ""
        row["sumber_input"] = detail.get("sumber_input", "manual_khs")
        row["sumber_label"] = "PDF SIA" if row["sumber_input"] == "pdf_transkrip" else "Manual Transkrip"
        row["mkp_berjalan"] = normalkan_istilah_teks(detail.get("status_mkp_berjalan", "") or "-")
        row["ingin_transisi"] = str(detail.get("ingin_transisi_skripsi", "0")) == "1"
        row["status_label"] = STATUS_LABELS.get(row["status_keputusan"], row["status_keputusan"])
        row["aturan_teks"] = ", ".join(trace.get("aturan_terpicu") or []) or "0 Match"
        row["kandidat"] = [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])]
        hasil.append(row)

    return hasil


# ==========================================================
# LAPORAN 01: REKAPITULASI KONSULTASI MAHASISWA
# ==========================================================
def ambil_laporan_konsultasi(conn, filters):
    semua = _ambil_basis_konsultasi(conn, filters)
    q = filters.get("q", "").strip().lower()
    status = filters.get("status", "").strip()
    sumber = filters.get("sumber", "").strip()

    rows = []
    for r in semua:
        if status and r["status_keputusan"] != status:
            continue
        if sumber and r["sumber_input"] != sumber:
            continue
        if q:
            haystack = " ".join([
                str(r["nim"]),
                str(r["nama_lengkap"]),
                str(r["angkatan"]),
                str(r["hasil_keputusan"]),
                str(r["aturan_teks"]),
                str(r["mkp_berjalan"]),
            ]).lower()
            if q not in haystack:
                continue
        rows.append(r)

    total = len(rows)
    rata_ipk = round(sum(float(r["fakta"].get("ipk", 0)) for r in rows) / total, 2) if total else 0.0
    jml_tunggal = sum(1 for r in rows if r["status_keputusan"] == "rekomendasi_tunggal")
    jml_pa = total - jml_tunggal
    jml_pdf = sum(1 for r in rows if r["sumber_input"] == "pdf_transkrip")

    ringkasan = {
        "total": total,
        "rata_ipk": rata_ipk,
        "rekomendasi_tunggal": jml_tunggal,
        "perlu_pa": jml_pa,
        "dari_pdf": jml_pdf,
        "filter_teks": _ringkasan_filter_teks(
            filters,
            {
                "q": "Kata Kunci",
                "status": "Status",
                "angkatan": "Angkatan",
                "semester": "Semester",
                "sumber": "Sumber Input",
            },
        ),
    }
    return rows, ringkasan


# ==========================================================
# LAPORAN 02: PRIORITAS BIMBINGAN DOSEN PA (+ STATUS PA)
# ==========================================================
def ambil_laporan_bimbingan(conn, filters):
    semua = _ambil_basis_konsultasi(conn, filters)
    q = filters.get("q", "").strip().lower()
    kategori = filters.get("kategori", "").strip()
    dosen_pa_filter = filters.get("dosen_pa_id", "").strip()
    status_pa_filter = filters.get("status_pa", "").strip()
    ipk_maks_str = filters.get("ipk_maks", "").strip()
    ipk_maks = None
    if ipk_maks_str:
        try:
            ipk_maks = float(ipk_maks_str)
        except ValueError:
            ipk_maks = None

    pa_label_filter = ""
    if dosen_pa_filter == "belum":
        pa_label_filter = "Belum Di-Plot"
    elif dosen_pa_filter.isdigit():
        pa_obj = ambil_profil_pa(conn, int(dosen_pa_filter))
        pa_label_filter = pa_obj["nama_lengkap"] if pa_obj else dosen_pa_filter

    rows = []
    for r in semua:
        st = r["status_keputusan"]
        is_transisi = r["ingin_transisi"] and r["mkp_berjalan"] != "-"

        if st == "rekomendasi_tunggal" and not is_transisi:
            continue

        if dosen_pa_filter == "belum" and r.get("dosen_pa_id") is not None:
            continue
        elif dosen_pa_filter.isdigit() and str(r.get("dosen_pa_id") or "") != dosen_pa_filter:
            continue

        if status_pa_filter and r["status_pa_kode"] != status_pa_filter:
            continue

        ipk_val = float(r["fakta"].get("ipk", 0))
        if ipk_maks is not None and ipk_val > ipk_maks:
            continue

        if st == "konsultasi_ipk":
            kat_kode = "konsultasi_ipk"
            urgensi = "Tinggi"
            gap_top = r["gap_analysis"][0] if r["gap_analysis"] else None
            detail_tindak = (
                f"Terdekat: {gap_top['peminatan']} ({gap_top['persentase_pemenuhan']}%)"
                if gap_top else "Fokus pemulihan IPK"
            )
            saran_pa = "Evaluasi beban SKS, susun rencana perbaikan mata kuliah nilai C/D/E hingga IPK >= 2,75."
        elif st == "konsultasi_konflik":
            kat_kode = "konsultasi_konflik"
            urgensi = "Sedang"
            detail_tindak = ", ".join(r["kandidat"]) if r["kandidat"] else "-"
            saran_pa = "Bantu mahasiswa memilih 1 fokus skripsi dari kandidat yang terpenuhi sesuai minat & kesiapan."
        elif st == "konsultasi_belum_memenuhi":
            kat_kode = "konsultasi_belum_memenuhi"
            urgensi = "Tinggi"
            gap_top = r["gap_analysis"][0] if r["gap_analysis"] else None
            detail_tindak = (
                f"Terdekat: {gap_top['peminatan']} ({gap_top['persentase_pemenuhan']}%)"
                if gap_top else "Belum ada peminatan terdekat"
            )
            saran_pa = "Tentukan target perbaikan 1-2 mata kuliah prasyarat atau kelengkapan portofolio/magang IT."
        else:
            kat_kode = "transisi_smt5"
            urgensi = "Sedang"
            detail_tindak = f"Jalur Berjalan: {r['mkp_berjalan']} -> Cocok: {r['hasil_keputusan']}"
            saran_pa = "Diskusikan 3 strategi aman (skripsi hybrid, pivot ke pengembangan aplikasi wajib Prodi, atau evaluasi revisi KRS)."

        if kategori:
            if kategori == "transisi_smt5":
                if not is_transisi:
                    continue
            elif kat_kode != kategori:
                continue

        kat_label = PRIORITAS_LABELS.get(kat_kode, kat_kode)
        if is_transisi and kat_kode != "transisi_smt5":
            kat_label += " + Transisi Smt 5+"

        if q:
            haystack = (
                f"{r['nim']} {r['nama_lengkap']} {r['angkatan']} {r['nama_dosen_pa']} "
                f"{r['status_pa_label']} {kat_label} {detail_tindak} {saran_pa}"
            ).lower()
            if q not in haystack:
                continue

        rows.append({
            "id": r["id"],
            "created_at": r["created_at"],
            "nim": r["nim"],
            "nama_lengkap": r["nama_lengkap"],
            "angkatan": r["angkatan"],
            "semester": r["semester"],
            "ipk": ipk_val,
            "nama_dosen_pa": r["nama_dosen_pa"],
            "status_pa_kode": r["status_pa_kode"],
            "status_pa_label": r["status_pa_label"],
            "status_pa_singkat": r["status_pa_singkat"],
            "status_pa_badge": r["status_pa_badge"],
            "peminatan_disetujui": r["peminatan_disetujui"],
            "kategori_kode": kat_kode,
            "kategori_label": kat_label,
            "urgensi": urgensi,
            "hasil_keputusan": r["hasil_keputusan"],
            "detail_tindak": detail_tindak,
            "saran_pa": saran_pa,
            "ingin_transisi": is_transisi,
        })

    rows.sort(key=lambda x: (0 if x["urgensi"] == "Tinggi" else 1, -x["created_at"].timestamp()))

    filters_display = dict(filters)
    if pa_label_filter:
        filters_display["dosen_pa_id"] = pa_label_filter
    if status_pa_filter and status_pa_filter in STATUS_BIMBINGAN_META:
        filters_display["status_pa"] = STATUS_BIMBINGAN_META[status_pa_filter]["label"]

    ringkasan = {
        "total": len(rows),
        "urgensi_tinggi": sum(1 for r in rows if r["urgensi"] == "Tinggi"),
        "kasus_ipk": sum(1 for r in rows if r["kategori_kode"] == "konsultasi_ipk"),
        "kasus_konflik": sum(1 for r in rows if r["kategori_kode"] == "konsultasi_konflik"),
        "kasus_transisi": sum(1 for r in rows if r["ingin_transisi"]),
        "sudah_disetujui_pa": sum(1 for r in rows if r["status_pa_kode"] == "disetujui"),
        "filter_teks": _ringkasan_filter_teks(
            filters_display,
            {
                "q": "Kata Kunci",
                "kategori": "Kategori Prioritas",
                "dosen_pa_id": "Dosen PA",
                "status_pa": "Status PA",
                "angkatan": "Angkatan",
                "semester": "Semester",
                "ipk_maks": "Batas IPK",
            },
        ),
    }
    return rows, ringkasan


# ==========================================================
# LAPORAN 03: ANALISIS PERCAKAPAN AI (MAP-REDUCE COLLECTIVE)
# ==========================================================
def _hitung_filter_hash(filters):
    kanonik = {
        "q": filters.get("q", "").strip().lower(),
        "tgl_mulai": filters.get("tgl_mulai", "").strip(),
        "tgl_selesai": filters.get("tgl_selesai", "").strip(),
        "angkatan": filters.get("angkatan", "").strip(),
        "semester": filters.get("semester", "").strip(),
        "kategori": filters.get("kategori", "").strip(),
        "urgensi": filters.get("urgensi", "").strip(),
    }
    raw = json.dumps(kanonik, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hitung_signature_sesi(rows):
    bagian = sorted(f"{r['id']}:{r['jumlah_pesan']}" for r in rows)
    return hashlib.sha256("|".join(bagian).encode("utf-8")).hexdigest()


def _ambil_sesi_berchat(conn, filters):
    """Mengambil seluruh sesi konsultasi yang memiliki percakapan chatbot (bebas ONLY_FULL_GROUP_BY)."""
    cursor = conn.cursor(dictionary=True)
    sql = """
        SELECT r.id, r.hasil_keputusan, r.status_keputusan, r.detail_nilai_json,
               r.fakta_inferensi_json, r.created_at AS tgl_konsultasi,
               m.nim, m.nama_lengkap, m.angkatan, m.semester,
               ch.jumlah_pesan, ch.jumlah_pesan_mhs, ch.waktu_chat_terakhir,
               rc.jumlah_pesan_teranalisis, rc.kategori_kendala, rc.tingkat_urgensi,
               rc.intisari_singkat, rc.model_ai AS model_mikro, rc.updated_at AS analyzed_at
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        JOIN (
            SELECT riwayat_konsultasi_id,
                   COUNT(*) AS jumlah_pesan,
                   SUM(CASE WHEN pengirim = 'mahasiswa' THEN 1 ELSE 0 END) AS jumlah_pesan_mhs,
                   MAX(created_at) AS waktu_chat_terakhir
            FROM riwayat_chat
            GROUP BY riwayat_konsultasi_id
        ) ch ON ch.riwayat_konsultasi_id = r.id
        LEFT JOIN ringkasan_chat rc ON rc.riwayat_konsultasi_id = r.id
        WHERE 1=1
    """
    params = []

    if filters.get("tgl_mulai"):
        sql += " AND DATE(ch.waktu_chat_terakhir) >= %s"
        params.append(filters["tgl_mulai"])
    if filters.get("tgl_selesai"):
        sql += " AND DATE(ch.waktu_chat_terakhir) <= %s"
        params.append(filters["tgl_selesai"])
    if filters.get("angkatan"):
        try:
            sql += " AND m.angkatan = %s"
            params.append(int(filters["angkatan"]))
        except ValueError:
            pass
    if filters.get("semester"):
        try:
            sql += " AND m.semester = %s"
            params.append(int(filters["semester"]))
        except ValueError:
            pass

    sql += " ORDER BY ch.waktu_chat_terakhir DESC"
    cursor.execute(sql, tuple(params))
    raw_rows = cursor.fetchall()
    cursor.close()

    hasil = []
    for row in raw_rows:
        detail = parse_json_field(row["detail_nilai_json"]) or {}
        fakta = parse_json_field(row["fakta_inferensi_json"]) or {}
        jml_pesan = int(row["jumlah_pesan"] or 0)
        jml_teranalisis = row["jumlah_pesan_teranalisis"]

        if jml_teranalisis is None:
            status_mikro = "belum"
        elif int(jml_teranalisis) < jml_pesan:
            status_mikro = "perlu_perbarui"
        else:
            status_mikro = "terkini"

        hasil.append({
            "id": row["id"],
            "nim": row["nim"],
            "nama_lengkap": row["nama_lengkap"],
            "angkatan": row.get("angkatan") or "-",
            "semester": row["semester"],
            "ipk": round(float(fakta.get("ipk", 0)), 2),
            "hasil_keputusan": normalkan_istilah_teks(row["hasil_keputusan"]),
            "status_keputusan": row["status_keputusan"],
            "mkp_berjalan": normalkan_istilah_teks(detail.get("status_mkp_berjalan", "") or "-"),
            "jumlah_pesan": jml_pesan,
            "jumlah_pesan_mhs": int(row["jumlah_pesan_mhs"] or 0),
            "waktu_chat_terakhir": row["waktu_chat_terakhir"],
            "status_mikro": status_mikro,
            "kategori_kendala": normalkan_istilah_teks(row["kategori_kendala"] or "Belum Dianalisis"),
            "tingkat_urgensi": row["tingkat_urgensi"] or "Belum",
            "intisari_singkat": normalkan_istilah_teks(row["intisari_singkat"] or ""),
            "model_mikro": row["model_mikro"] or "-",
            "analyzed_at": row["analyzed_at"],
        })

    return hasil


def ambil_laporan_percakapan(conn, filters):
    basis_sesi = _ambil_sesi_berchat(conn, filters)
    q = filters.get("q", "").strip().lower()
    kategori = filters.get("kategori", "").strip()
    urgensi = filters.get("urgensi", "").strip()

    belum_mikro_basis = sum(1 for s in basis_sesi if s["status_mikro"] != "terkini")

    rows = []
    for s in basis_sesi:
        if kategori and s["kategori_kendala"] != kategori:
            continue
        if urgensi and s["tingkat_urgensi"] != urgensi:
            continue
        if q:
            haystack = " ".join([
                str(s["nim"]),
                str(s["nama_lengkap"]),
                str(s["angkatan"]),
                str(s["hasil_keputusan"]),
                str(s["kategori_kendala"]),
                str(s["tingkat_urgensi"]),
                str(s["intisari_singkat"]),
            ]).lower()
            if q not in haystack:
                continue
        rows.append(s)

    filter_hash = _hitung_filter_hash(filters)
    signature_sesi = _hitung_signature_sesi(rows)

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM ringkasan_agregat_chat WHERE filter_hash = %s", (filter_hash,))
    agregat_raw = cursor.fetchone()
    cursor.close()

    agregat = None
    if agregat_raw:
        agregat = {
            "filter_deskripsi": normalkan_istilah_teks(agregat_raw["filter_deskripsi"]),
            "jumlah_sesi": int(agregat_raw["jumlah_sesi"] or 0),
            "ringkasan_eksekutif": normalkan_istilah_teks(agregat_raw["ringkasan_eksekutif"]),
            "kesimpulan_pola": [normalkan_istilah_teks(x) for x in (parse_json_field(agregat_raw["kesimpulan_pola_json"]) or [])],
            "solusi_prodi": [normalkan_istilah_teks(x) for x in (parse_json_field(agregat_raw["solusi_prodi_json"]) or [])],
            "sorotan_prioritas": [normalkan_istilah_teks(x) for x in (parse_json_field(agregat_raw["sorotan_prioritas_json"]) or [])],
            "model_ai": agregat_raw["model_ai"] or "-",
            "updated_at": agregat_raw["updated_at"],
            "signature_sesi": agregat_raw["signature_sesi"],
        }

    sesi_mikro_belum = sum(1 for r in rows if r["status_mikro"] != "terkini")

    if not rows:
        status_agregat = "kosong"
    elif not agregat:
        status_agregat = "belum"
    elif agregat["signature_sesi"] != signature_sesi or sesi_mikro_belum > 0:
        status_agregat = "perlu_perbarui"
    else:
        status_agregat = "terkini"

    sebaran_kategori = {}
    sebaran_urgensi = {"Tinggi": 0, "Sedang": 0, "Rendah": 0}
    for r in rows:
        if r["kategori_kendala"] != "Belum Dianalisis":
            sebaran_kategori[r["kategori_kendala"]] = sebaran_kategori.get(r["kategori_kendala"], 0) + 1
        if r["tingkat_urgensi"] in sebaran_urgensi:
            sebaran_urgensi[r["tingkat_urgensi"]] += 1

    kategori_dominan = (
        max(sebaran_kategori.items(), key=lambda kv: kv[1])[0]
        if sebaran_kategori else "Belum Dianalisis"
    )

    ringkasan = {
        "total_sesi": len(rows),
        "total_sesi_basis": len(basis_sesi),
        "total_pesan": sum(r["jumlah_pesan"] for r in rows),
        "belum_mikro_basis": belum_mikro_basis,
        "sesi_mikro_belum": sesi_mikro_belum,
        "urgensi_tinggi": sebaran_urgensi["Tinggi"],
        "sebaran_kategori": sebaran_kategori,
        "sebaran_urgensi": sebaran_urgensi,
        "kategori_dominan": kategori_dominan,
        "status_agregat": status_agregat,
        "filter_hash": filter_hash,
        "signature_sesi": signature_sesi,
        "filter_teks": _ringkasan_filter_teks(
            filters,
            {
                "q": "Kata Kunci",
                "angkatan": "Angkatan",
                "semester": "Semester",
                "kategori": "Kategori Kendala",
                "urgensi": "Tingkat Urgensi",
            },
        ),
    }

    return rows, agregat, ringkasan


def jalankan_analisis_kolektif(conn, filters):
    """Orkestrator On-Demand Arsitektur 2 Lapis (Lapis 1 Mikro + Lapis 2 Sintesis Makro Admin Prodi)."""
    basis_sesi = _ambil_sesi_berchat(conn, filters)
    if not basis_sesi:
        return {
            "sukses": False,
            "pesan": "Tidak ditemukan percakapan chatbot mahasiswa pada rentang tanggal/angkatan/semester yang dipilih.",
        }

    cursor = conn.cursor(dictionary=True)
    jumlah_mikro_baru = 0
    gagal_mikro = 0

    for sesi in basis_sesi:
        if sesi["status_mikro"] == "terkini":
            continue

        cursor.execute(
            "SELECT pengirim, pesan FROM riwayat_chat WHERE riwayat_konsultasi_id = %s ORDER BY id ASC",
            (sesi["id"],),
        )
        daftar_pesan = cursor.fetchall()
        if not daftar_pesan:
            continue

        hasil_mikro = analisis_sesi_mikro(sesi, daftar_pesan)
        if not hasil_mikro.get("sukses"):
            gagal_mikro += 1
            if gagal_mikro >= 2:
                cursor.close()
                return {
                    "sukses": False,
                    "pesan": hasil_mikro.get("pesan", "Gagal menganalisis sesi percakapan via Gemini API."),
                }
            continue

        cursor.execute("""
            INSERT INTO ringkasan_chat (
                riwayat_konsultasi_id, jumlah_pesan_teranalisis,
                kategori_kendala, tingkat_urgensi, intisari_singkat, model_ai
            ) VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                jumlah_pesan_teranalisis = VALUES(jumlah_pesan_teranalisis),
                kategori_kendala = VALUES(kategori_kendala),
                tingkat_urgensi = VALUES(tingkat_urgensi),
                intisari_singkat = VALUES(intisari_singkat),
                model_ai = VALUES(model_ai)
        """, (
            sesi["id"],
            sesi["jumlah_pesan"],
            hasil_mikro["kategori_kendala"],
            hasil_mikro["tingkat_urgensi"],
            hasil_mikro["intisari_singkat"],
            hasil_mikro["model"],
        ))
        conn.commit()
        jumlah_mikro_baru += 1

    rows, _agregat_lama, ringkasan = ambil_laporan_percakapan(conn, filters)
    if not rows:
        cursor.close()
        return {
            "sukses": True,
            "jumlah_mikro_baru": jumlah_mikro_baru,
            "jumlah_sesi": 0,
            "pesan": (
                f"Klasifikasi {jumlah_mikro_baru} sesi baru selesai, namun tidak ada sesi yang cocok "
                "dengan kombinasi filter Kategori/Urgensi/Kata Kunci saat ini."
            ),
        }

    hasil_makro = analisis_kolektif_makro(rows, ringkasan["filter_teks"], ringkasan)
    if not hasil_makro.get("sukses"):
        cursor.close()
        return {
            "sukses": False,
            "pesan": hasil_makro.get("pesan", "Gagal menyusun sintesis kolektif AI."),
        }

    cursor.execute("""
        INSERT INTO ringkasan_agregat_chat (
            filter_hash, filter_deskripsi, signature_sesi, jumlah_sesi,
            ringkasan_eksekutif, kesimpulan_pola_json, solusi_prodi_json,
            sorotan_prioritas_json, model_ai
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            filter_deskripsi = VALUES(filter_deskripsi),
            signature_sesi = VALUES(signature_sesi),
            jumlah_sesi = VALUES(jumlah_sesi),
            ringkasan_eksekutif = VALUES(ringkasan_eksekutif),
            kesimpulan_pola_json = VALUES(kesimpulan_pola_json),
            solusi_prodi_json = VALUES(solusi_prodi_json),
            sorotan_prioritas_json = VALUES(sorotan_prioritas_json),
            model_ai = VALUES(model_ai)
    """, (
        ringkasan["filter_hash"],
        ringkasan["filter_teks"],
        ringkasan["signature_sesi"],
        len(rows),
        hasil_makro["ringkasan_eksekutif"],
        json.dumps(hasil_makro["kesimpulan_pola"], ensure_ascii=False),
        json.dumps(hasil_makro["solusi_prodi"], ensure_ascii=False),
        json.dumps(hasil_makro["sorotan_prioritas"], ensure_ascii=False),
        hasil_makro["model"],
    ))
    conn.commit()
    cursor.close()

    return {
        "sukses": True,
        "jumlah_mikro_baru": jumlah_mikro_baru,
        "jumlah_sesi": len(rows),
        "model": hasil_makro["model"],
        "pesan": f"Analisis kolektif untuk {len(rows)} sesi percakapan berhasil diperbarui.",
    }


def ambil_transkrip_sesi(conn, riwayat_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.id, r.hasil_keputusan, m.nim, m.nama_lengkap, m.angkatan, m.semester,
               rc.kategori_kendala, rc.tingkat_urgensi, rc.intisari_singkat
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        LEFT JOIN ringkasan_chat rc ON rc.riwayat_konsultasi_id = r.id
        WHERE r.id = %s
    """, (riwayat_id,))
    info = cursor.fetchone()
    if not info:
        cursor.close()
        return None

    cursor.execute("""
        SELECT pengirim, pesan, created_at
        FROM riwayat_chat
        WHERE riwayat_konsultasi_id = %s
        ORDER BY id ASC
    """, (riwayat_id,))
    pesan_list = cursor.fetchall()
    cursor.close()

    return {
        "id": info["id"],
        "nim": info["nim"],
        "nama_lengkap": info["nama_lengkap"],
        "angkatan": info.get("angkatan") or "-",
        "semester": info["semester"],
        "hasil_keputusan": normalkan_istilah_teks(info["hasil_keputusan"]),
        "kategori_kendala": normalkan_istilah_teks(info["kategori_kendala"] or "Belum Dianalisis"),
        "tingkat_urgensi": info["tingkat_urgensi"] or "Belum",
        "intisari_singkat": normalkan_istilah_teks(info["intisari_singkat"] or ""),
        "pesan": [
            {
                "pengirim": p["pengirim"],
                "pesan": p["pesan"],
                "waktu": _format_waktu_id(p["created_at"]),
            }
            for p in pesan_list
        ],
    }


# ==========================================================
# BUILDER EXCEL PROFESIONAL (.XLSX — OPENPYXL)
# ==========================================================
def _buat_workbook_profesional(
    sheet_title,
    judul_laporan,
    filter_teks,
    ringkasan_baris,
    headers,
    data_rows,
    col_widths,
    col_aligns,
    col_formats=None,
    footer_row=None,
    nama_admin="Admin Prodi",
):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    _isi_sheet_tabel(
        ws, judul_laporan, filter_teks, ringkasan_baris,
        headers, data_rows, col_widths, col_aligns,
        col_formats=col_formats, footer_row=footer_row, nama_admin=nama_admin,
    )
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def _isi_sheet_tabel(
    ws,
    judul_laporan,
    filter_teks,
    ringkasan_baris,
    headers,
    data_rows,
    col_widths,
    col_aligns,
    col_formats=None,
    footer_row=None,
    nama_admin="Admin Prodi",
):
    ws.views.sheetView[0].showGridLines = True
    total_cols = len(headers)
    last_col_letter = get_column_letter(total_cols)
    col_formats = col_formats or {}

    fill_inst = PatternFill("solid", fgColor="FFF5F8")
    fill_meta = PatternFill("solid", fgColor="FAF3F7")
    fill_header = PatternFill("solid", fgColor="2E1E2B")
    fill_zebra = PatternFill("solid", fgColor="FFF9FB")
    fill_white = PatternFill("solid", fgColor="FFFFFF")
    fill_footer = PatternFill("solid", fgColor="F4F0FD")

    border_thin = Side(border_style="thin", color="E2CED8")
    border_header = Side(border_style="medium", color="2E1E2B")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)
    header_border = Border(left=border_thin, right=border_thin, top=border_header, bottom=border_header)

    ws.merge_cells(f"A1:{last_col_letter}1")
    c1 = ws["A1"]
    c1.value = "UNIVERSITAS ISLAM NEGERI SUMATERA UTARA MEDAN — PROGRAM STUDI SISTEM INFORMASI"
    c1.font = Font(name="Calibri", size=11, bold=True, color="5E4A5B")
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    c1.fill = fill_inst
    ws.row_dimensions[1].height = 22

    ws.merge_cells(f"A2:{last_col_letter}2")
    c2 = ws["A2"]
    c2.value = judul_laporan.upper()
    c2.font = Font(name="Calibri", size=14, bold=True, color="2E1E2B")
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    c2.fill = fill_inst
    ws.row_dimensions[2].height = 28

    ws.merge_cells(f"A3:{last_col_letter}3")
    c3 = ws["A3"]
    waktu_cetak = _format_waktu_id(datetime.now())
    c3.value = f"Dicetak: {waktu_cetak} WIB  |  Oleh: {nama_admin}  |  Filter: {filter_teks}"
    c3.font = Font(name="Calibri", size=9.5, italic=True, color="5E4A5B")
    c3.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
    c3.fill = fill_meta
    ws.row_dimensions[3].height = 20

    ws.merge_cells(f"A4:{last_col_letter}4")
    c4 = ws["A4"]
    c4.value = ringkasan_baris
    c4.font = Font(name="Calibri", size=10, bold=True, color="9E325D")
    c4.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    c4.fill = fill_meta
    ws.row_dimensions[4].height = 22

    ws.row_dimensions[5].height = 8

    header_row_idx = 6
    ws.row_dimensions[header_row_idx].height = 30
    for col_idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=header_row_idx, column=col_idx, value=title)
        cell.font = Font(name="Calibri", size=10.5, bold=True, color="FFFFFF")
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = header_border

    current_row = header_row_idx + 1
    if not data_rows:
        ws.merge_cells(f"A{current_row}:{last_col_letter}{current_row}")
        empty_cell = ws.cell(row=current_row, column=1, value="Tidak ada data yang cocok dengan filter pencarian.")
        empty_cell.font = Font(name="Calibri", size=10, italic=True, color="8E778A")
        empty_cell.alignment = Alignment(horizontal="center", vertical="center")
        empty_cell.border = cell_border
        ws.row_dimensions[current_row].height = 26
        current_row += 1
    else:
        for r_idx, row_vals in enumerate(data_rows):
            row_fill = fill_zebra if r_idx % 2 == 1 else fill_white
            max_lines = 1

            for col_idx, val in enumerate(row_vals, start=1):
                cell = ws.cell(row=current_row, column=col_idx, value=val)
                cell.font = Font(name="Calibri", size=10, color="2E1E2B")
                cell.fill = row_fill
                cell.border = cell_border
                cell.alignment = Alignment(horizontal=col_aligns[col_idx - 1], vertical="center", wrap_text=True)

                if col_idx in col_formats:
                    cell.number_format = col_formats[col_idx]

                if isinstance(val, str) and val:
                    w = max(8, col_widths[col_idx - 1] - 2)
                    lines = sum(max(1, math.ceil(len(part) / w)) for part in val.split("\n"))
                    if lines > max_lines:
                        max_lines = lines

            ws.row_dimensions[current_row].height = max(22, min(110, max_lines * 15 + 8))
            current_row += 1

    if footer_row and data_rows:
        ws.row_dimensions[current_row].height = 26
        for col_idx, val in enumerate(footer_row, start=1):
            cell = ws.cell(row=current_row, column=col_idx, value=val)
            cell.font = Font(name="Calibri", size=10, bold=True, color="2E1E2B")
            cell.fill = fill_footer
            cell.border = header_border
            cell.alignment = Alignment(horizontal=col_aligns[col_idx - 1], vertical="center", wrap_text=True)
            if col_idx in col_formats and isinstance(val, (int, float)):
                cell.number_format = col_formats[col_idx]

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws.freeze_panes = f"A{header_row_idx + 1}"
    if data_rows:
        ws.auto_filter.ref = f"A{header_row_idx}:{last_col_letter}{header_row_idx + len(data_rows)}"

    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _buat_excel_percakapan_2_sheet(rows, agregat, ringkasan, nama_admin="Admin Prodi"):
    """Excel 2 Sheet: Sheet 1 Analisis Kolektif Admin Prodi + Sheet 2 Tabel Rincian Sesi Chat."""
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Analisis Kolektif Prodi"
    ws1.views.sheetView[0].showGridLines = True

    fill_inst = PatternFill("solid", fgColor="FFF5F8")
    fill_meta = PatternFill("solid", fgColor="FAF3F7")
    fill_sec = PatternFill("solid", fgColor="2E1E2B")
    fill_sec_prodi = PatternFill("solid", fgColor="9E325D")
    fill_soft = PatternFill("solid", fgColor="FFF9FB")
    fill_white = PatternFill("solid", fgColor="FFFFFF")

    border_thin = Side(border_style="thin", color="E2CED8")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    col_w1 = [8, 32, 32, 32, 32]
    for i, w in enumerate(col_w1, start=1):
        ws1.column_dimensions[get_column_letter(i)].width = w
    total_chars = sum(col_w1) - 8

    ws1.merge_cells("A1:E1")
    ws1["A1"] = "UNIVERSITAS ISLAM NEGERI SUMATERA UTARA MEDAN — PROGRAM STUDI SISTEM INFORMASI"
    ws1["A1"].font = Font(name="Calibri", size=11, bold=True, color="5E4A5B")
    ws1["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws1["A1"].fill = fill_inst
    ws1.row_dimensions[1].height = 22

    ws1.merge_cells("A2:E2")
    ws1["A2"] = "LAPORAN ANALISIS KOLEKTIF PERCAKAPAN CHATBOT MAHASISWA (ADMIN PRODI)"
    ws1["A2"].font = Font(name="Calibri", size=14, bold=True, color="2E1E2B")
    ws1["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws1["A2"].fill = fill_inst
    ws1.row_dimensions[2].height = 28

    ws1.merge_cells("A3:E3")
    ws1["A3"] = (
        f"Dicetak: {_format_waktu_id(datetime.now())} WIB  |  Admin: {nama_admin}  |  "
        f"Filter: {ringkasan['filter_teks']}"
    )
    ws1["A3"].font = Font(name="Calibri", size=9.5, italic=True, color="5E4A5B")
    ws1["A3"].alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
    ws1["A3"].fill = fill_meta
    ws1.row_dimensions[3].height = 20

    ws1.merge_cells("A4:E4")
    ws1["A4"] = (
        f"Total Sesi Terfilter: {ringkasan['total_sesi']} sesi ({ringkasan['total_pesan']} pesan)  |  "
        f"Urgensi Tinggi: {ringkasan['urgensi_tinggi']} sesi  |  "
        f"Kendala Dominan: {ringkasan['kategori_dominan']}"
    )
    ws1["A4"].font = Font(name="Calibri", size=10, bold=True, color="9E325D")
    ws1["A4"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws1["A4"].fill = fill_meta
    ws1.row_dimensions[4].height = 22

    cur = 6

    def _tambah_blok_judul(judul, fill_bg=fill_sec):
        nonlocal cur
        ws1.merge_cells(f"A{cur}:E{cur}")
        c = ws1[f"A{cur}"]
        c.value = judul
        c.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        c.fill = fill_bg
        c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws1.row_dimensions[cur].height = 26
        cur += 1

    def _tambah_baris_paragraf(teks):
        nonlocal cur
        ws1.merge_cells(f"A{cur}:E{cur}")
        c = ws1[f"A{cur}"]
        c.value = teks
        c.font = Font(name="Calibri", size=10.5, color="2E1E2B")
        c.fill = fill_white
        c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True, indent=1)
        for col_i in range(1, 6):
            ws1.cell(row=cur, column=col_i).border = cell_border
        lines = sum(max(1, math.ceil(len(p) / max(40, total_chars))) for p in teks.split("\n"))
        ws1.row_dimensions[cur].height = max(28, min(220, lines * 16 + 14))
        cur += 1

    def _tambah_daftar_poin(items):
        nonlocal cur
        for idx, teks in enumerate(items, start=1):
            bg = fill_soft if idx % 2 == 0 else fill_white
            c_no = ws1.cell(row=cur, column=1, value=idx)
            c_no.font = Font(name="Calibri", size=10, bold=True, color="9E325D")
            c_no.alignment = Alignment(horizontal="center", vertical="center")
            c_no.fill = bg
            c_no.border = cell_border

            ws1.merge_cells(f"B{cur}:E{cur}")
            c_txt = ws1.cell(row=cur, column=2, value=teks)
            c_txt.font = Font(name="Calibri", size=10, color="2E1E2B")
            c_txt.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            for col_i in range(2, 6):
                cell_m = ws1.cell(row=cur, column=col_i)
                cell_m.fill = bg
                cell_m.border = cell_border

            lines = sum(max(1, math.ceil(len(p) / max(36, total_chars - 10))) for p in str(teks).split("\n"))
            ws1.row_dimensions[cur].height = max(24, min(120, lines * 16 + 10))
            cur += 1

    if agregat:
        _tambah_blok_judul("1. RINGKASAN EKSEKUTIF PERCAKAPAN MAHASISWA")
        _tambah_baris_paragraf(agregat["ringkasan_eksekutif"])
        cur += 1

        _tambah_blok_judul("2. KESIMPULAN & POLA KENDALA UTAMA")
        _tambah_daftar_poin(agregat["kesimpulan_pola"])
        cur += 1

        _tambah_blok_judul("3. REKOMENDASI SOLUSI & KEBIJAKAN ADMIN PRODI", fill_bg=fill_sec_prodi)
        _tambah_daftar_poin(agregat["solusi_prodi"])
        cur += 1

        _tambah_blok_judul("4. SOROTAN KASUS PRIORITAS")
        _tambah_daftar_poin(agregat["sorotan_prioritas"])
    else:
        _tambah_blok_judul("STATUS ANALISIS KOLEKTIF AI")
        _tambah_baris_paragraf(
            "Analisis kolektif AI untuk kombinasi filter ini belum dijalankan. "
            "Silakan klik tombol 'Analisis Kolektif AI' pada halaman Laporan 03 di Panel Admin, "
            "kemudian ekspor ulang. Daftar sesi percakapan pendukung tetap tersedia pada Sheet 2."
        )

    ws1.page_setup.orientation = ws1.ORIENTATION_LANDSCAPE
    ws1.page_setup.paperSize = ws1.PAPERSIZE_A4
    ws1.sheet_properties.pageSetUpPr.fitToPage = True
    ws1.page_setup.fitToWidth = 1
    ws1.page_setup.fitToHeight = 0

    ws2 = wb.create_sheet(title="Rincian Sesi Chat")
    headers2 = [
        "No", "Chat Terakhir", "NIM", "Nama Mahasiswa", "Angk", "Smt", "IPK",
        "Jml Pesan", "Kategori Kendala", "Urgensi", "Keputusan Sistem Pakar", "Intisari Percakapan",
    ]
    data_rows2 = []
    for idx, r in enumerate(rows, start=1):
        data_rows2.append([
            idx,
            _format_waktu_id(r["waktu_chat_terakhir"]),
            r["nim"],
            r["nama_lengkap"],
            r["angkatan"],
            r["semester"],
            r["ipk"],
            r["jumlah_pesan"],
            r["kategori_kendala"],
            r["tingkat_urgensi"],
            r["hasil_keputusan"],
            r["intisari_singkat"] or "(Belum dianalisis)",
        ])

    _isi_sheet_tabel(
        ws2,
        judul_laporan="Lampiran Rincian Sesi Percakapan Chatbot Mahasiswa",
        filter_teks=ringkasan["filter_teks"],
        ringkasan_baris=f"Total Sesi Pendukung: {ringkasan['total_sesi']} sesi  |  Total Pesan: {ringkasan['total_pesan']} pesan",
        headers=headers2,
        data_rows=data_rows2,
        col_widths=[6, 17, 15, 24, 10, 6, 8, 11, 28, 11, 32, 44],
        col_aligns=["center", "center", "center", "left", "center", "center", "center", "center", "left", "center", "left", "left"],
        col_formats={7: "0.00"},
        nama_admin=nama_admin,
    )

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


# ==========================================================
# BUILDER PDF PROFESIONAL (A4 LANDSCAPE — REPORTLAB)
# ==========================================================
class _NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count):
        self.saveState()
        page_w = self._pagesize[0]
        self.setStrokeColor(colors.HexColor("#E2CED8"))
        self.setLineWidth(0.7)
        self.line(14 * mm, 13 * mm, page_w - 14 * mm, 13 * mm)
        self.setFont("Helvetica", 7.8)
        self.setFillColor(colors.HexColor("#7A6576"))
        self.drawString(14 * mm, 8.5 * mm, "SIPEMINATAN — Laporan Resmi Prodi Sistem Informasi, Fakultas Sains & Teknologi UINSU")
        self.drawRightString(page_w - 14 * mm, 8.5 * mm, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


def _buat_kop_dan_kpi_pdf(judul_laporan, filter_teks, kpi_items, total_width_pt, nama_admin):
    styles = getSampleStyleSheet()
    st_inst = ParagraphStyle(
        "Inst", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=8.5, leading=11, textColor=colors.HexColor("#9E325D"),
    )
    st_title = ParagraphStyle(
        "TitleDoc", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=14, leading=18, textColor=colors.HexColor("#2E1E2B"),
    )
    st_meta = ParagraphStyle(
        "Meta", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8, leading=11, textColor=colors.HexColor("#5E4A5B"),
    )
    st_cell_left = ParagraphStyle(
        "KpiL", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.8, leading=10.2, textColor=colors.HexColor("#2E1E2B"), alignment=TA_LEFT,
    )

    elements = []
    waktu_cetak = _format_waktu_id(datetime.now())
    kop_table = Table(
        [
            [Paragraph("UNIVERSITAS ISLAM NEGERI SUMATERA UTARA MEDAN &middot; FAKULTAS SAINS DAN TEKNOLOGI", st_inst)],
            [Paragraph(xml_escape(judul_laporan), st_title)],
            [Paragraph(
                f"<b>Dicetak:</b> {xml_escape(waktu_cetak)} WIB &nbsp;|&nbsp; "
                f"<b>Pengelola:</b> {xml_escape(nama_admin)} &nbsp;|&nbsp; "
                f"<b>Filter Aktif:</b> {xml_escape(filter_teks)}",
                st_meta,
            )],
        ],
        colWidths=[total_width_pt],
    )
    kop_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF9FB")),
        ("LINEABOVE", (0, 0), (-1, 0), 2.5, colors.HexColor("#D95B8A")),
        ("LINEBELOW", (0, -1), (-1, -1), 1.0, colors.HexColor("#E2CED8")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("TOPPADDING", (0, 1), (-1, 1), 2),
        ("TOPPADDING", (0, 2), (-1, 2), 3),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
    ]))
    elements.append(kop_table)
    elements.append(Spacer(1, 4 * mm))

    if kpi_items:
        kpi_col_w = total_width_pt / len(kpi_items)
        kpi_cells = []
        for label, val in kpi_items:
            kpi_cells.append(Paragraph(
                f"<font size='7' color='#7A6576'><b>{xml_escape(label.upper())}</b></font><br/>"
                f"<font size='10.5' color='#2E1E2B'><b>{xml_escape(str(val))}</b></font>",
                st_cell_left,
            ))
        kpi_tbl = Table([kpi_cells], colWidths=[kpi_col_w] * len(kpi_items))
        kpi_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAF3F7")),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#E2CED8")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2CED8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(kpi_tbl)
        elements.append(Spacer(1, 4 * mm))

    return elements


def _buat_blok_ttd_pdf(total_width_pt, nama_admin):
    styles = getSampleStyleSheet()
    st_meta = ParagraphStyle(
        "TtdM", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8, leading=11, textColor=colors.HexColor("#5E4A5B"),
    )
    st_bold = ParagraphStyle(
        "TtdB", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=8.5, leading=11, textColor=colors.HexColor("#2E1E2B"),
    )
    tgl_hari_ini = _format_tanggal_id(datetime.now())
    ttd_table = Table(
        [
            ["", Paragraph(f"Medan, {xml_escape(tgl_hari_ini)}<br/>Pengelola Sistem / Admin Prodi Sistem Informasi,", st_meta)],
            ["", Spacer(1, 12 * mm)],
            ["", Paragraph(xml_escape(nama_admin), st_bold)],
        ],
        colWidths=[total_width_pt - 75 * mm, 75 * mm],
    )
    ttd_table.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    return ttd_table


def _buat_tabel_pdf(headers, data_rows, col_widths_mm, col_aligns, footer_row=None):
    styles = getSampleStyleSheet()
    st_th = ParagraphStyle(
        "TH", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.5, leading=9.5, textColor=colors.white, alignment=TA_CENTER,
    )
    st_l = ParagraphStyle(
        "CL", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.4, leading=9.8, textColor=colors.HexColor("#2E1E2B"), alignment=TA_LEFT,
    )
    st_c = ParagraphStyle(
        "CC", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.4, leading=9.8, textColor=colors.HexColor("#2E1E2B"), alignment=TA_CENTER,
    )
    st_r = ParagraphStyle(
        "CR", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.4, leading=9.8, textColor=colors.HexColor("#2E1E2B"), alignment=TA_RIGHT,
    )
    st_b = ParagraphStyle(
        "CB", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.6, leading=10.0, textColor=colors.HexColor("#2E1E2B"), alignment=TA_CENTER,
    )
    align_map = {"left": st_l, "center": st_c, "right": st_r}

    table_data = [[Paragraph(xml_escape(h), st_th) for h in headers]]
    if not data_rows:
        empty_row = [Paragraph("Tidak ada data yang cocok dengan filter pencarian.", st_c)] + [""] * (len(headers) - 1)
        table_data.append(empty_row)
    else:
        for row_vals in data_rows:
            table_data.append([
                Paragraph(xml_escape(str(val)), align_map.get(col_aligns[idx], st_l))
                for idx, val in enumerate(row_vals)
            ])

    if footer_row and data_rows:
        baris_f = []
        for idx, val in enumerate(footer_row):
            st_f = ParagraphStyle(
                f"F{idx}", parent=st_b,
                alignment=TA_LEFT if col_aligns[idx] == "left" else (TA_RIGHT if col_aligns[idx] == "right" else TA_CENTER),
            )
            baris_f.append(Paragraph(xml_escape(str(val)), st_f))
        table_data.append(baris_f)

    main_table = Table(table_data, colWidths=[w * mm for w in col_widths_mm], repeatRows=1)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2E1E2B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
        ("TOPPADDING", (0, 1), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#2E1E2B")),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, colors.HexColor("#D95B8A")),
        ("INNERGRID", (0, 1), (-1, -1), 0.4, colors.HexColor("#E8D5E0")),
    ]

    if not data_rows:
        cmds.append(("SPAN", (0, 1), (-1, 1)))
        cmds.append(("TOPPADDING", (0, 1), (-1, 1), 14))
        cmds.append(("BOTTOMPADDING", (0, 1), (-1, 1), 14))
    else:
        for i in range(1, len(data_rows) + 1):
            cmds.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#FFF9FB") if i % 2 == 0 else colors.white))

    if footer_row and data_rows:
        last_idx = len(table_data) - 1
        cmds.append(("BACKGROUND", (0, last_idx), (-1, last_idx), colors.HexColor("#F4F0FD")))
        cmds.append(("LINEABOVE", (0, last_idx), (-1, last_idx), 1.0, colors.HexColor("#2E1E2B")))

    main_table.setStyle(TableStyle(cmds))
    return main_table


def _buat_pdf_profesional(
    judul_laporan,
    filter_teks,
    kpi_items,
    headers,
    data_rows,
    col_widths_mm,
    col_aligns,
    footer_row=None,
    nama_admin="Admin Prodi",
):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=judul_laporan,
        author="SIPEMINATAN Prodi Sistem Informasi",
    )
    total_width_pt = sum(w * mm for w in col_widths_mm)
    elements = _buat_kop_dan_kpi_pdf(judul_laporan, filter_teks, kpi_items, total_width_pt, nama_admin)
    elements.append(_buat_tabel_pdf(headers, data_rows, col_widths_mm, col_aligns, footer_row=footer_row))
    elements.append(Spacer(1, 7 * mm))
    elements.append(_buat_blok_ttd_pdf(total_width_pt, nama_admin))
    doc.build(elements, canvasmaker=_NumberedCanvas)
    buf.seek(0)
    return buf


def _buat_pdf_percakapan_2_bagian(rows, agregat, ringkasan, nama_admin="Admin Prodi"):
    """PDF 2 Bagian: Bagian A Lembar Analisis Eksekutif Prodi + Bagian B Lampiran Tabel Sesi."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title="Laporan Analisis Kolektif Percakapan Chatbot",
        author="SIPEMINATAN Prodi Sistem Informasi",
    )
    total_width_pt = 269 * mm
    styles = getSampleStyleSheet()

    st_sec_hdr = ParagraphStyle(
        "SecHdr", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=9.2, leading=12, textColor=colors.white,
    )
    st_body = ParagraphStyle(
        "BodyP", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.6, leading=12.8, textColor=colors.HexColor("#2E1E2B"),
    )
    st_sub = ParagraphStyle(
        "SubH", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=10.5, leading=14, textColor=colors.HexColor("#2E1E2B"),
    )

    elements = _buat_kop_dan_kpi_pdf(
        judul_laporan="Laporan Analisis Kolektif Percakapan Chatbot Mahasiswa (Admin Prodi)",
        filter_teks=ringkasan["filter_teks"],
        kpi_items=[
            ("Sesi Terfilter", f"{ringkasan['total_sesi']} sesi ({ringkasan['total_pesan']} pesan)"),
            ("Urgensi Tinggi", f"{ringkasan['urgensi_tinggi']} sesi"),
            ("Kendala Dominan", ringkasan["kategori_dominan"][:30]),
            ("Status Analisis AI", ringkasan["status_agregat"].replace("_", " ").title()),
        ],
        total_width_pt=total_width_pt,
        nama_admin=nama_admin,
    )

    def _tambah_kartu_pdf(judul_kartu, isi_html, header_hex="#2E1E2B", bg_hex="#FFFFFF"):
        tbl = Table(
            [
                [Paragraph(xml_escape(judul_kartu), st_sec_hdr)],
                [Paragraph(isi_html, st_body)],
            ],
            colWidths=[total_width_pt],
        )
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_hex)),
            ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor(bg_hex)),
            ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#D8C2CE")),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, 0), 6),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
            ("TOPPADDING", (0, 1), (-1, 1), 7),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 7),
        ]))
        elements.append(tbl)
        elements.append(Spacer(1, 3.5 * mm))

    if agregat:
        paragraf_html = "<br/><br/>".join(
            xml_escape(p.strip()) for p in agregat["ringkasan_eksekutif"].split("\n") if p.strip()
        )
        _tambah_kartu_pdf("1. RINGKASAN EKSEKUTIF PERCAKAPAN MAHASISWA", paragraf_html)

        pola_html = "<br/>".join(
            f"<b>{i}.</b> {xml_escape(str(item))}" for i, item in enumerate(agregat["kesimpulan_pola"], start=1)
        )
        _tambah_kartu_pdf("2. KESIMPULAN & POLA KENDALA UTAMA", pola_html, header_hex="#4A3346")

        solusi_html = "<br/>".join(
            f"<b>{i}.</b> {xml_escape(str(item))}" for i, item in enumerate(agregat["solusi_prodi"], start=1)
        )
        _tambah_kartu_pdf(
            "3. REKOMENDASI SOLUSI & KEBIJAKAN ADMIN PRODI",
            solusi_html,
            header_hex="#9E325D",
            bg_hex="#FFF9FB",
        )

        sorotan_html = "<br/>".join(
            f"&bull; {xml_escape(str(item))}" for item in agregat["sorotan_prioritas"]
        )
        _tambah_kartu_pdf("4. SOROTAN KASUS PRIORITAS", sorotan_html, header_hex="#6145A8")
    else:
        _tambah_kartu_pdf(
            "STATUS ANALISIS KOLEKTIF AI",
            "Analisis kolektif AI untuk kombinasi filter ini belum dijalankan. "
            "Silakan klik tombol <b>Analisis Kolektif AI</b> pada halaman Laporan 03 di Panel Admin lalu cetak ulang.",
            header_hex="#9E325D",
            bg_hex="#FFF9FB",
        )

    elements.append(PageBreak())
    elements.append(Paragraph("LAMPIRAN: DAFTAR SESI PERCAKAPAN PENDUKUNG", st_sub))
    elements.append(Spacer(1, 3 * mm))

    headers_lamp = [
        "No", "Chat Terakhir", "NIM", "Nama Mahasiswa", "Angk", "Smt", "Pesan",
        "Kategori Kendala", "Urgensi", "Keputusan Sistem Pakar", "Intisari Singkat",
    ]
    data_lamp = []
    for idx, r in enumerate(rows, start=1):
        data_lamp.append([
            idx,
            _format_waktu_id(r["waktu_chat_terakhir"]),
            r["nim"],
            r["nama_lengkap"],
            r["angkatan"],
            r["semester"],
            r["jumlah_pesan"],
            r["kategori_kendala"],
            r["tingkat_urgensi"],
            r["hasil_keputusan"],
            r["intisari_singkat"] or "(Belum dianalisis)",
        ])

    elements.append(_buat_tabel_pdf(
        headers=headers_lamp,
        data_rows=data_lamp,
        col_widths_mm=[8, 22, 21, 34, 11, 9, 11, 38, 16, 49, 50],
        col_aligns=["center", "center", "center", "left", "center", "center", "center", "left", "center", "left", "left"],
    ))
    elements.append(Spacer(1, 7 * mm))
    elements.append(_buat_blok_ttd_pdf(total_width_pt, nama_admin))

    doc.build(elements, canvasmaker=_NumberedCanvas)
    buf.seek(0)
    return buf


# ==========================================================
# GENERATOR EKSPOR UNIFIED ADMIN PRODI (01, 02, 03)
# ==========================================================
def ekspor_laporan(conn, jenis, fmt, filters, nama_admin="Admin Prodi"):
    stamp = datetime.now().strftime("%Y%m%d_%H%M")

    if jenis == "konsultasi":
        rows, ring = ambil_laporan_konsultasi(conn, filters)
        judul = "Laporan Rekapitulasi Konsultasi Peminatan Skripsi"
        headers = [
            "No", "Waktu", "NIM", "Nama Mahasiswa", "Angk", "Smt", "IPK",
            "Data", "AI", "Web", "IMK", "Sumber", "Aturan", "Hasil Keputusan", "Status",
        ]
        excel_rows = []
        pdf_rows = []
        for idx, r in enumerate(rows, start=1):
            f = r["fakta"]
            waktu_str = _format_waktu_id(r["created_at"])
            excel_rows.append([
                idx, waktu_str, r["nim"], r["nama_lengkap"], r["angkatan"], r["semester"],
                round(float(f.get("ipk", 0)), 2),
                round(float(f.get("rata_data", 0)), 2),
                round(float(f.get("rata_algoritma_ai", 0)), 2),
                round(float(f.get("rata_rpl_cloud", 0)), 2),
                round(float(f.get("nilai_imk", 0)), 2),
                r["sumber_label"], r["aturan_teks"], r["hasil_keputusan"], r["status_label"],
            ])
            pdf_rows.append([
                idx, waktu_str, r["nim"], r["nama_lengkap"], r["angkatan"], r["semester"],
                f"{float(f.get('ipk', 0)):.2f}",
                f"{float(f.get('rata_data', 0)):.2f}",
                f"{float(f.get('rata_algoritma_ai', 0)):.2f}",
                f"{float(f.get('rata_rpl_cloud', 0)):.2f}",
                f"{float(f.get('nilai_imk', 0)):.2f}",
                r["sumber_label"], r["aturan_teks"], r["hasil_keputusan"], r["status_label"],
            ])

        aligns = [
            "center", "center", "center", "left", "center", "center", "center",
            "center", "center", "center", "center", "center", "center", "left", "left",
        ]

        if fmt == "excel":
            buf = _buat_workbook_profesional(
                sheet_title="Rekap Konsultasi",
                judul_laporan=judul,
                filter_teks=ring["filter_teks"],
                ringkasan_baris=(
                    f"Total Sesi: {ring['total']}  |  Rata-rata IPK: {ring['rata_ipk']:.2f}  |  "
                    f"Rekomendasi Tunggal: {ring['rekomendasi_tunggal']}  |  Perlu Bimbingan PA: {ring['perlu_pa']}  |  "
                    f"Dari Transkrip PDF SIA: {ring['dari_pdf']}"
                ),
                headers=headers,
                data_rows=excel_rows,
                col_widths=[6, 17, 15, 25, 10, 6, 8, 8, 8, 8, 8, 16, 13, 34, 24],
                col_aligns=aligns,
                col_formats={7: "0.00", 8: "0.00", 9: "0.00", 10: "0.00", 11: "0.00"},
                nama_admin=nama_admin,
            )
            return buf, f"Laporan_Rekap_Konsultasi_{stamp}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

        buf = _buat_pdf_profesional(
            judul_laporan=judul,
            filter_teks=ring["filter_teks"],
            kpi_items=[
                ("Total Sesi", f"{ring['total']} sesi"),
                ("Rata-rata IPK", f"{ring['rata_ipk']:.2f}"),
                ("Rekomendasi Tunggal", f"{ring['rekomendasi_tunggal']} sesi"),
                ("Butuh Dosen PA", f"{ring['perlu_pa']} sesi"),
            ],
            headers=headers,
            data_rows=pdf_rows,
            col_widths_mm=[7, 21, 20, 34, 11, 8, 10, 10, 10, 10, 10, 15, 16, 50, 37],
            col_aligns=aligns,
            nama_admin=nama_admin,
        )
        return buf, f"Laporan_Rekap_Konsultasi_{stamp}.pdf", "application/pdf"

    if jenis == "percakapan":
        rows, agregat, ring = ambil_laporan_percakapan(conn, filters)
        if fmt == "excel":
            buf = _buat_excel_percakapan_2_sheet(rows, agregat, ring, nama_admin=nama_admin)
            return buf, f"Laporan_Analisis_Percakapan_AI_{stamp}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

        buf = _buat_pdf_percakapan_2_bagian(rows, agregat, ring, nama_admin=nama_admin)
        return buf, f"Laporan_Analisis_Percakapan_AI_{stamp}.pdf", "application/pdf"

    # Default: jenis == "bimbingan" (Laporan 02 Admin Prodi + Kolom Dosen PA & Status PA)
    rows, ring = ambil_laporan_bimbingan(conn, filters)
    judul = "Laporan Prioritas Bimbingan Dosen PA & Tindak Lanjut"
    headers = [
        "No", "Waktu", "NIM", "Nama Mahasiswa", "Angk", "Smt", "IPK",
        "Dosen PA", "Status PA", "Kategori Tindak Lanjut", "Kandidat / Kondisi", "Rekomendasi Tindakan PA",
    ]
    excel_rows = []
    pdf_rows = []
    for idx, r in enumerate(rows, start=1):
        waktu_str = _format_waktu_id(r["created_at"])
        status_pa_txt = r["status_pa_label"]
        if r["status_pa_kode"] == "disetujui" and r["peminatan_disetujui"]:
            status_pa_txt += f" ({r['peminatan_disetujui']})"

        excel_rows.append([
            idx, waktu_str, r["nim"], r["nama_lengkap"], r["angkatan"], r["semester"],
            round(r["ipk"], 2), r["nama_dosen_pa"], status_pa_txt,
            r["kategori_label"], r["detail_tindak"], r["saran_pa"],
        ])
        pdf_rows.append([
            idx, waktu_str, r["nim"], r["nama_lengkap"], r["angkatan"], r["semester"],
            f"{r['ipk']:.2f}", r["nama_dosen_pa"], r["status_pa_singkat"],
            r["kategori_label"], r["detail_tindak"], r["saran_pa"],
        ])

    aligns = [
        "center", "center", "center", "left", "center", "center", "center",
        "left", "center", "left", "left", "left",
    ]

    if fmt == "excel":
        buf = _buat_workbook_profesional(
            sheet_title="Prioritas Bimbingan PA",
            judul_laporan=judul,
            filter_teks=ring["filter_teks"],
            ringkasan_baris=(
                f"Total Kasus PA: {ring['total']}  |  Urgensi Tinggi: {ring['urgensi_tinggi']}  |  "
                f"Selesai Disetujui PA: {ring['sudah_disetujui_pa']}  |  "
                f"Prioritas IPK (P6): {ring['kasus_ipk']}  |  Multi-Peminatan (P5): {ring['kasus_konflik']}"
            ),
            headers=headers,
            data_rows=excel_rows,
            col_widths=[6, 17, 15, 24, 9, 6, 8, 24, 22, 28, 34, 42],
            col_aligns=aligns,
            col_formats={7: "0.00"},
            nama_admin=nama_admin,
        )
        return buf, f"Laporan_Prioritas_Bimbingan_PA_{stamp}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    buf = _buat_pdf_profesional(
        judul_laporan=judul,
        filter_teks=ring["filter_teks"],
        kpi_items=[
            ("Total Kasus PA", f"{ring['total']} kasus"),
            ("Urgensi Tinggi", f"{ring['urgensi_tinggi']} kasus"),
            ("Sudah Disetujui PA", f"{ring['sudah_disetujui_pa']} kasus"),
            ("P6 IPK / P5 Konflik", f"{ring['kasus_ipk']} / {ring['kasus_konflik']}"),
        ],
        headers=headers,
        data_rows=pdf_rows,
        col_widths_mm=[7, 19, 19, 28, 10, 8, 10, 27, 22, 31, 40, 48],
        col_aligns=aligns,
        nama_admin=nama_admin,
    )
    return buf, f"Laporan_Prioritas_Bimbingan_PA_{stamp}.pdf", "application/pdf"


# ==========================================================
# EKSPOR REKAP & BUKTI BIMBINGAN KHUSUS PORTAL DOSEN PA
# ==========================================================
def ekspor_laporan_pa(conn, dosen_pa_id, fmt, filters):
    """Menghasilkan bukti/rekap bimbingan PDF (A4 Landscape + TTD NIDN) atau Excel khusus 1 Dosen PA."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    pa = ambil_profil_pa(conn, dosen_pa_id) or {"nama_lengkap": "Dosen PA", "nidn": None}
    nama_pa = pa["nama_lengkap"]
    nidn_pa = pa.get("nidn") or ""

    rows, ring, _ = ambil_laporan_bimbingan_pa(conn, dosen_pa_id, filters)
    judul = f"Rekap & Bukti Bimbingan Peminatan Skripsi — {nama_pa}"

    if fmt == "excel":
        headers = [
            "No", "NIM", "Nama Mahasiswa", "Angk", "Smt", "IPK",
            "Hasil Sistem Pakar", "Status Bimbingan PA", "Peminatan Final PA", "Feedback & Catatan PA",
        ]
        excel_rows = []
        for idx, r in enumerate(rows, start=1):
            peminatan_final = (
                r["peminatan_disetujui"]
                if r["punya_sesi"] and r["peminatan_disetujui"]
                else ("Belum Ditetapkan" if r["punya_sesi"] else "-")
            )
            excel_rows.append([
                idx,
                r["nim"],
                r["nama_lengkap"],
                r["angkatan"],
                r["semester"],
                round(float(r["ipk"]), 2) if r["ipk"] is not None else "-",
                r["hasil_keputusan"],
                r["status_label"],
                peminatan_final,
                r["feedback_pa"] or "-",
            ])

        buf = _buat_workbook_profesional(
            sheet_title="Rekap Bimbingan PA",
            judul_laporan=judul,
            filter_teks=ring["filter_teks"],
            ringkasan_baris=(
                f"Total Bimbingan: {ring['total']} mhs  |  Disetujui Final: {ring['disetujui']}  |  "
                f"Dijadwalkan / Perbaikan: {ring['dalam_proses']}  |  Menunggu Review: {ring['menunggu']}  |  "
                f"Belum Konsultasi: {ring['belum_konsultasi']}"
            ),
            headers=headers,
            data_rows=excel_rows,
            col_widths=[6, 15, 25, 9, 6, 8, 32, 22, 32, 44],
            col_aligns=["center", "center", "left", "center", "center", "center", "left", "center", "left", "left"],
            col_formats={6: "0.00"},
            nama_admin=f"{nama_pa} (NIDN: {nidn_pa})" if nidn_pa else nama_pa,
        )
        return buf, f"Rekap_Bimbingan_PA_{stamp}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=judul,
        author="SIPEMINATAN Prodi Sistem Informasi",
    )
    total_width_pt = 269 * mm
    elements = _buat_kop_dan_kpi_pdf(
        judul_laporan=judul,
        filter_teks=ring["filter_teks"],
        kpi_items=[
            ("Total Bimbingan", f"{ring['total']} mahasiswa"),
            ("Disetujui / Final", f"{ring['disetujui']} mahasiswa"),
            ("Menunggu / Proses", f"{ring['menunggu'] + ring['dalam_proses']} mahasiswa"),
            ("Belum Konsultasi", f"{ring['belum_konsultasi']} mahasiswa"),
        ],
        total_width_pt=total_width_pt,
        nama_admin=f"{nama_pa} (NIDN: {nidn_pa})" if nidn_pa else nama_pa,
    )

    headers_pdf = [
        "No", "NIM", "Nama Mahasiswa", "Angk", "Smt", "IPK",
        "Hasil Sistem Pakar", "Status & Peminatan Final PA", "Feedback & Catatan Bimbingan PA",
    ]
    pdf_rows = []
    for idx, r in enumerate(rows, start=1):
        status_gabung = r["status_label"]
        if r["punya_sesi"] and r["peminatan_disetujui"]:
            status_gabung += f" — {r['peminatan_disetujui']}"
        pdf_rows.append([
            idx,
            r["nim"],
            r["nama_lengkap"],
            r["angkatan"],
            r["semester"],
            f"{r['ipk']:.2f}" if r["ipk"] is not None else "-",
            r["hasil_keputusan"],
            status_gabung,
            r["feedback_pa"] or "-",
        ])

    elements.append(_buat_tabel_pdf(
        headers=headers_pdf,
        data_rows=pdf_rows,
        col_widths_mm=[8, 22, 34, 11, 9, 11, 46, 52, 76],
        col_aligns=["center", "center", "left", "center", "center", "center", "left", "left", "left"],
    ))
    elements.append(Spacer(1, 7 * mm))

    styles = getSampleStyleSheet()
    st_meta = ParagraphStyle("PaTtdM", parent=styles["Normal"], fontName="Helvetica", fontSize=8, leading=11, textColor=colors.HexColor("#5E4A5B"))
    st_bold = ParagraphStyle("PaTtdB", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=colors.HexColor("#2E1E2B"))
    nidn_baris = f"<br/><font size='7.5' color='#5E4A5B'>NIDN/NIP: {xml_escape(nidn_pa)}</font>" if nidn_pa else ""
    ttd_pa = Table(
        [
            ["", Paragraph(f"Medan, {xml_escape(_format_tanggal_id(datetime.now()))}<br/>Dosen Pembimbing Akademik,", st_meta)],
            ["", Spacer(1, 13 * mm)],
            ["", Paragraph(f"{xml_escape(nama_pa)}{nidn_baris}", st_bold)],
        ],
        colWidths=[total_width_pt - 80 * mm, 80 * mm],
    )
    ttd_pa.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    elements.append(ttd_pa)

    doc.build(elements, canvasmaker=_NumberedCanvas)
    buf.seek(0)
    return buf, f"Rekap_Bimbingan_PA_{stamp}.pdf", "application/pdf"