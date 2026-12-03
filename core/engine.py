from core.terminology import normalkan_istilah_teks

SKALA_HURUF_KHS = {
    "A": 4.0,
    "B": 3.0,
    "C": 2.0,
    "D": 1.0,
    "E": 0.0,
}

KAMUS_ATRIBUT = {
    "ipk": {
        "label": "IPK Kumulatif",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "rata_data": {
        "label": "Rata-rata Rumpun Data (SBD, Statistika, Matdis)",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "nilai_struktur_data": {
        "label": "Nilai Struktur Data",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "rata_algoritma_ai": {
        "label": "Rata-rata Algoritma & AI (Algo, Strukdat, Matdis)",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "nilai_statistika": {
        "label": "Nilai Statistika & Probabilitas",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "rata_rpl_cloud": {
        "label": "Rata-rata RPL, Web & Cloud (APSI, PBWB, PBO)",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "nilai_sistem_operasi": {
        "label": "Nilai Sistem Operasi",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "nilai_imk": {
        "label": "Nilai Interaksi Manusia & Komputer (IMK)",
        "min": 0.0,
        "max": 4.0,
        "tipe": "float",
    },
    "portofolio_multimedia": {
        "label": "Portofolio Desain / Multimedia",
        "min": 0,
        "max": 1,
        "tipe": "biner",
    },
    "magang_it": {
        "label": "Pengalaman Magang di Perusahaan / Bidang IT",
        "min": 0,
        "max": 1,
        "tipe": "biner",
    },
}

PETA_KURIKULUM = {
    "Data Analytics & Data Science": {
        "kode_pedoman": "P1",
        "jalur": "Path 1 · Data Analytics & Data Science",
        "deskripsi": "Fokus pengolahan data skala besar, penambangan data (mining), hingga pemodelan sains data.",
        "mkp": [
            {"semester": "Semester 5", "nama": "Big Data Analytics (01070273 · 3 SKS)"},
            {"semester": "Semester 6", "nama": "Data Mining (01070274 · 3 SKS)"},
            {"semester": "Semester 7", "nama": "Data Science (01070258 · 3 SKS)"},
        ],
    },
    "Artificial Intelligence & Expert System": {
        "kode_pedoman": "P2",
        "jalur": "Path 2 · Artificial Intelligence & Expert System",
        "deskripsi": "Fokus kecerdasan buatan, pembelajaran mesin, dan perancangan sistem pakar berbasis pengetahuan.",
        "mkp": [
            {"semester": "Semester 5", "nama": "Artificial Intelligence (01070275 · 3 SKS)"},
            {"semester": "Semester 6", "nama": "Machine Learning (01070276 · 3 SKS)"},
            {"semester": "Semester 7", "nama": "Expert System (01070277 · 3 SKS)"},
        ],
    },
    "Cloud Computing, Aplikasi Web & SIG": {
        "kode_pedoman": "P3",
        "jalur": "Path 3 · Cloud Computing, Aplikasi Web & SIG",
        "deskripsi": "Fokus komputasi awan, pemrograman berbasis web/cloud, dan Sistem Informasi Geografis.",
        "mkp": [
            {"semester": "Semester 5", "nama": "Cloud Computing (3 SKS)"},
            {"semester": "Semester 6", "nama": "Google Programming (3 SKS)"},
            {"semester": "Semester 7", "nama": "Sistem Informasi Geografis (3 SKS)"},
        ],
    },
    "Multimedia & Aplikasi Interaktif": {
        "kode_pedoman": "P4",
        "jalur": "Path 4 · Multimedia & Aplikasi Interaktif",
        "deskripsi": "Fokus desain multimedia, aplikasi edukasi interaktif, serta Augmented & Virtual Reality.",
        "mkp": [
            {"semester": "Semester 5", "nama": "Multimedia (01070280 · 3 SKS)"},
            {"semester": "Semester 6", "nama": "Aplikasi Edukasi Interaktif (01070250 · 3 SKS)"},
            {"semester": "Semester 7", "nama": "Augmented and Virtual Reality (01070281 · 3 SKS)"},
        ],
    },
}


def _huruf_ke_angka(detail_nilai, key):
    val = detail_nilai.get(key, "E")
    if isinstance(val, (int, float)):
        return float(val)
    return float(SKALA_HURUF_KHS.get(str(val).strip().upper(), 0.0))


def hitung_fakta_dari_huruf(detail_nilai):
    """Mengonversi nilai huruf Transkrip Nilai (10 MK prasyarat) + pendukung biner menjadi fakta inferensi."""
    ipk = round(float(detail_nilai.get("ipk", 0.0)), 2)

    matdis = _huruf_ke_angka(detail_nilai, "matematika_diskrit")
    algo = _huruf_ke_angka(detail_nilai, "algoritma_pemrograman")
    strukdat = _huruf_ke_angka(detail_nilai, "struktur_data")
    sbd = _huruf_ke_angka(detail_nilai, "sistem_basis_data")
    so = _huruf_ke_angka(detail_nilai, "sistem_operasi")
    stat = _huruf_ke_angka(detail_nilai, "statistika")
    imk = _huruf_ke_angka(detail_nilai, "imk")
    apsi = _huruf_ke_angka(detail_nilai, "apsi")
    pbwb = _huruf_ke_angka(detail_nilai, "pbwb")
    pbo = _huruf_ke_angka(detail_nilai, "pbo")

    porto = 1 if int(detail_nilai.get("portofolio_multimedia", 0)) == 1 else 0
    magang_raw = detail_nilai.get("magang_it", detail_nilai.get("magang_tata_kelola", 0))
    magang_it = 1 if int(magang_raw or 0) == 1 else 0

    return {
        "ipk": ipk,
        "rata_data": round((sbd + stat + matdis) / 3.0, 2),
        "nilai_struktur_data": round(strukdat, 2),
        "rata_algoritma_ai": round((algo + strukdat + matdis) / 3.0, 2),
        "nilai_statistika": round(stat, 2),
        "rata_rpl_cloud": round((apsi + pbwb + pbo) / 3.0, 2),
        "nilai_sistem_operasi": round(so, 2),
        "nilai_imk": round(imk, 2),
        "portofolio_multimedia": porto,
        "magang_it": magang_it,
    }


def evaluasi_kondisi(nilai_aktual, operator, nilai_ambang):
    """Mengevaluasi satu premis kondisi aturan secara presisi."""
    a = float(nilai_aktual)
    b = float(nilai_ambang)
    op = str(operator or "").strip()

    if op == ">=":
        return a >= b
    if op == ">":
        return a > b
    if op == "<=":
        return a <= b
    if op == "<":
        return a < b
    if op in ("=", "=="):
        return abs(a - b) < 1e-9
    if op in ("!=", "<>"):
        return abs(a - b) >= 1e-9
    return False


def _format_kekurangan(atribut, label, operator, nilai_ambang, nilai_aktual):
    info = KAMUS_ATRIBUT.get(atribut, {})
    if info.get("tipe") == "biner":
        return f"Belum memenuhi: {label}"
    return f"{label} saat ini {nilai_aktual:.2f} (syarat {operator} {nilai_ambang:.2f})"


def _evaluasi_satu_aturan(rule, fakta):
    kondisi_list = rule.get("kondisi") or []
    operator_logika = str(rule.get("operator_logika") or "AND").upper()
    detail_kondisi = []
    lolos_flags = []
    kekurangan = []

    for k in kondisi_list:
        atr = k["atribut"]
        label = k.get("label_atribut") or KAMUS_ATRIBUT.get(atr, {}).get("label", atr)
        op = k["operator"]
        ambang = float(k["nilai_ambang"])
        aktual = float(fakta.get(atr, 0.0))
        lolos = evaluasi_kondisi(aktual, op, ambang)

        lolos_flags.append(lolos)
        detail_kondisi.append({
            "atribut": atr,
            "label": label,
            "operator": op,
            "nilai_ambang": ambang,
            "nilai_aktual": aktual,
            "lolos": lolos,
        })
        if not lolos:
            kekurangan.append(_format_kekurangan(atr, label, op, ambang, aktual))

    if not kondisi_list:
        terpicu = False
        persentase = 0
    elif operator_logika == "OR":
        terpicu = any(lolos_flags)
        persentase = 100 if terpicu else 0
    else:
        terpicu = all(lolos_flags)
        persentase = round((sum(1 for f in lolos_flags if f) / len(lolos_flags)) * 100)

    return {
        "kode_aturan": rule["kode_aturan"],
        "kode_pedoman": rule.get("kode_pedoman", ""),
        "nama_aturan": normalkan_istilah_teks(rule.get("nama_aturan", "")),
        "tipe_aturan": rule.get("tipe_aturan", "rekomendasi"),
        "operator_logika": operator_logika,
        "hasil_keputusan": normalkan_istilah_teks(rule.get("hasil_keputusan", "")),
        "terpicu": terpicu,
        "terpenuhi": terpicu,
        "persentase_pemenuhan": persentase,
        "terpenuhi_count": sum(1 for f in lolos_flags if f),
        "total_kondisi": len(lolos_flags),
        "detail_kondisi": detail_kondisi,
        "kekurangan": kekurangan,
    }


def _kumpulkan_pedoman_unik(daftar_kode_pedoman):
    hasil = []
    for kp in daftar_kode_pedoman:
        if kp and kp not in hasil:
            hasil.append(kp)
    return hasil


def jalankan_inferensi(fakta, rules_aktif, detail_nilai=None):
    """
    Mesin inferensi Forward Chaining 3 tahap:
    1. Evaluasi Hard Gate IPK (P6)
    2. Evaluasi Aturan Rekomendasi Jalur (P1–P4, termasuk multi-aturan R3 + R3B)
    3. Resolusi Keputusan & Penanganan Konflik Multi-Peminatan (P5)
    """
    fakta_bersih = dict(fakta or {})
    if "magang_it" not in fakta_bersih:
        fakta_bersih["magang_it"] = int(fakta_bersih.get("magang_tata_kelola", 0) or 0)

    rules_urut = sorted(rules_aktif or [], key=lambda r: (int(r.get("prioritas", 50)), r.get("kode_aturan", "")))

    gate_rules = []
    rekom_rules = []
    conflict_rules = []

    for r in rules_urut:
        tipe = str(r.get("tipe_aturan") or "rekomendasi").lower()
        if tipe == "rekomendasi":
            rekom_rules.append(r)
        elif tipe == "conflict_rule":
            conflict_rules.append(r)
        else:
            gate_rules.append(r)

    tahap_2_evaluasi = []

    # 1. Evaluasi Hard Gate IPK terlebih dahulu
    gate_terpicu = None
    for gr in gate_rules:
        ev = _evaluasi_satu_aturan(gr, fakta_bersih)
        tahap_2_evaluasi.append(ev)
        if ev["terpicu"] and gate_terpicu is None:
            gate_terpicu = ev

    # 2. Evaluasi seluruh aturan rekomendasi (P1–P4) untuk keputusan & Gap Analysis
    rekom_terpicu = []
    gap_by_peminatan = {}

    for rr in rekom_rules:
        ev = _evaluasi_satu_aturan(rr, fakta_bersih)
        tahap_2_evaluasi.append(ev)
        if ev["terpicu"]:
            rekom_terpicu.append(ev)

        pem = ev["hasil_keputusan"]
        kandidat_gap = {
            "peminatan": pem,
            "kode_aturan": ev["kode_aturan"],
            "terpenuhi": ev["terpicu"],
            "persentase_pemenuhan": ev["persentase_pemenuhan"],
            "terpenuhi_count": ev["terpenuhi_count"],
            "total_kondisi": ev["total_kondisi"],
            "kekurangan": ev["kekurangan"],
        }

        if pem not in gap_by_peminatan:
            gap_by_peminatan[pem] = kandidat_gap
        else:
            lama = gap_by_peminatan[pem]
            if (kandidat_gap["terpenuhi"] and not lama["terpenuhi"]) or (
                kandidat_gap["persentase_pemenuhan"] > lama["persentase_pemenuhan"]
            ):
                gap_by_peminatan[pem] = kandidat_gap

    gap_analysis = sorted(
        gap_by_peminatan.values(),
        key=lambda g: (-int(g["persentase_pemenuhan"]), g["peminatan"]),
    )

    kandidat_peminatan = []
    for ev in rekom_terpicu:
        if ev["hasil_keputusan"] not in kandidat_peminatan:
            kandidat_peminatan.append(ev["hasil_keputusan"])

    # 3. Resolusi Keputusan Akhir
    aturan_terpicu = []
    pedoman_terpicu = []

    if gate_terpicu is not None:
        status_keputusan = "konsultasi_ipk"
        hasil_keputusan = gate_terpicu["hasil_keputusan"]
        aturan_terpicu = [gate_terpicu["kode_aturan"]]
        pedoman_terpicu = _kumpulkan_pedoman_unik([gate_terpicu.get("kode_pedoman")])
        alasan = (
            f"Aturan prioritas {gate_terpicu['kode_aturan']} ({gate_terpicu['kode_pedoman']}) terpicu karena "
            f"IPK kumulatif ({fakta_bersih.get('ipk', 0):.2f}) berada di bawah batas minimal 2,75. "
            "Mahasiswa diarahkan berkonsultasi dengan Dosen PA untuk fokus perbaikan nilai."
        )
        for cr in conflict_rules:
            tahap_2_evaluasi.append({
                "kode_aturan": cr["kode_aturan"],
                "kode_pedoman": cr.get("kode_pedoman", "P5"),
                "nama_aturan": normalkan_istilah_teks(cr.get("nama_aturan", "")),
                "tipe_aturan": "conflict_rule",
                "operator_logika": "SYSTEM",
                "hasil_keputusan": normalkan_istilah_teks(cr.get("hasil_keputusan", "")),
                "terpicu": False,
                "terpenuhi": False,
                "detail_kondisi": [],
            })
    elif len(kandidat_peminatan) > 1:
        status_keputusan = "konsultasi_konflik"
        cr_aktif = conflict_rules[0] if conflict_rules else None
        hasil_keputusan = (
            normalkan_istilah_teks(cr_aktif["hasil_keputusan"])
            if cr_aktif else "Konsultasi Dosen PA (Memenuhi >1 Peminatan)"
        )
        aturan_terpicu = [ev["kode_aturan"] for ev in rekom_terpicu]
        pedoman_list = [ev.get("kode_pedoman") for ev in rekom_terpicu]
        if cr_aktif:
            aturan_terpicu.append(cr_aktif["kode_aturan"])
            pedoman_list.append(cr_aktif.get("kode_pedoman", "P5"))
            tahap_2_evaluasi.append({
                "kode_aturan": cr_aktif["kode_aturan"],
                "kode_pedoman": cr_aktif.get("kode_pedoman", "P5"),
                "nama_aturan": normalkan_istilah_teks(cr_aktif.get("nama_aturan", "")),
                "tipe_aturan": "conflict_rule",
                "operator_logika": "SYSTEM",
                "hasil_keputusan": hasil_keputusan,
                "terpicu": True,
                "terpenuhi": True,
                "detail_kondisi": [],
            })
        pedoman_terpicu = _kumpulkan_pedoman_unik(pedoman_list)
        alasan = (
            f"Mahasiswa memenuhi lebih dari satu jalur peminatan sekaligus ({', '.join(kandidat_peminatan)}). "
            "Sesuai Pedoman P5, penetapan satu peminatan final perlu disepakati bersama Dosen PA."
        )
    elif len(kandidat_peminatan) == 1:
        status_keputusan = "rekomendasi_tunggal"
        hasil_keputusan = kandidat_peminatan[0]
        aturan_terpicu = [ev["kode_aturan"] for ev in rekom_terpicu]
        pedoman_terpicu = _kumpulkan_pedoman_unik([ev.get("kode_pedoman") for ev in rekom_terpicu])
        for cr in conflict_rules:
            tahap_2_evaluasi.append({
                "kode_aturan": cr["kode_aturan"],
                "kode_pedoman": cr.get("kode_pedoman", "P5"),
                "nama_aturan": normalkan_istilah_teks(cr.get("nama_aturan", "")),
                "tipe_aturan": "conflict_rule",
                "operator_logika": "SYSTEM",
                "hasil_keputusan": normalkan_istilah_teks(cr.get("hasil_keputusan", "")),
                "terpicu": False,
                "terpenuhi": False,
                "detail_kondisi": [],
            })
        alasan = (
            f"Memenuhi prasyarat secara tunggal pada jalur {hasil_keputusan} "
            f"(aturan terpicu: {', '.join(aturan_terpicu)})."
        )
    else:
        status_keputusan = "konsultasi_belum_memenuhi"
        hasil_keputusan = "Konsultasi Dosen PA (Belum Memenuhi Syarat)"
        for cr in conflict_rules:
            tahap_2_evaluasi.append({
                "kode_aturan": cr["kode_aturan"],
                "kode_pedoman": cr.get("kode_pedoman", "P5"),
                "nama_aturan": normalkan_istilah_teks(cr.get("nama_aturan", "")),
                "tipe_aturan": "conflict_rule",
                "operator_logika": "SYSTEM",
                "hasil_keputusan": normalkan_istilah_teks(cr.get("hasil_keputusan", "")),
                "terpicu": False,
                "terpenuhi": False,
                "detail_kondisi": [],
            })
        terdekat = gap_analysis[0] if gap_analysis else None
        if terdekat:
            alasan = (
                f"IPK memenuhi batas minimal, namun belum ada jalur peminatan yang terpenuhi 100%. "
                f"Jalur terdekat adalah {terdekat['peminatan']} ({terdekat['persentase_pemenuhan']}%)."
            )
        else:
            alasan = "Belum ada aturan peminatan yang terpenuhi. Diarahkan berkonsultasi dengan Dosen PA."

    trace = {
        "status_keputusan": status_keputusan,
        "aturan_terpicu": aturan_terpicu,
        "pedoman_terpicu": pedoman_terpicu,
        "kandidat_peminatan": kandidat_peminatan,
        "tahap_1_fakta": fakta_bersih,
        "tahap_2_evaluasi": tahap_2_evaluasi,
        "tahap_3_resolusi": {
            "status_keputusan": status_keputusan,
            "keputusan_akhir": hasil_keputusan,
            "alasan": alasan,
        },
    }

    return {
        "hasil_keputusan": hasil_keputusan,
        "status_keputusan": status_keputusan,
        "trace": trace,
        "gap_analysis": gap_analysis,
    }