from core.db import load_rules
from core.engine import KAMUS_ATRIBUT


def jalankan_pemeriksaan_statis(conn):
    """Memindai basis pengetahuan di MySQL untuk mendeteksi cacat struktural & anomali."""
    rules = load_rules(conn, only_active=False)

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT kode_pedoman, judul_singkat, kategori FROM pedoman ORDER BY kode_pedoman ASC")
    pedoman_list = cursor.fetchall()
    cursor.close()

    temuan = []
    pedoman_tercakup_aktif = set()
    prioritas_hard_gate = []
    prioritas_rekomendasi = []
    ada_conflict_rule_aktif = False

    for r in rules:
        kode = r["kode_aturan"]

        if not r["is_active"]:
            temuan.append({
                "tingkat": "WARNING",
                "kode_aturan": kode,
                "kategori": "Aturan Nonaktif",
                "pesan": f"Aturan {kode} ({r['nama_aturan']}) sedang berstatus NONAKTIF.",
                "dampak": f"Ketentuan pedoman {r['kode_pedoman']} tidak akan dievaluasi saat konsultasi.",
            })
        else:
            if r["kode_pedoman"]:
                pedoman_tercakup_aktif.add(r["kode_pedoman"])
            if r["tipe_aturan"] == "hard_gate":
                prioritas_hard_gate.append((kode, r["prioritas"]))
            elif r["tipe_aturan"] == "rekomendasi":
                prioritas_rekomendasi.append((kode, r["prioritas"]))
            elif r["tipe_aturan"] == "conflict_rule":
                ada_conflict_rule_aktif = True

        # 1. Cek kelengkapan referensi pedoman
        if not r["kode_pedoman"] or not r["judul_pedoman"]:
            temuan.append({
                "tingkat": "ERROR",
                "kode_aturan": kode,
                "kategori": "Keterlacakan Kosong",
                "pesan": f"Aturan {kode} tidak terhubung ke kode pedoman yang valid.",
                "dampak": "Kesimpulan dari aturan ini tidak dapat dilacak balik ke pedoman.",
            })

        # 2. Cek kelengkapan kondisi (kecuali aturan konflik sistem)
        if r["tipe_aturan"] != "conflict_rule" and len(r["kondisi"]) == 0:
            temuan.append({
                "tingkat": "ERROR",
                "kode_aturan": kode,
                "kategori": "Kondisi Kosong",
                "pesan": f"Aturan {kode} tidak memiliki satu pun kondisi syarat.",
                "dampak": "Aturan tidak akan pernah terpenuhi (dead rule).",
            })

        # 3. Cek validitas setiap kondisi terhadap Kamus Atribut & duplikasi
        kondisi_terlihat = set()
        for k in r["kondisi"]:
            atribut = k["atribut"]
            op = k["operator"]
            ambang = float(k["nilai_ambang"])

            if atribut not in KAMUS_ATRIBUT:
                temuan.append({
                    "tingkat": "ERROR",
                    "kode_aturan": kode,
                    "kategori": "Atribut Tidak Dikenal",
                    "pesan": f"Atribut '{atribut}' pada aturan {kode} tidak terdaftar di kamus atribut.",
                    "dampak": "Nilai atribut akan terbaca 0 secara diam-diam saat inferensi.",
                })
                continue

            spek = KAMUS_ATRIBUT[atribut]
            if ambang < spek["min"] or ambang > spek["max"]:
                temuan.append({
                    "tingkat": "ERROR",
                    "kode_aturan": kode,
                    "kategori": "Ambang di Luar Rentang",
                    "pesan": (
                        f"Nilai ambang {ambang} untuk '{atribut}' di aturan {kode} "
                        f"berada di luar rentang valid ({spek['min']} s.d. {spek['max']})."
                    ),
                    "dampak": "Syarat menjadi mustahil terpenuhi atau selalu terpenuhi.",
                })

            if spek["tipe"] == "boolean" and op not in ("==", "!="):
                temuan.append({
                    "tingkat": "ERROR",
                    "kode_aturan": kode,
                    "kategori": "Operator Tidak Cocok",
                    "pesan": f"Atribut boolean '{atribut}' di aturan {kode} memakai operator '{op}'.",
                    "dampak": "Perbandingan logika Ya/Tidak menjadi tidak akurat.",
                })

            kunci_duplikat = (atribut, op)
            if kunci_duplikat in kondisi_terlihat:
                temuan.append({
                    "tingkat": "WARNING",
                    "kode_aturan": kode,
                    "kategori": "Duplikasi Kondisi",
                    "pesan": f"Kondisi '{atribut} {op}' muncul lebih dari sekali pada aturan {kode}.",
                    "dampak": "Berpotensi menimbulkan redundansi atau kontradiksi syarat.",
                })
            kondisi_terlihat.add(kunci_duplikat)

    # 4. Cek urutan prioritas Hard Gate vs Rekomendasi
    if prioritas_hard_gate and prioritas_rekomendasi:
        min_rek = min(p for _, p in prioritas_rekomendasi)
        for kode_hg, p_hg in prioritas_hard_gate:
            if p_hg >= min_rek:
                temuan.append({
                    "tingkat": "ERROR",
                    "kode_aturan": kode_hg,
                    "kategori": "Urutan Prioritas Keliru",
                    "pesan": (
                        f"Aturan hard_gate {kode_hg} (prioritas {p_hg}) tidak lebih tinggi "
                        f"dari aturan rekomendasi (prioritas {min_rek})."
                    ),
                    "dampak": "Aturan prioritas P6 berisiko didahului oleh aturan peminatan.",
                })

    # 5. Cek keberadaan aturan resolusi konflik aktif (P5)
    if not ada_conflict_rule_aktif:
        temuan.append({
            "tingkat": "WARNING",
            "kode_aturan": "SISTEM",
            "kategori": "Resolusi Konflik Nonaktif",
            "pesan": "Tidak ada aturan bertipe 'conflict_rule' (P5) yang aktif.",
            "dampak": "Jika mahasiswa lolos >1 peminatan, sistem akan mengambil kecocokan pertama (first-match).",
        })

    # 6. Cek cakupan seluruh pedoman (P1-P6)
    for p in pedoman_list:
        if p["kode_pedoman"] not in pedoman_tercakup_aktif:
            temuan.append({
                "tingkat": "ERROR",
                "kode_aturan": "-",
                "kategori": "Pedoman Belum Tercakup",
                "pesan": f"Pedoman {p['kode_pedoman']} ({p['judul_singkat']}) belum memiliki aturan aktif.",
                "dampak": "Sistem tidak mematuhi seluruh ketentuan pedoman prodi.",
            })

    total_error = sum(1 for t in temuan if t["tingkat"] == "ERROR")
    total_warning = sum(1 for t in temuan if t["tingkat"] == "WARNING")

    if total_error > 0:
        status = "CACAT"
    elif total_warning > 0:
        status = "PERINGATAN"
    else:
        status = "SEHAT"

    return {
        "status_keseluruhan": status,
        "total_aturan": len(rules),
        "total_aturan_aktif": sum(1 for r in rules if r["is_active"]),
        "total_error": total_error,
        "total_warning": total_warning,
        "temuan": temuan,
    }