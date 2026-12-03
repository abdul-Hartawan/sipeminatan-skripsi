from core.db import get_db_connection, load_rules
from core.engine import hitung_fakta_dari_huruf, jalankan_inferensi
from core.static_checker import jalankan_pemeriksaan_statis
from core.test_runner import bangun_matriks_keterlacakan, jalankan_uji_regresi


def main():
    conn = get_db_connection()

    print("=" * 76)
    print("1. HASIL PEMERIKSAAN STATIS BASIS PENGETAHUAN (P1-P7)")
    print("=" * 76)
    statis = jalankan_pemeriksaan_statis(conn)
    print(f"Status : {statis['status_keseluruhan']}")
    print(f"Aturan : {statis['total_aturan_aktif']}/{statis['total_aturan']} aktif | "
          f"Error: {statis['total_error']} | Warning: {statis['total_warning']}")
    for t in statis["temuan"]:
        print(f"  [{t['tingkat']}] {t['kode_aturan']} - {t['pesan']}")

    print("\n" + "=" * 76)
    print("2. HASIL UJI SKENARIO (EXPECTED vs ACTUAL)")
    print("=" * 76)
    uji = jalankan_uji_regresi(conn)
    for row in uji["hasil_uji"]:
        print(f"{row['kode_uji']} | {row['status']:<5} | Exp: {row['expected']} | Act: {row['actual']}")
    print("-" * 76)
    print(f"Ringkasan: {uji['jumlah_lulus']}/{uji['total_skenario']} LULUS ({uji['persentase_lulus']}%)")

    print("\n" + "=" * 76)
    print("3. MATRIKS KETERLACAKAN (PEDOMAN <-> ATURAN <-> SKENARIO UJI)")
    print("=" * 76)
    matriks = bangun_matriks_keterlacakan(conn, uji)
    for m in matriks:
        aturan_str = ", ".join(a["kode_aturan"] for a in m["aturan"]) or "-"
        uji_str = ", ".join(u["kode_uji"] for u in m["skenario_uji"]) or "-"
        print(f"{m['kode_pedoman']} | Aturan: {aturan_str:<6} | Uji: {uji_str:<18} | {m['status_cakupan']}")

    print("\n" + "=" * 76)
    print("4. SIMULASI INPUT HURUF MUTU KHS (A-E) + GAP ANALYSIS")
    print("=" * 76)
    contoh_khs = {
        "ipk": 3.45,
        "matematika_diskrit": "B",
        "algoritma_pemrograman": "A",
        "struktur_data": "B",
        "sistem_basis_data": "B",
        "sistem_operasi": "A",
        "statistika": "B",
        "imk": "A",
        "apsi": "A",
        "pbwb": "A",
        "pbo": "B",          # rata_rpl_cloud = (4+3+4)/3 = 3.67 -> Lulus Path 3!
        "tata_kelola_ti": "B",
        "erp": "B",
        "portofolio_multimedia": 0,
        "magang_tata_kelola": 0,
    }
    fakta = hitung_fakta_dari_huruf(contoh_khs)
    rules = load_rules(conn, only_active=True)
    hasil = jalankan_inferensi(fakta, rules, detail_nilai=contoh_khs)

    print(f"Fakta KHS -> Data: {fakta['rata_data']} | Alg/AI: {fakta['rata_algoritma_ai']} | "
          f"RPL/Cloud: {fakta['rata_rpl_cloud']} | Tata Kelola: {fakta['rata_tata_kelola']}")
    print(f"Keputusan -> {hasil['hasil_keputusan']}")
    print("Gap Analysis:")
    for g in hasil["gap_analysis"]:
        print(f"  - {g['peminatan']} ({g['persentase_pemenuhan']}%)")
        for kur in g["kekurangan"]:
            print(f"      * {kur}")
        for sar in g["saran_mk"]:
            print(f"      * {sar}")

    conn.close()


if __name__ == "__main__":
    main()