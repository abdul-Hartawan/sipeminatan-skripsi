import re
from urllib.parse import quote

from core.advisori import bangun_advisori_transisi
from core.chat_analyzer import analisis_sesi_mikro
from core.db import parse_json_field
from core.terminology import normalkan_istilah_teks

PILIHAN_PEMINATAN_FINAL = (
    "Data Analytics & Data Science",
    "Artificial Intelligence & Expert System",
    "Cloud Computing, Aplikasi Web & SIG",
    "Multimedia & Aplikasi Interaktif",
    "Belum Ditetapkan (Fokus Perbaikan IPK / Prasyarat)",
)

STATUS_BIMBINGAN_META = {
    "belum_konsultasi": {
        "label": "Belum Konsultasi",
        "singkat": "Belum Isi",
        "badge": "bg-lilac-100 text-lilac-700 border-lilac-200",
        "dot": "bg-lilac-500",
    },
    "menunggu_review": {
        "label": "Menunggu Review PA",
        "singkat": "Menunggu",
        "badge": "bg-peach-100 text-peach-700 border-peach-200",
        "dot": "bg-peach-500",
    },
    "dijadwalkan": {
        "label": "Dijadwalkan Tatap Muka",
        "singkat": "Dijadwalkan",
        "badge": "bg-powder-100 text-powder-700 border-powder-200",
        "dot": "bg-powder-500",
    },
    "perlu_perbaikan": {
        "label": "Perlu Perbaikan Nilai",
        "singkat": "Perbaikan",
        "badge": "bg-blush-100 text-blush-700 border-blush-200",
        "dot": "bg-blush-500",
    },
    "disetujui": {
        "label": "Disetujui / Final",
        "singkat": "Disetujui",
        "badge": "bg-mint-100 text-mint-700 border-mint-200",
        "dot": "bg-mint-500",
    },
}


def ambil_profil_pa(conn, dosen_pa_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT id, username, nama_lengkap, nidn, kontak_wa, created_at
        FROM dosen_pa
        WHERE id = %s AND deleted_at IS NULL
    """, (dosen_pa_id,))
    pa = cursor.fetchone()
    cursor.close()
    return pa


def ambil_daftar_bimbingan_pa(conn, dosen_pa_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT
            m.id AS mahasiswa_id, m.nim, m.nama_lengkap, m.angkatan, m.semester,
            COALESCE(rk_sum.total_sesi, 0) AS total_sesi,
            r.id AS riwayat_id, r.hasil_keputusan, r.status_keputusan,
            r.detail_nilai_json, r.fakta_inferensi_json, r.trace_json, r.created_at AS tgl_konsultasi,
            v.id AS validasi_id, v.status_bimbingan, v.peminatan_disetujui,
            v.feedback_pa, v.updated_at AS tgl_validasi,
            COALESCE(ch.jumlah_pesan, 0) AS jumlah_pesan,
            rc.kategori_kendala, rc.tingkat_urgensi, rc.intisari_singkat,
            rc.jumlah_pesan_teranalisis
        FROM mahasiswa m
        LEFT JOIN (
            SELECT mahasiswa_id, MAX(id) AS latest_id, COUNT(*) AS total_sesi
            FROM riwayat_konsultasi
            GROUP BY mahasiswa_id
        ) rk_sum ON rk_sum.mahasiswa_id = m.id
        LEFT JOIN riwayat_konsultasi r ON r.id = rk_sum.latest_id
        LEFT JOIN validasi_bimbingan_pa v ON v.riwayat_konsultasi_id = r.id
        LEFT JOIN (
            SELECT riwayat_konsultasi_id, COUNT(*) AS jumlah_pesan
            FROM riwayat_chat
            GROUP BY riwayat_konsultasi_id
        ) ch ON ch.riwayat_konsultasi_id = r.id
        LEFT JOIN ringkasan_chat rc ON rc.riwayat_konsultasi_id = r.id
        WHERE m.dosen_pa_id = %s AND m.deleted_at IS NULL
        ORDER BY m.angkatan DESC, m.nim ASC
    """, (dosen_pa_id,))
    raw_rows = cursor.fetchall()
    cursor.close()

    daftar = []
    for row in raw_rows:
        punya_sesi = row["riwayat_id"] is not None
        detail = parse_json_field(row["detail_nilai_json"]) or {} if punya_sesi else {}
        fakta = parse_json_field(row["fakta_inferensi_json"]) or {} if punya_sesi else {}
        trace = parse_json_field(row["trace_json"]) or {} if punya_sesi else {}

        ipk = round(float(fakta.get("ipk", 0)), 2) if punya_sesi else None
        mkp_jalan = normalkan_istilah_teks(detail.get("status_mkp_berjalan", "") or "")
        ingin_transisi = str(detail.get("ingin_transisi_skripsi", "0")) == "1" and bool(mkp_jalan)

        if not punya_sesi:
            status_triage = "belum_konsultasi"
        elif row["status_bimbingan"] in ("dijadwalkan", "perlu_perbaikan", "disetujui"):
            status_triage = row["status_bimbingan"]
        else:
            status_triage = "menunggu_review"

        st_sistem = row["status_keputusan"] or ""
        is_kasus_khusus = st_sistem in (
            "konsultasi_ipk",
            "konsultasi_konflik",
            "konsultasi_belum_memenuhi",
        ) or ingin_transisi
        is_mendesak = punya_sesi and is_kasus_khusus and status_triage != "disetujui"

        if not punya_sesi:
            skor = 50
        elif status_triage == "disetujui":
            skor = 90
        elif st_sistem == "konsultasi_ipk":
            skor = 10
        elif st_sistem == "konsultasi_belum_memenuhi":
            skor = 15
        elif st_sistem == "konsultasi_konflik" or ingin_transisi:
            skor = 20
        elif status_triage == "menunggu_review":
            skor = 30
        else:
            skor = 40

        hasil_norm = normalkan_istilah_teks(row["hasil_keputusan"]) if punya_sesi else "Belum Melakukan Konsultasi"
        disetujui_norm = normalkan_istilah_teks(row["peminatan_disetujui"] or "")

        peminatan_tampil = None
        if punya_sesi:
            if status_triage == "disetujui" and disetujui_norm and not disetujui_norm.startswith("Belum Ditetapkan"):
                peminatan_tampil = disetujui_norm
            else:
                peminatan_tampil = hasil_norm

        meta = STATUS_BIMBINGAN_META[status_triage]
        daftar.append({
            "mahasiswa_id": row["mahasiswa_id"],
            "nim": row["nim"],
            "nama_lengkap": row["nama_lengkap"],
            "angkatan": row["angkatan"],
            "semester": row["semester"],
            "total_sesi": int(row["total_sesi"] or 0),
            "punya_sesi": punya_sesi,
            "riwayat_id": row["riwayat_id"],
            "ipk": ipk,
            "hasil_keputusan": hasil_norm,
            "status_keputusan": st_sistem,
            "kandidat_peminatan": [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])],
            "mkp_berjalan": mkp_jalan,
            "ingin_transisi": ingin_transisi,
            "tgl_konsultasi": row["tgl_konsultasi"],
            "status_triage": status_triage,
            "status_label": meta["label"],
            "status_singkat": meta["singkat"],
            "status_badge": meta["badge"],
            "status_dot": meta["dot"],
            "peminatan_disetujui": disetujui_norm,
            "peminatan_tampil": peminatan_tampil,
            "feedback_pa": row["feedback_pa"] or "",
            "tgl_validasi": row["tgl_validasi"],
            "jumlah_pesan": int(row["jumlah_pesan"] or 0),
            "kategori_kendala": normalkan_istilah_teks(row["kategori_kendala"] or ""),
            "tingkat_urgensi": row["tingkat_urgensi"] or "",
            "intisari_singkat": normalkan_istilah_teks(row["intisari_singkat"] or ""),
            "is_mendesak": is_mendesak,
            "_skor": skor,
        })

    daftar.sort(key=lambda x: (x["_skor"], -(x["tgl_konsultasi"].timestamp() if x["tgl_konsultasi"] else 0), x["nim"]))
    return daftar


def bangun_data_dashboard_pa(conn, dosen_pa_id):
    daftar = ambil_daftar_bimbingan_pa(conn, dosen_pa_id)
    total_mhs = len(daftar)

    hitung_status = {
        "disetujui": 0,
        "dijadwalkan": 0,
        "perlu_perbaikan": 0,
        "menunggu_review": 0,
        "belum_konsultasi": 0,
    }
    dist_peminatan_map = {}

    for item in daftar:
        hitung_status[item["status_triage"]] += 1
        if item["punya_sesi"] and item["peminatan_tampil"]:
            k = item["peminatan_tampil"]
            dist_peminatan_map[k] = dist_peminatan_map.get(k, 0) + 1

    dist_peminatan = sorted(
        [{"label": k, "jumlah": v} for k, v in dist_peminatan_map.items()],
        key=lambda x: (-x["jumlah"], x["label"]),
    )

    mendesak_list = [d for d in daftar if d["is_mendesak"]]
    antrian_prioritas = [d for d in daftar if d["punya_sesi"] and d["status_triage"] != "disetujui"][:6]
    belum_konsultasi_list = [d for d in daftar if not d["punya_sesi"]]

    sudah_konsultasi = total_mhs - hitung_status["belum_konsultasi"]
    persen_selesai = round((hitung_status["disetujui"] / total_mhs) * 100) if total_mhs > 0 else 0

    kpi = {
        "total_mhs": total_mhs,
        "sudah_konsultasi": sudah_konsultasi,
        "mendesak": len(mendesak_list),
        "menunggu_review": hitung_status["menunggu_review"],
        "disetujui": hitung_status["disetujui"],
        "belum_konsultasi": hitung_status["belum_konsultasi"],
        "persen_selesai": persen_selesai,
    }

    return {
        "kpi": kpi,
        "hitung_status": hitung_status,
        "dist_peminatan": dist_peminatan,
        "antrian_prioritas": antrian_prioritas,
        "belum_konsultasi_list": belum_konsultasi_list,
    }


def _bangun_poin_diskusi_pa(sesi, advisori, ringkasan_chat):
    poin = []
    st = sesi.get("status_keputusan", "")
    kandidat = [normalkan_istilah_teks(k) for k in ((sesi.get("trace") or {}).get("kandidat_peminatan") or [])]
    gap_list = sesi.get("gap_analysis") or []

    if st == "konsultasi_ipk":
        poin.append("Evaluasi kendala akademik penyebab IPK di bawah 2,75 (P6) dan susun target perbaikan SKS semester depan.")
    elif st == "konsultasi_konflik" and len(kandidat) > 1:
        poin.append(f"Minta mahasiswa membandingkan minat teknis antara {', '.join(kandidat)} agar 1 peminatan final (P5) bisa dikunci.")
    elif st == "konsultasi_belum_memenuhi":
        if gap_list:
            top = gap_list[0]
            poin.append(
                f"Peminatan terdekat adalah {normalkan_istilah_teks(top['peminatan'])} ({top['persentase_pemenuhan']}%) "
                "— diskusikan opsi perbaikan mata kuliah prasyarat atau kelengkapan portofolio/pengalaman magang IT."
            )
    elif st == "rekomendasi_tunggal":
        poin.append(
            f"Konfirmasi kesiapan mahasiswa mengambil alur Mata Kuliah Peminatan (Smt 5 → 6 → 7) & topik skripsi pada peminatan "
            f"{normalkan_istilah_teks(sesi.get('hasil_keputusan'))}."
        )

    if advisori and advisori.get("aktif") and advisori.get("mode") != "selaras":
        poin.append(
            f"Mahasiswa sudah berada di {normalkan_istilah_teks(advisori.get('jalur_berjalan'))} namun kurang cocok "
            "— bahas 3 strategi aman (skripsi hybrid, pivot ke pengembangan aplikasi wajib Prodi, atau penyesuaian revisi KRS) agar lulus tepat waktu."
        )

    if ringkasan_chat and ringkasan_chat.get("kategori_kendala"):
        poin.append(
            f"Topik dominan di chatbot AI: '{normalkan_istilah_teks(ringkasan_chat['kategori_kendala'])}' "
            f"(Urgensi {ringkasan_chat.get('tingkat_urgensi', 'Sedang')}) — klarifikasi secara langsung saat bimbingan."
        )
    else:
        poin.append("Tanyakan rencana waktu penyelesaian KRS/proposal serta hambatan non-akademik yang belum tampak di Transkrip Nilai.")

    return poin[:4]


def ambil_detail_bimbingan_pa(conn, dosen_pa_id, mahasiswa_id, riwayat_id=None):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT id, nim, nama_lengkap, angkatan, semester
        FROM mahasiswa
        WHERE id = %s AND dosen_pa_id = %s AND deleted_at IS NULL
    """, (mahasiswa_id, dosen_pa_id))
    mhs = cursor.fetchone()
    if not mhs:
        cursor.close()
        return None

    cursor.execute("""
        SELECT r.*, v.status_bimbingan, v.peminatan_disetujui, v.feedback_pa, v.updated_at AS tgl_validasi
        FROM riwayat_konsultasi r
        LEFT JOIN validasi_bimbingan_pa v ON v.riwayat_konsultasi_id = r.id
        WHERE r.mahasiswa_id = %s
        ORDER BY r.created_at DESC
    """, (mahasiswa_id,))
    semua_sesi = cursor.fetchall()

    sesi_aktif = None
    if semua_sesi:
        if riwayat_id:
            sesi_aktif = next((s for s in semua_sesi if s["id"] == riwayat_id), semua_sesi[0])
        else:
            sesi_aktif = semua_sesi[0]

    advisori = None
    ringkasan_chat = None
    jumlah_pesan = 0
    status_chat_ai = "kosong"
    poin_diskusi = []

    if sesi_aktif:
        sesi_aktif["hasil_keputusan"] = normalkan_istilah_teks(sesi_aktif["hasil_keputusan"])
        if sesi_aktif.get("peminatan_disetujui"):
            sesi_aktif["peminatan_disetujui"] = normalkan_istilah_teks(sesi_aktif["peminatan_disetujui"])
        sesi_aktif["detail_nilai"] = parse_json_field(sesi_aktif["detail_nilai_json"]) or {}
        sesi_aktif["fakta"] = parse_json_field(sesi_aktif["fakta_inferensi_json"]) or {}
        sesi_aktif["trace"] = parse_json_field(sesi_aktif["trace_json"]) or {}
        sesi_aktif["gap_analysis"] = parse_json_field(sesi_aktif["gap_analysis_json"]) or []

        for g in sesi_aktif["gap_analysis"]:
            g["peminatan"] = normalkan_istilah_teks(g.get("peminatan", ""))
            if g.get("kekurangan"):
                g["kekurangan"] = [normalkan_istilah_teks(x) for x in g["kekurangan"]]

        advisori = bangun_advisori_transisi(
            sesi_aktif["detail_nilai"], sesi_aktif["trace"], sesi_aktif["gap_analysis"]
        )

        cursor.execute(
            "SELECT COUNT(*) AS total FROM riwayat_chat WHERE riwayat_konsultasi_id = %s",
            (sesi_aktif["id"],),
        )
        jumlah_pesan = int(cursor.fetchone()["total"] or 0)

        cursor.execute(
            "SELECT * FROM ringkasan_chat WHERE riwayat_konsultasi_id = %s",
            (sesi_aktif["id"],),
        )
        ringkasan_chat = cursor.fetchone()
        if ringkasan_chat:
            ringkasan_chat["kategori_kendala"] = normalkan_istilah_teks(ringkasan_chat.get("kategori_kendala", ""))
            ringkasan_chat["intisari_singkat"] = normalkan_istilah_teks(ringkasan_chat.get("intisari_singkat", ""))

        if jumlah_pesan == 0:
            status_chat_ai = "kosong"
        elif not ringkasan_chat:
            status_chat_ai = "belum"
        elif int(ringkasan_chat["jumlah_pesan_teranalisis"] or 0) < jumlah_pesan:
            status_chat_ai = "perlu_perbarui"
        else:
            status_chat_ai = "terkini"

        poin_diskusi = _bangun_poin_diskusi_pa(sesi_aktif, advisori, ringkasan_chat)

    cursor.close()

    default_peminatan = "Belum Ditetapkan (Fokus Perbaikan IPK / Prasyarat)"
    if sesi_aktif:
        if sesi_aktif.get("peminatan_disetujui") in PILIHAN_PEMINATAN_FINAL:
            default_peminatan = sesi_aktif["peminatan_disetujui"]
        elif sesi_aktif.get("status_keputusan") == "rekomendasi_tunggal" and sesi_aktif["hasil_keputusan"] in PILIHAN_PEMINATAN_FINAL:
            default_peminatan = sesi_aktif["hasil_keputusan"]

    return {
        "mahasiswa": mhs,
        "semua_sesi": semua_sesi,
        "sesi": sesi_aktif,
        "advisori": advisori,
        "jumlah_pesan": jumlah_pesan,
        "ringkasan_chat": ringkasan_chat,
        "status_chat_ai": status_chat_ai,
        "poin_diskusi": poin_diskusi,
        "default_peminatan": default_peminatan,
    }


def simpan_validasi_pa(conn, dosen_pa_id, riwayat_id, status_bimbingan, peminatan_disetujui, feedback_pa):
    if status_bimbingan not in ("menunggu_review", "dijadwalkan", "perlu_perbaikan", "disetujui"):
        return {"sukses": False, "pesan": "Status bimbingan tidak valid."}
    peminatan_disetujui = normalkan_istilah_teks(peminatan_disetujui)
    if peminatan_disetujui not in PILIHAN_PEMINATAN_FINAL:
        peminatan_disetujui = PILIHAN_PEMINATAN_FINAL[-1]
    if not feedback_pa.strip():
        return {"sukses": False, "pesan": "Feedback, arahan, atau info jadwal bimbingan wajib diisi."}

    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.id, r.mahasiswa_id
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s AND m.dosen_pa_id = %s AND m.deleted_at IS NULL
    """, (riwayat_id, dosen_pa_id))
    sesi = cursor.fetchone()
    if not sesi:
        cursor.close()
        return {"sukses": False, "pesan": "Sesi konsultasi bukan merupakan mahasiswa bimbingan Anda."}

    cursor.execute("""
        INSERT INTO validasi_bimbingan_pa (
            riwayat_konsultasi_id, dosen_pa_id, status_bimbingan, peminatan_disetujui, feedback_pa
        ) VALUES (%s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            dosen_pa_id = VALUES(dosen_pa_id),
            status_bimbingan = VALUES(status_bimbingan),
            peminatan_disetujui = VALUES(peminatan_disetujui),
            feedback_pa = VALUES(feedback_pa)
    """, (riwayat_id, dosen_pa_id, status_bimbingan, peminatan_disetujui, feedback_pa.strip()))
    conn.commit()
    cursor.close()

    return {
        "sukses": True,
        "mahasiswa_id": sesi["mahasiswa_id"],
        "pesan": "Keputusan & feedback bimbingan berhasil disimpan dan langsung tampil di akun mahasiswa.",
    }


def analisis_chat_mikro_untuk_pa(conn, dosen_pa_id, riwayat_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.id, r.hasil_keputusan, r.status_keputusan, r.detail_nilai_json,
               r.fakta_inferensi_json, m.angkatan, m.semester
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s AND m.dosen_pa_id = %s AND m.deleted_at IS NULL
    """, (riwayat_id, dosen_pa_id))
    sesi = cursor.fetchone()
    if not sesi:
        cursor.close()
        return {"sukses": False, "pesan": "Akses ditolak atau sesi tidak ditemukan."}

    cursor.execute(
        "SELECT pengirim, pesan FROM riwayat_chat WHERE riwayat_konsultasi_id = %s ORDER BY id ASC",
        (riwayat_id,),
    )
    daftar_pesan = cursor.fetchall()
    if not daftar_pesan:
        cursor.close()
        return {"sukses": False, "pesan": "Mahasiswa belum memiliki percakapan chatbot pada sesi ini."}

    detail = parse_json_field(sesi["detail_nilai_json"]) or {}
    fakta = parse_json_field(sesi["fakta_inferensi_json"]) or {}
    info_anonim = {
        "angkatan": sesi.get("angkatan") or "-",
        "semester": sesi.get("semester") or "-",
        "ipk": float(fakta.get("ipk", 0)),
        "hasil_keputusan": normalkan_istilah_teks(sesi["hasil_keputusan"]),
        "status_keputusan": sesi["status_keputusan"],
        "mkp_berjalan": normalkan_istilah_teks(detail.get("status_mkp_berjalan", "") or "-"),
    }

    res = analisis_sesi_mikro(info_anonim, daftar_pesan)
    if not res.get("sukses"):
        cursor.close()
        return res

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
        riwayat_id,
        len(daftar_pesan),
        res["kategori_kendala"],
        res["tingkat_urgensi"],
        res["intisari_singkat"],
        res["model"],
    ))
    conn.commit()
    cursor.close()

    return {
        "sukses": True,
        "kategori_kendala": res["kategori_kendala"],
        "tingkat_urgensi": res["tingkat_urgensi"],
        "intisari_singkat": res["intisari_singkat"],
        "pesan": "Ringkasan AI berhasil diperbarui.",
    }


def ambil_transkrip_untuk_pa(conn, dosen_pa_id, riwayat_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.id, r.hasil_keputusan, m.nim, m.nama_lengkap, m.angkatan, m.semester
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s AND m.dosen_pa_id = %s AND m.deleted_at IS NULL
    """, (riwayat_id, dosen_pa_id))
    info = cursor.fetchone()
    if not info:
        cursor.close()
        return None

    cursor.execute(
        "SELECT pengirim, pesan, created_at FROM riwayat_chat WHERE riwayat_konsultasi_id = %s ORDER BY id ASC",
        (riwayat_id,),
    )
    pesan_list = cursor.fetchall()
    cursor.close()

    return {
        "id": info["id"],
        "nim": info["nim"],
        "nama_lengkap": info["nama_lengkap"],
        "angkatan": info["angkatan"],
        "semester": info["semester"],
        "hasil_keputusan": normalkan_istilah_teks(info["hasil_keputusan"]),
        "pesan": [
            {
                "pengirim": p["pengirim"],
                "pesan": p["pesan"],
                "waktu": p["created_at"].strftime("%d %b %Y %H:%M") if p["created_at"] else "-",
            }
            for p in pesan_list
        ],
    }


def format_nomor_wa(nomor):
    digit = re.sub(r"\D+", "", str(nomor or ""))
    if not digit:
        return ""
    if digit.startswith("0"):
        digit = "62" + digit[1:]
    elif not digit.startswith("62"):
        digit = "62" + digit
    return digit if len(digit) >= 10 else ""


def bangun_link_wa_pa(kontak_wa, nama_pa, nama_mhs, nim, semester, hasil_keputusan=None):
    nomor_bersih = format_nomor_wa(kontak_wa)
    if not nomor_bersih:
        return ""

    info_hasil = (
        f" Saya baru saja melakukan konsultasi peminatan skripsi di SIPEMINATAN dengan hasil: \"{normalkan_istilah_teks(hasil_keputusan)}\"."
        if hasil_keputusan
        else " Saya ingin berkonsultasi mengenai rencana peminatan skripsi saya di SIPEMINATAN."
    )
    pesan = (
        f"Assalamu'alaikum {nama_pa}, mohon izin mengganggu waktunya. "
        f"Saya {nama_mhs} (NIM: {nim}, Semester {semester}), mahasiswa bimbingan Bapak/Ibu.{info_hasil} "
        f"Mohon arahan dan kesediaan waktu Bapak/Ibu untuk bimbingan lebih lanjut. Terima kasih."
    )
    return f"https://wa.me/{nomor_bersih}?text={quote(pesan)}"


def ambil_info_pa_mahasiswa(conn, mahasiswa_id):
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT d.id, d.nama_lengkap, d.nidn, d.kontak_wa
        FROM mahasiswa m
        JOIN dosen_pa d ON m.dosen_pa_id = d.id AND d.deleted_at IS NULL
        WHERE m.id = %s AND m.deleted_at IS NULL
    """, (mahasiswa_id,))
    pa = cursor.fetchone()
    cursor.close()
    return pa


def ambil_laporan_bimbingan_pa(conn, dosen_pa_id, filters):
    semua = ambil_daftar_bimbingan_pa(conn, dosen_pa_id)
    q = filters.get("q", "").strip().lower()
    angkatan = filters.get("angkatan", "").strip()
    semester = filters.get("semester", "").strip()
    status_bimb = filters.get("status_bimbingan", "").strip()

    rows = []
    for item in semua:
        if angkatan and str(item["angkatan"]) != angkatan:
            continue
        if semester and str(item["semester"]) != semester:
            continue
        if status_bimb and item["status_triage"] != status_bimb:
            continue
        if q:
            haystack = " ".join([
                str(item["nim"]),
                str(item["nama_lengkap"]),
                str(item["hasil_keputusan"]),
                str(item["peminatan_disetujui"]),
                str(item["feedback_pa"]),
            ]).lower()
            if q not in haystack:
                continue
        rows.append(item)

    bagian_filter = []
    if q:
        bagian_filter.append(f"Kata Kunci: {filters.get('q', '').strip()}")
    if angkatan:
        bagian_filter.append(f"Angkatan: {angkatan}")
    if semester:
        bagian_filter.append(f"Semester: {semester}")
    if status_bimb and status_bimb in STATUS_BIMBINGAN_META:
        bagian_filter.append(f"Status: {STATUS_BIMBINGAN_META[status_bimb]['label']}")

    ringkasan = {
        "total": len(rows),
        "disetujui": sum(1 for r in rows if r["status_triage"] == "disetujui"),
        "dalam_proses": sum(1 for r in rows if r["status_triage"] in ("dijadwalkan", "perlu_perbaikan")),
        "menunggu": sum(1 for r in rows if r["status_triage"] == "menunggu_review"),
        "belum_konsultasi": sum(1 for r in rows if r["status_triage"] == "belum_konsultasi"),
        "filter_teks": " | ".join(bagian_filter) if bagian_filter else "Semua Mahasiswa Bimbingan",
    }
    angkatan_list = sorted({m["angkatan"] for m in semua if m.get("angkatan")}, reverse=True)
    return rows, ringkasan, angkatan_list