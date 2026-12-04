import os
from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

from core.terminology import normalkan_istilah_teks

load_dotenv()


def _daftar_model_kandidat():
    """Mengembalikan urutan model Gemini aktif untuk auto-fallback bila server sedang padat (503/429)."""
    model_utama = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()
    kandidat = [
        model_utama,
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
    ]
    unik = []
    for m in kandidat:
        if m and m not in unik:
            unik.append(m)
    return unik


def cek_status_gemini():
    if genai is None or types is None:
        return False, "Pustaka google-genai belum terpasang di server."
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False, "GEMINI_API_KEY belum diatur pada Environment Variables."
    return True, "Siap"


def bangun_quick_prompts(data, advisori=None):
    """Menyusun 3 topik cepat kontekstual tanpa singkatan MKP/KHS."""
    status = str(data.get("status_keputusan") or "")
    hasil = normalkan_istilah_teks(data.get("hasil_keputusan") or "")
    trace = data.get("trace") or {}
    kandidat = [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])]

    if advisori and advisori.get("aktif") and advisori.get("mode") == "transisi":
        return [
            "Berikan contoh ide judul skripsi hybrid yang aman untuk jalur saya saat ini",
            "Apa perbedaan strategi skripsi hybrid vs pivot ke pengembangan aplikasi wajib Prodi?",
            "Bagaimana cara menjelaskan rencana transisi topik skripsi ke Dosen PA?",
        ]

    if status == "rekomendasi_tunggal":
        return [
            f"Berikan 3 ide judul skripsi terbaru untuk peminatan {hasil}",
            f"Mata Kuliah Peminatan dan tools apa yang paling penting saya kuasai di {hasil}?",
            "Apa saja yang perlu saya siapkan sebelum bimbingan validasi dengan Dosen PA?",
        ]

    if status == "konsultasi_konflik":
        pil = " vs ".join(kandidat[:2]) if len(kandidat) >= 2 else "peminatan yang saya penuhi"
        return [
            f"Bantu saya membandingkan prospek skripsi antara {pil}",
            "Bagaimana cara memilih 1 peminatan final jika nilai saya bagus di lebih dari satu bidang?",
            "Poin apa yang sebaiknya saya tanyakan ke Dosen PA agar keputusan segera final?",
        ]

    if status == "konsultasi_ipk":
        return [
            "Bagaimana strategi paling efektif menaikkan IPK ke minimal 2,75 dalam 1–2 semester?",
            "Mata kuliah prasyarat mana yang sebaiknya saya prioritaskan untuk diperbaiki dari Transkrip Nilai saya?",
            "Apa yang perlu saya bawa saat berkonsultasi dengan Dosen PA terkait perbaikan nilai?",
        ]

    return [
        "Peminatan mana yang paling dekat dengan Transkrip Nilai saya dan apa kekurangannya?",
        "Bagaimana strategi tercepat melengkapi syarat nilai mata kuliah prasyarat saya?",
        "Bantu saya menyiapkan bahan diskusi untuk bimbingan dengan Dosen PA",
    ]


def kirim_pesan_gemini(pesan_user, data, advisori=None, riwayat_sebelumnya=None):
    """
    Mengirim percakapan teranonimisasi (tanpa Nama & NIM) ke Gemini API dengan
    auto-fallback multi-model dan pengaman ganda istilah resmi Prodi.
    """
    siap, pesan_status = cek_status_gemini()
    if not siap:
        return {"sukses": False, "pesan": pesan_status}

    fakta = data.get("fakta") or {}
    trace = data.get("trace") or {}
    gap_list = data.get("gap_analysis") or []
    hasil_keputusan = normalkan_istilah_teks(data.get("hasil_keputusan") or "-")
    kandidat = [normalkan_istilah_teks(k) for k in (trace.get("kandidat_peminatan") or [])]

    ringkas_gap = []
    for g in gap_list[:4]:
        nm = normalkan_istilah_teks(g.get("peminatan", ""))
        persen = g.get("persentase_pemenuhan", 0)
        kur = "; ".join(normalkan_istilah_teks(x) for x in (g.get("kekurangan") or [])[:2])
        ringkas_gap.append(f"- {nm}: {persen}%" + (f" (Kekurangan: {kur})" if kur else " (Terpenuhi)"))

    konteks_transisi = ""
    if advisori and advisori.get("aktif"):
        konteks_transisi = (
            f"\nSTATUS JALUR SEMESTER 5+: Sedang mengambil {normalkan_istilah_teks(advisori.get('jalur_berjalan', '-'))} "
            f"(Mode: {advisori.get('mode', '-')}). "
            f"Ringkasan Advisori: {normalkan_istilah_teks(advisori.get('ringkasan', ''))}"
        )

    punya_porto = "Ya" if int(fakta.get("portofolio_multimedia", 0) or 0) == 1 else "Tidak"
    punya_magang = "Ya" if int(fakta.get("magang_it", fakta.get("magang_tata_kelola", 0)) or 0) == 1 else "Tidak"

    system_prompt = f"""Anda adalah Asisten Akademik AI ramah dan profesional untuk Program Studi Sistem Informasi (UINSU) pada aplikasi SIPEMINATAN.

ATURAN ISTILAH WAJIB (SANGAT PENTING):
1. DILARANG KERAS menggunakan singkatan "MKP". Selalu tulis lengkap "Mata Kuliah Peminatan".
2. DILARANG KERAS menggunakan singkatan "KHS" atau "Kartu Hasil Studi". Selalu tulis "Transkrip Nilai".
3. Program Studi Sistem Informasi memiliki TEPAT 4 jalur resmi Mata Kuliah Peminatan (Semester 5 → 6 → 7):
   - Path 1: Data Analytics & Data Science (Big Data Analytics → Data Mining → Data Science)
   - Path 2: Artificial Intelligence & Expert System (Artificial Intelligence → Machine Learning → Expert System) — JANGAN pernah menyebut "Kecerdasan Buatan & Sistem Cerdas"
   - Path 3: Cloud Computing, Aplikasi Web & SIG (Cloud Computing → Google Programming → Sistem Informasi Geografis)
   - Path 4: Multimedia & Aplikasi Interaktif (Multimedia → Aplikasi Edukasi Interaktif → Augmented and Virtual Reality)
4. Gunakan Bahasa Indonesia yang sopan, terstruktur, ringkas (maksimal 3-4 paragraf/poin padat), dan hindari simbol LaTeX seperti $.
5. Hormati keputusan sistem pakar dan tekankan bahwa penetapan resmi tetap bersama Dosen PA dan Kaprodi.

PROFIL AKADEMIK MAHASISWA (TERANONIMISASI):
- Semester: Semester {data.get('semester', '-')}
- IPK: {float(fakta.get('ipk', 0)):.2f}
- Rata-rata Rumpun Data: {float(fakta.get('rata_data', 0)):.2f}
- Rata-rata Algoritma & AI: {float(fakta.get('rata_algoritma_ai', 0)):.2f}
- Rata-rata RPL, Web & Cloud: {float(fakta.get('rata_rpl_cloud', 0)):.2f}
- Nilai IMK: {float(fakta.get('nilai_imk', 0)):.2f}
- Portofolio Desain/Multimedia: {punya_porto}
- Pengalaman Magang di Perusahaan/Bidang IT: {punya_magang}
- Hasil Sistem Pakar: {hasil_keputusan}
- Status Keputusan: {data.get('status_keputusan', '-')}
- Kandidat Peminatan Terpenuhi: {', '.join(kandidat) if kandidat else 'Belum ada'}
- Analisis Kesiapan (Gap Analysis):
{chr(10).join(ringkas_gap)}{konteks_transisi}"""

    contents = []
    for msg in (riwayat_sebelumnya or [])[-12:]:
        role = "user" if msg["pengirim"] == "mahasiswa" else "model"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=str(msg["pesan"]))]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=str(pesan_user))]))

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    client = genai.Client(api_key=api_key)
    err_detail = []

    for model_name in _daftar_model_kandidat():
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.45,
                    max_output_tokens=900,
                ),
            )
            teks = str(response.text or "").strip()
            if teks:
                teks_bersih = normalkan_istilah_teks(teks)
                return {"sukses": True, "balasan": teks_bersih, "model": model_name}
        except Exception as e:
            err_str = str(e)
            err_detail.append(f"{model_name}: {err_str[:90]}")
            if "API_KEY_INVALID" in err_str or "401" in err_str or "403" in err_str:
                return {
                    "sukses": False,
                    "pesan": "API Key Gemini tidak valid atau ditolak. Periksa kembali GEMINI_API_KEY di Environment Variables Vercel.",
                }
            continue

    gabung_err = " | ".join(err_detail)
    if "429" in gabung_err or "RESOURCE_EXHAUSTED" in gabung_err:
        pesan_err = "Kuota permintaan gratis Gemini API sementara penuh. Tunggu 1 menit lalu coba lagi."
    elif "503" in gabung_err or "UNAVAILABLE" in gabung_err:
        pesan_err = "Server Gemini API sedang padat sementara pada semua model cadangan. Coba kirim ulang beberapa detik lagi."
    else:
        pesan_err = f"Asisten AI gagal merespons ({gabung_err[:240]})."

    return {"sukses": False, "pesan": pesan_err}