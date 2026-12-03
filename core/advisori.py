from core.terminology import normalkan_istilah_teks

PETA_PATH_KE_PEMINATAN = {
    "Path 1: Data Analytics & Data Science": "Data Analytics & Data Science",
    "Path 2: Artificial Intelligence & Expert System": "Artificial Intelligence & Expert System",
    "Path 2: Kecerdasan Buatan & Sistem Cerdas": "Artificial Intelligence & Expert System",
    "Path 3: Cloud Computing, Aplikasi Web & SIG": "Cloud Computing, Aplikasi Web & SIG",
    "Path 4: Multimedia & Aplikasi Interaktif": "Multimedia & Aplikasi Interaktif",
}

# Peta Alur Resmi 4 Jalur Mata Kuliah Peminatan sesuai Pedoman KRS Ganjil & Genap Prodi SI UINSU
PETA_ALUR_RESMI = {
    "Data Analytics & Data Science": {
        "kode_pedoman": "P1",
        "jalur": "Path 1 · Data Analytics & Data Science",
        "nama_peminatan": "Data Analytics & Data Science",
        "tipe": "path_peminatan",
        "deskripsi": "Alur berjenjang pengolahan data skala besar, penambangan pola (mining), hingga pemodelan sains data untuk skripsi.",
        "tahapan": [
            {
                "semester": "Semester 5",
                "mata_kuliah": "Big Data Analytics",
                "kode": "01070273",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 6",
                "mata_kuliah": "Data Mining",
                "kode": "01070274",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 7",
                "mata_kuliah": "Data Science",
                "kode": "01070258",
                "sks": "3 SKS",
            },
        ],
        "catatan_krs": "Wajib diambil berurutan (Semester 5 → 6 → 7). Kuota kelas maksimal 40 mahasiswa.",
    },
    "Artificial Intelligence & Expert System": {
        "kode_pedoman": "P2",
        "jalur": "Path 2 · Artificial Intelligence & Expert System",
        "nama_peminatan": "Artificial Intelligence & Expert System",
        "tipe": "path_peminatan",
        "deskripsi": "Alur berjenjang kecerdasan buatan, pembelajaran mesin, hingga perancangan sistem pakar berbasis pengetahuan.",
        "tahapan": [
            {
                "semester": "Semester 5",
                "mata_kuliah": "Artificial Intelligence",
                "kode": "01070275",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 6",
                "mata_kuliah": "Machine Learning",
                "kode": "01070276",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 7",
                "mata_kuliah": "Expert System",
                "kode": "01070277",
                "sks": "3 SKS",
            },
        ],
        "catatan_krs": "Wajib diambil berurutan (Semester 5 → 6 → 7). Kuota kelas maksimal 40 mahasiswa.",
    },
    "Cloud Computing, Aplikasi Web & SIG": {
        "kode_pedoman": "P3",
        "jalur": "Path 3 · Cloud Computing, Aplikasi Web & SIG",
        "nama_peminatan": "Cloud Computing, Aplikasi Web & SIG",
        "tipe": "path_peminatan",
        "deskripsi": "Alur komputasi awan, pemrograman berbasis ekosistem cloud/web, dan Sistem Informasi Geografis (didukung pengalaman magang IT & MK Wajib Web/Mobile).",
        "tahapan": [
            {
                "semester": "Semester 5",
                "mata_kuliah": "Cloud Computing",
                "kode": "Path 3",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 6",
                "mata_kuliah": "Google Programming",
                "kode": "Path 3",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 7",
                "mata_kuliah": "Sistem Informasi Geografis",
                "kode": "Path 3",
                "sks": "3 SKS",
            },
        ],
        "catatan_krs": "Sesuai diagram Path resmi Prodi. Konfirmasi ketersediaan kelas Path 3 saat KRS dengan Dosen PA (didukung MK Wajib Web Lanjutan Smt 5 & Mobile Smt 6–7).",
    },
    "Multimedia & Aplikasi Interaktif": {
        "kode_pedoman": "P4",
        "jalur": "Path 4 · Multimedia & Aplikasi Interaktif",
        "nama_peminatan": "Multimedia & Aplikasi Interaktif",
        "tipe": "path_peminatan",
        "deskripsi": "Alur perancangan konten multimedia, media edukasi interaktif, hingga pengembangan aplikasi Augmented & Virtual Reality.",
        "tahapan": [
            {
                "semester": "Semester 5",
                "mata_kuliah": "Multimedia",
                "kode": "01070280",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 6",
                "mata_kuliah": "Aplikasi Edukasi Interaktif",
                "kode": "01070250",
                "sks": "3 SKS",
            },
            {
                "semester": "Semester 7",
                "mata_kuliah": "Augmented and Virtual Reality",
                "kode": "01070281",
                "sks": "3 SKS",
            },
        ],
        "catatan_krs": "Wajib diambil berurutan (Semester 5 → 6 → 7). Kuota kelas maksimal 40 mahasiswa.",
    },
}


def bangun_advisori_transisi(detail_nilai, trace, gap_analysis):
    """
    Menyusun advisori khusus bagi mahasiswa Semester 5+ yang sudah memilih jalur
    Mata Kuliah Peminatan, dengan 3 Strategi Aman yang ringkas dan mudah dipahami.
    """
    detail_nilai = detail_nilai or {}
    trace = trace or {}
    gap_analysis = gap_analysis or []

    jalur_raw = str(detail_nilai.get("status_mkp_berjalan") or "").strip()
    if not jalur_raw:
        return {"aktif": False, "mode": "nonaktif"}

    jalur_tampil = normalkan_istilah_teks(jalur_raw)
    peminatan_berjalan = PETA_PATH_KE_PEMINATAN.get(jalur_raw) or PETA_PATH_KE_PEMINATAN.get(jalur_tampil, "")
    ingin_transisi = str(detail_nilai.get("ingin_transisi_skripsi", "0")) == "1"

    kandidat = [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])]
    peminatan_terdekat = (
        normalkan_istilah_teks(gap_analysis[0]["peminatan"])
        if gap_analysis else "peminatan pilihanmu"
    )
    jalur_cocok = bool(peminatan_berjalan) and (peminatan_berjalan in kandidat)

    if jalur_cocok and not ingin_transisi:
        return {
            "aktif": True,
            "mode": "selaras",
            "jalur_berjalan": jalur_tampil,
            "peminatan_berjalan": peminatan_berjalan,
            "judul": "Jalur Mata Kuliah Peminatanmu Sudah Selaras",
            "ringkasan": (
                f"Transkrip Nilaimu sudah mendukung {jalur_tampil}. Lanjutkan alur Semester 5 → 6 → 7 sesuai Path resmi Prodi."
            ),
            "opsi": [],
        }

    target_minat = (
        ", ".join(k for k in kandidat if k != peminatan_berjalan) or (kandidat[0] if kandidat else peminatan_terdekat)
    )

    opsi_3_strategi = [
        {
            "kode": "1",
            "badge": "Paling Aman",
            "judul": "Tuntaskan Path Berjalan + Skripsi Hybrid",
            "deskripsi": (
                f"Selesaikan alur {jalur_tampil} (Smt 5–7) agar lulus tepat waktu, lalu gabungkan dengan minat {target_minat} di topik skripsimu."
            ),
        },
        {
            "kode": "2",
            "badge": "Lintas Jalur",
            "judul": "Pivot Topik Skripsi ke Pengembangan Aplikasi Wajib Prodi",
            "deskripsi": (
                "Angkat topik sistem informasi berbasis web atau mobile yang ditopang mata kuliah wajib Prodi dengan persetujuan Dosen PA."
            ),
        },
        {
            "kode": "3",
            "badge": "Masa Revisi KRS",
            "judul": "Ajukan Penyesuaian Path di Periode Revisi KRS",
            "deskripsi": (
                "Jika masih di awal Semester 5 dan kuota kelas tersedia (maks. 40 orang), konsultasikan pindah jalur bersama Dosen PA sebelum KRS disahkan."
            ),
        },
    ]

    return {
        "aktif": True,
        "mode": "transisi",
        "jalur_berjalan": jalur_tampil,
        "peminatan_berjalan": peminatan_berjalan,
        "judul": "3 Strategi Aman Transisi Semester 5+",
        "ringkasan": (
            f"Kamu sedang di {jalur_tampil} namun merasa kurang cocok. Pilih 1 opsi aman di bawah untuk dibahas bersama Dosen PA:"
        ),
        "opsi": opsi_3_strategi,
    }


def _pilih_peta_alur_relevan(data, advisori):
    """Memilih daftar alur Semester 5 -> 6 -> 7 yang paling relevan ditampilkan pada Tab Peta Mata Kuliah Peminatan."""
    status = str(data.get("status_keputusan") or "")
    hasil = normalkan_istilah_teks(data.get("hasil_keputusan") or "")
    trace = data.get("trace") or {}
    gap_analysis = data.get("gap_analysis") or []

    nama_urut = []

    def _tambah(nm):
        nm_clean = normalkan_istilah_teks(nm or "")
        if nm_clean in PETA_ALUR_RESMI and nm_clean not in nama_urut:
            nama_urut.append(nm_clean)

    if status == "rekomendasi_tunggal":
        _tambah(hasil)
    elif status == "konsultasi_konflik":
        for k in (trace.get("kandidat_peminatan") or []):
            _tambah(k)
    elif gap_analysis:
        _tambah(gap_analysis[0].get("peminatan"))

    jalur_aktif_nama = ""
    if advisori and advisori.get("aktif") and advisori.get("peminatan_berjalan"):
        jalur_aktif_nama = advisori["peminatan_berjalan"]
        _tambah(jalur_aktif_nama)

    hasil_peta = []
    for nm in nama_urut:
        item = dict(PETA_ALUR_RESMI[nm])
        item["sedang_ditempuh"] = (nm == jalur_aktif_nama and bool(jalur_aktif_nama))
        hasil_peta.append(item)

    return hasil_peta


def bangun_penjelasan_hasil(data, advisori):
    """
    Menyusun kartu penjelasan ringkas 'Apa Maksud Hasil Ini?', strategi/solusi yang enak dibaca,
    serta peta alur berpasangan Semester 5 -> 6 -> 7 dari Pedoman KRS Prodi SI.
    """
    status = str(data.get("status_keputusan") or "")
    hasil_keputusan = normalkan_istilah_teks(data.get("hasil_keputusan") or "")
    fakta = data.get("fakta") or {}
    trace = data.get("trace") or {}
    gap_analysis = data.get("gap_analysis") or []
    ipk = float(fakta.get("ipk", 0))
    kandidat = [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])]

    if status == "rekomendasi_tunggal":
        maksud = (
            f"Capaian Transkrip Nilaimu (IPK {ipk:.2f}) memenuhi seluruh syarat Pedoman Prodi secara tunggal pada "
            f"peminatan {hasil_keputusan}. Fondasi akademikmu sudah kuat untuk melanjutkannya hingga skripsi."
        )
    elif status == "konsultasi_konflik":
        daftar_k = ", ".join(kandidat) if kandidat else "lebih dari satu bidang peminatan"
        maksud = (
            f"Transkrip Nilaimu (IPK {ipk:.2f}) memenuhi syarat pada lebih dari satu peminatan sekaligus ({daftar_k}, Aturan P5). "
            "Pemilihan 1 peminatan final perlu disepakati bersama Dosen PA sesuai minat dan kesiapanmu."
        )
    elif status == "konsultasi_ipk":
        maksud = (
            f"IPK kumulatifmu ({ipk:.2f}) masih di bawah batas minimal 2,75 (Aturan P6). "
            "Penetapan peminatan ditangguhkan sementara agar kamu fokus memperbaiki nilai dan IPK bersama Dosen PA."
        )
    else:
        terdekat = normalkan_istilah_teks(gap_analysis[0]["peminatan"]) if gap_analysis else "peminatan tujuanmu"
        persen_dekat = gap_analysis[0]["persentase_pemenuhan"] if gap_analysis else 0
        maksud = (
            f"IPK-mu sudah mencapai {ipk:.2f}, namun masih ada syarat nilai mata kuliah prasyarat yang belum terpenuhi penuh. "
            f"Jalur terdekatmu saat ini adalah {terdekat} ({persen_dekat}% terpenuhi)."
        )

    peta_alur_list = _pilih_peta_alur_relevan(data, advisori)

    if advisori and advisori.get("aktif") and advisori.get("mode") == "transisi":
        return {
            "judul_maksud": "Apa Maksud Hasil Konsultasi Awalmu?",
            "penjelasan_maksud": maksud,
            "mode_strategi": "tiga_strategi",
            "judul_strategi": advisori["judul"],
            "ringkasan_strategi": advisori["ringkasan"],
            "strategi_list": advisori["opsi"],
            "peta_alur_list": peta_alur_list,
        }

    if status == "rekomendasi_tunggal":
        satu_solusi = {
            "kode": "Strategi Utama",
            "badge": "Siap Validasi Dosen PA",
            "judul": f"Ikuti Alur {hasil_keputusan} & Siapkan 2 Ide Topik Skripsi",
            "deskripsi": (
                f"Ambil rangkaian Mata Kuliah Peminatan {hasil_keputusan} secara berurutan (Semester 5 → 6 → 7), "
                "lalu bawa 2 ide topik skripsi saat bimbingan validasi dengan Dosen PA dan catat di Buku PA."
            ),
        }
    elif status == "konsultasi_konflik":
        satu_solusi = {
            "kode": "Strategi Utama",
            "badge": "Penyelesaian Aturan P5",
            "judul": "Pilih 1 Bidang Paling Diminati Lalu Kunci Bersama Dosen PA",
            "deskripsi": (
                f"Bandingkan alur Semester 5–7 dari kandidat yang kamu penuhi ({', '.join(kandidat)}) pada tab Peta di bawah, "
                "pilih bidang yang paling kamu kuasai, lalu ajukan penguncian peminatan final ke Dosen PA."
            ),
        }
    elif status == "konsultasi_ipk":
        satu_solusi = {
            "kode": "Strategi Utama",
            "badge": "Prioritas Pemulihan IPK (P6)",
            "judul": "Perbaiki Mata Kuliah Bernilai C/D/E Hingga IPK Minimal 2,75",
            "deskripsi": (
                "Temui Dosen PA untuk memprioritaskan perbaikan mata kuliah berbobot SKS besar pada KRS berikutnya. "
                "Setelah IPK mencapai 2,75, ulangi konsultasi di SIPEMINATAN untuk mengunci jalur peminatanmu."
            ),
        }
    else:
        terdekat = normalkan_istilah_teks(gap_analysis[0]["peminatan"]) if gap_analysis else "peminatan terdekat"
        kekurangan_utama = (
            normalkan_istilah_teks(gap_analysis[0]["kekurangan"][0])
            if (gap_analysis and gap_analysis[0].get("kekurangan"))
            else "mata kuliah prasyarat yang nilainya masih kurang"
        )
        satu_solusi = {
            "kode": "Strategi Utama",
            "badge": "Tutup Kekurangan Syarat",
            "judul": f"Lengkapi Syarat Terdekat Menuju {terdekat}",
            "deskripsi": (
                f"Fokus penuhi kekurangan utama pada {terdekat} ({kekurangan_utama}) atau diskusikan bukti pendukung "
                "(portofolio desain/pengalaman magang IT) bersama Dosen PA sebelum penetapan peminatan final."
            ),
        }

    return {
        "judul_maksud": "Apa Maksud Hasil Konsultasi Awalmu?",
        "penjelasan_maksud": maksud,
        "mode_strategi": "satu_solusi",
        "judul_strategi": "Strategi, Saran & Solusi untukmu",
        "ringkasan_strategi": "",
        "strategi_list": [satu_solusi],
        "peta_alur_list": peta_alur_list,
    }