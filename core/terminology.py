import re

PEMINATAN_AI_LAMA = "Kecerdasan Buatan & Sistem Cerdas"
PEMINATAN_AI_BARU = "Artificial Intelligence & Expert System"

PILIHAN_JALUR_PEMINATAN = (
    "Path 1: Data Analytics & Data Science",
    "Path 2: Artificial Intelligence & Expert System",
    "Path 3: Cloud Computing, Aplikasi Web & SIG",
    "Path 4: Multimedia & Aplikasi Interaktif",
)


def normalkan_istilah_teks(teks):
    """
    Memastikan teks tampilan & keluaran AI selalu bebas dari singkatan MKP/KHS
    serta menggunakan nama peminatan resmi 'Artificial Intelligence & Expert System'.
    """
    if teks is None:
        return ""
    s = str(teks)
    if not s:
        return s

    # 1. Nama peminatan resmi Path 2
    s = re.sub(
        r"Kecerdasan\s+Buatan\s*(?:&|dan)\s*Sistem\s+Cerdas",
        PEMINATAN_AI_BARU,
        s,
        flags=re.IGNORECASE,
    )

    # 2. Cegah pengulangan jika AI menulis "Mata Kuliah Pilihan (MKP)" atau "Kartu Hasil Studi (KHS)"
    s = re.sub(
        r"Mata\s+Kuliah\s+(?:Pilihan|Peminatan)\s*\(\s*MKP\s*\)",
        "Mata Kuliah Peminatan",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"(?:Kartu\s+Hasil\s+Studi|Transkrip\s+Nilai)\s*\(\s*KHS\s*\)",
        "Transkrip Nilai",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"Kartu\s+Hasil\s+Studi", "Transkrip Nilai", s, flags=re.IGNORECASE)

    # 3. Ganti kata utuh MKP & KHS (aman terhadap nama variabel snake_case seperti manual_khs)
    s = re.sub(r"(?<![A-Za-z0-9_])MKP(?![A-Za-z0-9_])", "Mata Kuliah Peminatan", s, flags=re.IGNORECASE)
    s = re.sub(r"(?<![A-Za-z0-9_])KHS(?![A-Za-z0-9_])", "Transkrip Nilai", s, flags=re.IGNORECASE)
    return s


def normalkan_daftar_teks(items):
    return [normalkan_istilah_teks(x) for x in (items or [])]