import json
import re

from core.chatbot import _daftar_model_kandidat, cek_status_gemini, genai, types
from core.terminology import normalkan_istilah_teks

KATEGORI_KENDALA = (
    "Bingung Memilih Peminatan",
    "Eksplorasi Judul Skripsi",
    "Kendala Nilai & IPK",
    "Transisi Mata Kuliah Peminatan Smt 5+",
    "Persiapan Bimbingan PA",
)

TINGKAT_URGENSI = ("Tinggi", "Sedang", "Rendah")


def _parse_json_ai(teks_mentah):
    bersih = str(teks_mentah or "").strip()
    bersih = re.sub(r"^```(?:json)?\s*", "", bersih, flags=re.IGNORECASE)
    bersih = re.sub(r"\s*```$", "", bersih)

    try:
        return json.loads(bersih)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", bersih)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


def _panggil_gemini_json(system_prompt, user_prompt, max_tokens=1200):
    siap, pesan_status = cek_status_gemini()
    if not siap:
        return {"sukses": False, "pesan": pesan_status}

    import os
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    client = genai.Client(api_key=api_key)
    daftar_model = _daftar_model_kandidat()
    err_terakhir = ""

    for model_name in daftar_model:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.25,
                    max_output_tokens=max_tokens,
                    response_mime_type="application/json",
                ),
            )
            data_json = _parse_json_ai(response.text)
            if isinstance(data_json, dict):
                return {"sukses": True, "data": data_json, "model": model_name}
        except Exception as e:
            err_terakhir = str(e)
            if "API_KEY_INVALID" in err_terakhir or "401" in err_terakhir or "403" in err_terakhir:
                return {
                    "sukses": False,
                    "pesan": "API Key Gemini tidak valid. Periksa kembali GEMINI_API_KEY pada berkas .env.",
                }
            continue

    if "503" in err_terakhir or "UNAVAILABLE" in err_terakhir:
        pesan_err = "Server Gemini API sedang padat sementara pada semua model cadangan. Coba ulangi beberapa detik lagi."
    elif "429" in err_terakhir or "RESOURCE_EXHAUSTED" in err_terakhir:
        pesan_err = "Kuota permintaan gratis Gemini API sementara penuh. Tunggu sebentar lalu coba lagi."
    else:
        pesan_err = f"Gagal memproses analisis AI ({err_terakhir[:130]})."

    return {"sukses": False, "pesan": pesan_err}


def _normalisasi_kategori(val):
    teks = str(val or "").strip().lower()
    for kat in KATEGORI_KENDALA:
        if kat.lower() == teks:
            return kat
    if "transisi" in teks or "mkp" in teks or "pindah" in teks or "mata kuliah peminatan" in teks:
        return "Transisi Mata Kuliah Peminatan Smt 5+"
    if "judul" in teks or "topik" in teks or "skripsi" in teks:
        return "Eksplorasi Judul Skripsi"
    if "ipk" in teks or "nilai" in teks or "ulang" in teks:
        return "Kendala Nilai & IPK"
    if "pa" in teks or "dosen" in teks or "bimbingan" in teks:
        return "Persiapan Bimbingan PA"
    return "Bingung Memilih Peminatan"


def _normalisasi_urgensi(val):
    teks = str(val or "").strip().lower()
    if "tinggi" in teks or "high" in teks or "kritis" in teks:
        return "Tinggi"
    if "rendah" in teks or "low" in teks:
        return "Rendah"
    return "Sedang"


def _bersihkan_list_teks(items, fallback_item):
    hasil = []
    if isinstance(items, list):
        for it in items:
            s = str(it or "").strip()
            if s:
                hasil.append(normalkan_istilah_teks(s))
    elif isinstance(items, str) and items.strip():
        for baris in items.splitlines():
            s = re.sub(r"^[\-\*\d\.\)\s]+", "", baris).strip()
            if s:
                hasil.append(normalkan_istilah_teks(s))
    return hasil if hasil else [normalkan_istilah_teks(fallback_item)]


def analisis_sesi_mikro(info_sesi, daftar_pesan):
    potongan_dialog = []
    for p in daftar_pesan[-24:]:
        peran = "Mahasiswa" if p["pengirim"] == "mahasiswa" else "Asisten AI"
        isi = str(p["pesan"] or "").strip()
        if len(isi) > 450:
            isi = isi[:450] + "..."
        potongan_dialog.append(f"{peran}: {isi}")

    system_prompt = (
        "Anda adalah analis akademik Prodi Sistem Informasi (4 jalur resmi: Data Analytics & Data Science, "
        "Artificial Intelligence & Expert System, Cloud Computing/Aplikasi Web & SIG, serta Multimedia & Aplikasi Interaktif). "
        "Tugas Anda mengklasifikasikan dan meringkas satu transkrip konsultasi chatbot mahasiswa secara objektif "
        "dalam Bahasa Indonesia. ATURAN ISTILAH: DILARANG menulis singkatan 'MKP' atau 'KHS'; "
        "selalu gunakan 'Mata Kuliah Peminatan', 'Transkrip Nilai', dan 'Artificial Intelligence & Expert System'. "
        "Jawab HANYA dalam format JSON valid tanpa teks tambahan."
    )

    user_prompt = f"""Analisis percakapan mahasiswa berikut (identitas disensor):
- Angkatan / Semester: Angkatan {info_sesi.get('angkatan', '-')} / Semester {info_sesi.get('semester', '-')}
- IPK: {float(info_sesi.get('ipk', 0)):.2f}
- Keputusan Sistem Pakar: {normalkan_istilah_teks(info_sesi.get('hasil_keputusan', '-'))}
- Status Keputusan: {info_sesi.get('status_keputusan', '-')}
- Jalur Mata Kuliah Peminatan Berjalan: {normalkan_istilah_teks(info_sesi.get('mkp_berjalan', '-'))}

TRANSKRIP PERCAKAPAN:
{chr(10).join(potongan_dialog)}

Kembalikan JSON dengan skema persis berikut:
{{
  "kategori_kendala": "Pilih TEPAT SATU dari: {', '.join(KATEGORI_KENDALA)}",
  "tingkat_urgensi": "Pilih TEPAT SATU dari: Tinggi, Sedang, Rendah",
  "intisari_singkat": "Ringkasan padat 2-3 kalimat mengenai pertanyaan utama, kecenderungan minat, dan kendala personal yang diungkapkan mahasiswa."
}}"""

    res = _panggil_gemini_json(system_prompt, user_prompt, max_tokens=450)
    if not res.get("sukses"):
        return res

    d = res["data"]
    intisari = str(d.get("intisari_singkat") or "Mahasiswa berdiskusi mengenai arah peminatan skripsi.").strip()
    return {
        "sukses": True,
        "kategori_kendala": _normalisasi_kategori(d.get("kategori_kendala")),
        "tingkat_urgensi": _normalisasi_urgensi(d.get("tingkat_urgensi")),
        "intisari_singkat": normalkan_istilah_teks(intisari),
        "model": res["model"],
    }


def analisis_kolektif_makro(daftar_sesi, filter_teks, statistik):
    blok_sesi = []
    for idx, s in enumerate(daftar_sesi[:60], start=1):
        blok_sesi.append(
            f"Sesi #{idx} | Angk {s.get('angkatan', '-')} | Smt {s['semester']} | IPK {s['ipk']:.2f} | "
            f"Keputusan Sistem: {normalkan_istilah_teks(s['hasil_keputusan'])} | "
            f"Jalur Peminatan Berjalan: {normalkan_istilah_teks(s['mkp_berjalan'])} | "
            f"Kategori: {s['kategori_kendala']} | Urgensi: {s['tingkat_urgensi']} | "
            f"Jml Pesan: {s['jumlah_pesan']}\n"
            f"Intisari: {normalkan_istilah_teks(s['intisari_singkat'])}"
        )

    sebaran_kat = ", ".join(
        f"{k}: {v} sesi" for k, v in (statistik.get("sebaran_kategori") or {}).items()
    ) or "-"
    sebaran_urg = ", ".join(
        f"{k}: {v} sesi" for k, v in (statistik.get("sebaran_urgensi") or {}).items()
    ) or "-"

    system_prompt = (
        "Anda adalah Konsultan Analitik Akademik Senior untuk Pengelola / Admin Program Studi "
        "Sistem Informasi (UINSU) yang mengelola 4 jalur resmi Mata Kuliah Peminatan (Path 1–4). "
        "Susun laporan sintesis kolektif berorientasi kebijakan Prodi. ATURAN ISTILAH WAJIB: "
        "DILARANG menggunakan singkatan 'MKP' atau 'KHS'; selalu tulis 'Mata Kuliah Peminatan', "
        "'Transkrip Nilai', dan 'Artificial Intelligence & Expert System'. "
        "Gunakan Bahasa Indonesia baku dan jawab HANYA dalam format JSON valid."
    )

    user_prompt = f"""Susun laporan analisis kolektif untuk Admin Prodi berdasarkan kumpulan sesi konsultasi chatbot mahasiswa berikut.

CAKUPAN FILTER LAPORAN: {normalkan_istilah_teks(filter_teks)}
TOTAL SESI TERFILTER: {len(daftar_sesi)} sesi percakapan
SEBARAN KATEGORI KENDALA: {sebaran_kat}
SEBARAN TINGKAT URGENSI: {sebaran_urg}

DATA INTISARI PERCAKAPAN (TERANONIMISASI):
{chr(10).join(blok_sesi)}

Kembalikan JSON dengan skema persis berikut:
{{
  "ringkasan_eksekutif": "Uraian komprehensif 2 sampai 3 paragraf (pisahkan antar paragraf dengan \\n\\n) yang merangkum dinamika pertanyaan dan tren minat skripsi pada kelompok filter ini.",
  "kesimpulan_pola": [
    "Poin kesimpulan akar masalah / pola dominan (3 sampai 5 poin padat berbasis data sesi di atas)"
  ],
  "solusi_prodi": [
    "Rekomendasi kebijakan, sosialisasi 4 jalur Mata Kuliah Peminatan, kuota kelas, atau perbaikan layanan Prodi (3 sampai 5 poin operasional)"
  ],
  "sorotan_prioritas": [
    "Catatan singkat pola kasus paling mendesak yang perlu segera ditindaklanjuti Prodi (2 sampai 4 poin)"
  ]
}}"""

    res = _panggil_gemini_json(system_prompt, user_prompt, max_tokens=1800)
    if not res.get("sukses"):
        return res

    d = res["data"]
    ringkasan = str(d.get("ringkasan_eksekutif") or "").strip()
    if not ringkasan:
        ringkasan = (
            f"Berdasarkan {len(daftar_sesi)} sesi percakapan chatbot pada cakupan ({filter_teks}), "
            "mahasiswa secara umum mendiskusikan kesesuaian 4 jalur Mata Kuliah Peminatan dan topik skripsi."
        )

    return {
        "sukses": True,
        "ringkasan_eksekutif": normalkan_istilah_teks(ringkasan),
        "kesimpulan_pola": _bersihkan_list_teks(
            d.get("kesimpulan_pola"),
            "Mahasiswa membutuhkan penjelasan konkret mengenai alur 4 jalur Mata Kuliah Peminatan Semester 5–7.",
        ),
        "solusi_prodi": _bersihkan_list_teks(
            d.get("solusi_prodi"),
            "Prodi disarankan menyelenggarakan sosialisasi pemetaan 4 jalur Mata Kuliah Peminatan sejak akhir Semester 4.",
        ),
        "sorotan_prioritas": _bersihkan_list_teks(
            d.get("sorotan_prioritas"),
            "Perlu pemantauan berkala pada mahasiswa dengan urgensi tinggi agar pengisian KRS tetap tepat waktu.",
        ),
        "model": res["model"],
    }