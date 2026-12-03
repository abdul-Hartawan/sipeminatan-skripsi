from core.db import load_rules, parse_json_field
from core.engine import jalankan_inferensi


def jalankan_uji_regresi(conn):
    """Menjalankan seluruh skenario uji di MySQL dan menyusun tabel Expected-Actual."""
    rules_aktif = load_rules(conn, only_active=True)

    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT kode_uji, nama_skenario, kategori_uji, kode_pedoman_terkait,
               input_json, expected_keputusan, catatan
        FROM skenario_uji
        WHERE deleted_at IS NULL
        ORDER BY kode_uji ASC
    """)
    skenario_list = cursor.fetchall()
    cursor.close()

    hasil_uji = []
    jumlah_lulus = 0

    for s in skenario_list:
        fakta = parse_json_field(s["input_json"])
        out = jalankan_inferensi(fakta, rules_aktif)

        actual = out["hasil_keputusan"]
        expected = s["expected_keputusan"]
        lulus = actual == expected
        if lulus:
            jumlah_lulus += 1

        hasil_uji.append({
            "kode_uji": s["kode_uji"],
            "nama_skenario": s["nama_skenario"],
            "kategori_uji": s["kategori_uji"],
            "kode_pedoman": s["kode_pedoman_terkait"],
            "input_fakta": fakta,
            "expected": expected,
            "actual": actual,
            "status": "LULUS" if lulus else "GAGAL",
            "lulus": lulus,
            "aturan_terpicu": out["trace"]["aturan_terpicu"],
            "pedoman_terpicu": out["trace"]["pedoman_terpicu"],
            "alasan": out["trace"]["tahap_3_resolusi"].get("alasan", ""),
            "catatan": s["catatan"],
            "trace": out["trace"],
        })

    total = len(hasil_uji)
    jumlah_gagal = total - jumlah_lulus
    persen_lulus = round((jumlah_lulus / total) * 100.0, 1) if total > 0 else 0.0

    return {
        "total_skenario": total,
        "jumlah_lulus": jumlah_lulus,
        "jumlah_gagal": jumlah_gagal,
        "persentase_lulus": persen_lulus,
        "hasil_uji": hasil_uji,
    }


def bangun_matriks_keterlacakan(conn, laporan_uji=None):
    """Menyusun Matriks Keterlacakan: Pedoman <-> Aturan <-> Skenario Uji."""
    if laporan_uji is None:
        laporan_uji = jalankan_uji_regresi(conn)

    rules = load_rules(conn, only_active=False)

    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT kode_pedoman, judul_singkat, isi_pedoman, kategori
        FROM pedoman
        ORDER BY kode_pedoman ASC
    """)
    pedoman_list = cursor.fetchall()
    cursor.close()

    aturan_by_pedoman = {}
    for r in rules:
        aturan_by_pedoman.setdefault(r["kode_pedoman"], []).append(r)

    uji_by_pedoman = {}
    for u in laporan_uji["hasil_uji"]:
        uji_by_pedoman.setdefault(u["kode_pedoman"], []).append(u)

    matriks = []
    for p in pedoman_list:
        kode_p = p["kode_pedoman"]
        daftar_aturan = aturan_by_pedoman.get(kode_p, [])
        daftar_uji = uji_by_pedoman.get(kode_p, [])

        aturan_aktif = [a for a in daftar_aturan if a["is_active"]]
        semua_uji_lulus = len(daftar_uji) > 0 and all(u["lulus"] for u in daftar_uji)

        if len(aturan_aktif) > 0 and semua_uji_lulus:
            status_cakupan = "TERVERIFIKASI PENUH"
        elif len(aturan_aktif) == 0:
            status_cakupan = "ATURAN TIDAK AKTIF"
        elif len(daftar_uji) == 0:
            status_cakupan = "BELUM ADA UJI"
        else:
            status_cakupan = "ADA UJI GAGAL"

        matriks.append({
            "kode_pedoman": kode_p,
            "judul_singkat": p["judul_singkat"],
            "isi_pedoman": p["isi_pedoman"],
            "kategori": p["kategori"],
            "aturan": [
                {
                    "kode_aturan": a["kode_aturan"],
                    "nama_aturan": a["nama_aturan"],
                    "tipe_aturan": a["tipe_aturan"],
                    "is_active": a["is_active"],
                }
                for a in daftar_aturan
            ],
            "skenario_uji": [
                {
                    "kode_uji": u["kode_uji"],
                    "nama_skenario": u["nama_skenario"],
                    "status": u["status"],
                }
                for u in daftar_uji
            ],
            "status_cakupan": status_cakupan,
        })

    return matriks