import json
import os
import re
from functools import wraps
from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from core.advisori import bangun_advisori_transisi, bangun_penjelasan_hasil
from core.chat_analyzer import KATEGORI_KENDALA, TINGKAT_URGENSI
from core.chatbot import bangun_quick_prompts, cek_status_gemini, kirim_pesan_gemini
from core.db import get_db_connection, load_rules, parse_json_field
from core.engine import (
    KAMUS_ATRIBUT,
    PETA_KURIKULUM,
    SKALA_HURUF_KHS,
    hitung_fakta_dari_huruf,
    jalankan_inferensi,
)
from core.pa_service import (
    PILIHAN_PEMINATAN_FINAL,
    STATUS_BIMBINGAN_META,
    ambil_daftar_bimbingan_pa,
    ambil_detail_bimbingan_pa,
    ambil_info_pa_mahasiswa,
    ambil_laporan_bimbingan_pa,
    ambil_profil_pa,
    ambil_transkrip_untuk_pa,
    analisis_chat_mikro_untuk_pa,
    bangun_data_dashboard_pa,
    bangun_link_wa_pa,
    simpan_validasi_pa,
)
from core.pdf_parser import ekstrak_transkrip_pdf
from core.reports import (
    ambil_daftar_angkatan,
    ambil_daftar_pa_aktif,
    ambil_laporan_bimbingan,
    ambil_laporan_konsultasi,
    ambil_laporan_percakapan,
    ambil_transkrip_sesi,
    ekspor_laporan,
    ekspor_laporan_pa,
    jalankan_analisis_kolektif,
)
from core.static_checker import jalankan_pemeriksaan_statis
from core.student_importer import (
    buat_template_excel_mahasiswa,
    pratinjau_impor_mahasiswa,
    simpan_impor_mahasiswa,
)
from core.terminology import PILIHAN_JALUR_PEMINATAN, normalkan_istilah_teks
from core.test_runner import bangun_matriks_keterlacakan, jalankan_uji_regresi

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv(
    "SECRET_KEY", "kunci-rahasia-peminatan-skripsi-kelompok-4-uinsu"
)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # Batas upload dokumen: 10 MB

# 10 Mata Kuliah Prasyarat Inti untuk 4 Jalur Resmi Mata Kuliah Peminatan (Path 1–4)
KOLOM_MK_KHS = (
    "matematika_diskrit", "algoritma_pemrograman", "struktur_data",
    "sistem_basis_data", "sistem_operasi", "statistika",
    "imk", "apsi", "pbwb", "pbo",
)

PILIHAN_MKP_BERJALAN = PILIHAN_JALUR_PEMINATAN


# ==========================================================
# DECORATOR PROTEKSI SESI 3 PERAN
# ==========================================================
def login_mahasiswa_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "mahasiswa_id" not in session:
            flash("Silakan login menggunakan akun Mahasiswa terlebih dahulu.", "warning")
            return redirect(url_for("login_page", tab="mahasiswa"))
        return f(*args, **kwargs)
    return decorated


def login_dosen_pa_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "dosen_pa_id" not in session:
            flash("Silakan login menggunakan akun Dosen PA terlebih dahulu.", "warning")
            return redirect(url_for("login_page", tab="dosen_pa"))
        return f(*args, **kwargs)
    return decorated


def login_admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "admin_id" not in session:
            flash("Silakan login menggunakan akun Admin terlebih dahulu.", "warning")
            return redirect(url_for("login_page", tab="admin"))
        return f(*args, **kwargs)
    return decorated


# ==========================================================
# AUTENTIKASI 3 PERAN (LOGIN, REGISTRASI MAHASISWA & LOGOUT)
# ==========================================================
@app.route("/")
def login_page():
    tab = request.args.get("tab")
    if "mahasiswa_id" in session and tab not in ("admin", "dosen_pa"):
        return redirect(url_for("mahasiswa_dashboard"))
    if "dosen_pa_id" in session and tab not in ("mahasiswa", "admin"):
        return redirect(url_for("dosen_pa_dashboard"))
    if "admin_id" in session and tab not in ("mahasiswa", "dosen_pa"):
        return redirect(url_for("admin_dashboard"))

    active_tab = tab if tab in ("mahasiswa", "dosen_pa", "admin") else "mahasiswa"
    mhs_mode = request.args.get("mode", "login").strip()
    if mhs_mode not in ("login", "register"):
        mhs_mode = "login"

    conn = get_db_connection()
    daftar_pa = ambil_daftar_pa_aktif(conn)
    conn.close()

    return render_template(
        "login.html",
        active_tab=active_tab,
        mhs_mode=mhs_mode,
        daftar_pa=daftar_pa,
    )


@app.route("/login/mahasiswa", methods=["POST"])
def login_mahasiswa():
    nim = request.form.get("nim", "").strip()
    password = request.form.get("password", "")

    if not nim or not password:
        flash("NIM dan kata sandi wajib diisi.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mahasiswa WHERE nim = %s AND deleted_at IS NULL", (nim,))
    user = cursor.fetchone()
    cursor.close()
    conn.close()

    if not user or not check_password_hash(user["password_hash"], password):
        flash("NIM atau kata sandi salah. Belum punya akun? Klik Daftar Akun Baru di bawah.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="login"))

    session["mahasiswa_id"] = user["id"]
    session["mahasiswa_nim"] = user["nim"]
    session["mahasiswa_nama"] = user["nama_lengkap"]
    session["mahasiswa_angkatan"] = user.get("angkatan", 2024)
    session["mahasiswa_semester"] = user["semester"]
    flash(f"Selamat datang, {user['nama_lengkap']}!", "success")
    return redirect(url_for("mahasiswa_dashboard"))


@app.route("/register/mahasiswa", methods=["POST"])
def register_mahasiswa():
    nim = request.form.get("nim", "").strip()
    nama = request.form.get("nama_lengkap", "").strip()
    angkatan_raw = request.form.get("angkatan", "2024").strip()
    semester_raw = request.form.get("semester", "4").strip()
    pa_raw = request.form.get("dosen_pa_id", "").strip()
    password = request.form.get("password", "")
    konfirmasi = request.form.get("konfirmasi_password", "")

    if not nim or not nama or not password:
        flash("NIM, Nama Lengkap, dan Kata Sandi wajib diisi.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    if not re.fullmatch(r"[A-Za-z0-9._-]{5,25}", nim):
        flash("NIM harus terdiri dari 5–25 karakter huruf/angka tanpa spasi.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    if len(password) < 5:
        flash("Kata sandi minimal 5 karakter.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    if password != konfirmasi:
        flash("Konfirmasi kata sandi tidak cocok.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    try:
        angkatan = int(angkatan_raw)
        semester = int(semester_raw)
    except ValueError:
        flash("Angkatan dan Semester harus berupa angka yang valid.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    if not (2018 <= angkatan <= 2030) or not (1 <= semester <= 14):
        flash("Angkatan harus di rentang 2018–2030 dan Semester di rentang 1–14.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT id, deleted_at FROM mahasiswa WHERE nim = %s", (nim,))
    existing = cursor.fetchone()
    if existing:
        cursor.close()
        conn.close()
        if existing["deleted_at"] is None:
            flash(f"NIM {nim} sudah terdaftar. Silakan langsung masuk dengan akunmu.", "warning")
            return redirect(url_for("login_page", tab="mahasiswa", mode="login"))
        flash(f"NIM {nim} sebelumnya pernah dinonaktifkan. Hubungi Admin Prodi untuk mengaktifkan ulang.", "error")
        return redirect(url_for("login_page", tab="mahasiswa", mode="register"))

    dosen_pa_id = None
    if pa_raw.isdigit():
        cursor.execute("SELECT id FROM dosen_pa WHERE id = %s AND deleted_at IS NULL", (int(pa_raw),))
        if cursor.fetchone():
            dosen_pa_id = int(pa_raw)

    cursor.execute("""
        INSERT INTO mahasiswa (nim, nama_lengkap, angkatan, semester, dosen_pa_id, password_hash)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (nim, nama, angkatan, semester, dosen_pa_id, generate_password_hash(password)))
    new_mhs_id = cursor.lastrowid
    conn.commit()
    cursor.close()
    conn.close()

    # Auto-login langsung ke Beranda Mahasiswa
    session["mahasiswa_id"] = new_mhs_id
    session["mahasiswa_nim"] = nim
    session["mahasiswa_nama"] = nama
    session["mahasiswa_angkatan"] = angkatan
    session["mahasiswa_semester"] = semester

    flash(f"Pendaftaran berhasil! Selamat datang di SIPEMINATAN, {nama}.", "success")
    return redirect(url_for("mahasiswa_dashboard"))


@app.route("/login/dosen-pa", methods=["POST"])
def login_dosen_pa():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not username or not password:
        flash("Username dan kata sandi Dosen PA wajib diisi.", "error")
        return redirect(url_for("login_page", tab="dosen_pa"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM dosen_pa WHERE username = %s AND deleted_at IS NULL", (username,))
    pa = cursor.fetchone()
    cursor.close()
    conn.close()

    if not pa or not check_password_hash(pa["password_hash"], password):
        flash("Username atau kata sandi Dosen PA tidak valid.", "error")
        return redirect(url_for("login_page", tab="dosen_pa"))

    session["dosen_pa_id"] = pa["id"]
    session["dosen_pa_username"] = pa["username"]
    session["dosen_pa_nama"] = pa["nama_lengkap"]
    flash(f"Selamat datang di Portal Dosen PA, {pa['nama_lengkap']}.", "success")
    return redirect(url_for("dosen_pa_dashboard"))


@app.route("/login/admin", methods=["POST"])
def login_admin():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not username or not password:
        flash("Username dan kata sandi Admin wajib diisi.", "error")
        return redirect(url_for("login_page", tab="admin"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM admins WHERE username = %s AND deleted_at IS NULL", (username,))
    admin = cursor.fetchone()
    cursor.close()
    conn.close()

    if not admin or not check_password_hash(admin["password_hash"], password):
        flash("Username atau kata sandi Admin tidak valid.", "error")
        return redirect(url_for("login_page", tab="admin"))

    session["admin_id"] = admin["id"]
    session["admin_username"] = admin["username"]
    session["admin_nama"] = admin["nama_lengkap"]
    flash(f"Berhasil masuk ke Panel Admin ({admin['nama_lengkap']}).", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/logout/mahasiswa")
def logout_mahasiswa():
    for k in ("mahasiswa_id", "mahasiswa_nim", "mahasiswa_nama", "mahasiswa_angkatan", "mahasiswa_semester"):
        session.pop(k, None)
    flash("Anda telah keluar dari sesi Mahasiswa.", "info")
    return redirect(url_for("login_page", tab="mahasiswa"))


@app.route("/logout/dosen-pa")
def logout_dosen_pa():
    for k in ("dosen_pa_id", "dosen_pa_username", "dosen_pa_nama"):
        session.pop(k, None)
    flash("Anda telah keluar dari Portal Dosen PA.", "info")
    return redirect(url_for("login_page", tab="dosen_pa"))


@app.route("/logout/admin")
def logout_admin():
    for k in ("admin_id", "admin_username", "admin_nama"):
        session.pop(k, None)
    flash("Anda telah keluar dari Panel Admin.", "info")
    return redirect(url_for("login_page", tab="admin"))


# ==========================================================
# PORTAL DOSEN PA (DASHBOARD TRIAGE, BIMBINGAN, VALIDASI, LAPORAN & PROFIL)
# ==========================================================
@app.route("/dosen-pa/dashboard")
@login_dosen_pa_required
def dosen_pa_dashboard():
    conn = get_db_connection()
    dash = bangun_data_dashboard_pa(conn, session["dosen_pa_id"])
    conn.close()
    return render_template("dosen_pa/dashboard.html", dash=dash)


@app.route("/dosen-pa/bimbingan")
@login_dosen_pa_required
def dosen_pa_bimbingan():
    conn = get_db_connection()
    daftar = ambil_daftar_bimbingan_pa(conn, session["dosen_pa_id"])
    conn.close()
    angkatan_list = sorted({m["angkatan"] for m in daftar if m.get("angkatan")}, reverse=True)
    return render_template(
        "dosen_pa/bimbingan.html",
        daftar=daftar,
        angkatan_list=angkatan_list,
        initial_status=request.args.get("status", "").strip(),
        initial_mendesak=request.args.get("filter_mendesak", "") == "1",
    )


@app.route("/dosen-pa/bimbingan/<int:mhs_id>")
@login_dosen_pa_required
def dosen_pa_detail(mhs_id):
    riwayat_id = request.args.get("riwayat_id", type=int)
    conn = get_db_connection()
    detail = ambil_detail_bimbingan_pa(conn, session["dosen_pa_id"], mhs_id, riwayat_id=riwayat_id)
    conn.close()
    if not detail:
        flash("Data mahasiswa tidak ditemukan atau bukan mahasiswa bimbingan Anda.", "error")
        return redirect(url_for("dosen_pa_bimbingan"))

    return render_template(
        "dosen_pa/detail.html",
        detail=detail,
        pilihan_peminatan=PILIHAN_PEMINATAN_FINAL,
    )


@app.route("/dosen-pa/bimbingan/<int:riwayat_id>/validasi", methods=["POST"])
@login_dosen_pa_required
def dosen_pa_simpan_validasi(riwayat_id):
    status_bimbingan = request.form.get("status_bimbingan", "menunggu_review").strip()
    peminatan_disetujui = request.form.get("peminatan_disetujui", "").strip()
    feedback_pa = request.form.get("feedback_pa", "").strip()

    conn = get_db_connection()
    hasil = simpan_validasi_pa(
        conn, session["dosen_pa_id"], riwayat_id, status_bimbingan, peminatan_disetujui, feedback_pa
    )
    conn.close()

    if hasil.get("sukses"):
        flash(hasil["pesan"], "success")
        return redirect(url_for("dosen_pa_detail", mhs_id=hasil["mahasiswa_id"], riwayat_id=riwayat_id))

    flash(hasil.get("pesan", "Gagal menyimpan validasi."), "error")
    return redirect(url_for("dosen_pa_bimbingan"))


@app.route("/dosen-pa/api/chat/<int:riwayat_id>/analisis", methods=["POST"])
@login_dosen_pa_required
def api_dosen_pa_analisis_chat(riwayat_id):
    conn = get_db_connection()
    res = analisis_chat_mikro_untuk_pa(conn, session["dosen_pa_id"], riwayat_id)
    conn.close()
    return jsonify(res), (200 if res.get("sukses") else 503)


@app.route("/dosen-pa/api/chat/<int:riwayat_id>/transkrip")
@login_dosen_pa_required
def api_dosen_pa_transkrip_chat(riwayat_id):
    conn = get_db_connection()
    data = ambil_transkrip_untuk_pa(conn, session["dosen_pa_id"], riwayat_id)
    conn.close()
    if not data:
        return jsonify({"sukses": False, "pesan": "Transkrip tidak ditemukan atau bukan bimbingan Anda."}), 404
    return jsonify({"sukses": True, "data": data})


@app.route("/dosen-pa/profil", methods=["GET", "POST"])
@login_dosen_pa_required
def dosen_pa_profil():
    conn = get_db_connection()
    if request.method == "POST":
        nama = request.form.get("nama_lengkap", "").strip()
        nidn = request.form.get("nidn", "").strip() or None
        kontak_wa = request.form.get("kontak_wa", "").strip() or None
        pw_lama = request.form.get("password_lama", "")
        pw_baru = request.form.get("password_baru", "")

        if not nama:
            conn.close()
            flash("Nama lengkap wajib diisi.", "error")
            return redirect(url_for("dosen_pa_profil"))

        cursor = conn.cursor(dictionary=True)
        if pw_baru:
            cursor.execute("SELECT password_hash FROM dosen_pa WHERE id = %s", (session["dosen_pa_id"],))
            row = cursor.fetchone()
            if not row or not check_password_hash(row["password_hash"], pw_lama):
                cursor.close()
                conn.close()
                flash("Kata sandi saat ini tidak cocok. Perubahan tidak disimpan.", "error")
                return redirect(url_for("dosen_pa_profil"))
            if len(pw_baru) < 5:
                cursor.close()
                conn.close()
                flash("Kata sandi baru minimal 5 karakter.", "error")
                return redirect(url_for("dosen_pa_profil"))

            cursor.execute("""
                UPDATE dosen_pa SET nama_lengkap = %s, nidn = %s, kontak_wa = %s, password_hash = %s
                WHERE id = %s AND deleted_at IS NULL
            """, (nama, nidn, kontak_wa, generate_password_hash(pw_baru), session["dosen_pa_id"]))
        else:
            cursor.execute("""
                UPDATE dosen_pa SET nama_lengkap = %s, nidn = %s, kontak_wa = %s
                WHERE id = %s AND deleted_at IS NULL
            """, (nama, nidn, kontak_wa, session["dosen_pa_id"]))

        conn.commit()
        cursor.close()
        session["dosen_pa_nama"] = nama
        conn.close()
        flash("Profil Dosen PA berhasil diperbarui.", "success")
        return redirect(url_for("dosen_pa_profil"))

    pa = ambil_profil_pa(conn, session["dosen_pa_id"])
    conn.close()
    return render_template("dosen_pa/profil.html", pa=pa)


@app.route("/dosen-pa/laporan")
@login_dosen_pa_required
def dosen_pa_laporan():
    filters = {
        "q": request.args.get("q", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "status_bimbingan": request.args.get("status_bimbingan", "").strip(),
    }
    conn = get_db_connection()
    rows, ringkasan, angkatan_list = ambil_laporan_bimbingan_pa(conn, session["dosen_pa_id"], filters)
    conn.close()
    export_params = {k: v for k, v in filters.items() if v}
    return render_template(
        "dosen_pa/laporan.html",
        rows=rows,
        ringkasan=ringkasan,
        filters=filters,
        angkatan_list=angkatan_list,
        export_params=export_params,
    )


@app.route("/dosen-pa/laporan/export/<fmt>")
@login_dosen_pa_required
def dosen_pa_laporan_export(fmt):
    if fmt not in ("pdf", "excel"):
        flash("Format ekspor tidak valid.", "error")
        return redirect(url_for("dosen_pa_laporan"))

    filters = {
        "q": request.args.get("q", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "status_bimbingan": request.args.get("status_bimbingan", "").strip(),
    }
    conn = get_db_connection()
    buf, filename, mimetype = ekspor_laporan_pa(conn, session["dosen_pa_id"], fmt, filters)
    conn.close()
    return send_file(buf, mimetype=mimetype, as_attachment=True, download_name=filename)


# ==========================================================
# PORTAL MAHASISWA
# ==========================================================
@app.route("/mahasiswa/dashboard")
@login_mahasiswa_required
def mahasiswa_dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.id, r.hasil_keputusan, r.status_keputusan, r.fakta_inferensi_json,
               r.trace_json, r.created_at,
               v.status_bimbingan, v.peminatan_disetujui, v.updated_at AS tgl_validasi
        FROM riwayat_konsultasi r
        LEFT JOIN validasi_bimbingan_pa v ON v.riwayat_konsultasi_id = r.id
        WHERE r.mahasiswa_id = %s
        ORDER BY r.created_at DESC
    """, (session["mahasiswa_id"],))
    riwayat = cursor.fetchall()
    cursor.close()

    info_pa = ambil_info_pa_mahasiswa(conn, session["mahasiswa_id"])
    conn.close()

    for r in riwayat:
        r["hasil_keputusan"] = normalkan_istilah_teks(r["hasil_keputusan"])
        if r.get("peminatan_disetujui"):
            r["peminatan_disetujui"] = normalkan_istilah_teks(r["peminatan_disetujui"])
        r["fakta"] = parse_json_field(r["fakta_inferensi_json"])
        r["trace"] = parse_json_field(r["trace_json"])

    konsultasi_terakhir = riwayat[0] if riwayat else None
    wa_link_pa = ""
    if info_pa and info_pa.get("kontak_wa"):
        wa_link_pa = bangun_link_wa_pa(
            info_pa["kontak_wa"],
            info_pa["nama_lengkap"],
            session.get("mahasiswa_nama", ""),
            session.get("mahasiswa_nim", ""),
            session.get("mahasiswa_semester", ""),
            hasil_keputusan=konsultasi_terakhir["hasil_keputusan"] if konsultasi_terakhir else None,
        )

    return render_template(
        "mahasiswa/dashboard.html",
        riwayat=riwayat,
        konsultasi_terakhir=konsultasi_terakhir,
        info_pa=info_pa,
        wa_link_pa=wa_link_pa,
        status_pa_meta=STATUS_BIMBINGAN_META,
    )


@app.route("/mahasiswa/profil", methods=["GET", "POST"])
@login_mahasiswa_required
def mahasiswa_profil():
    conn = get_db_connection()

    if request.method == "POST":
        nama = request.form.get("nama_lengkap", "").strip()
        angkatan_raw = request.form.get("angkatan", "2024").strip()
        semester_raw = request.form.get("semester", "4").strip()
        pa_raw = request.form.get("dosen_pa_id", "").strip()
        pw_lama = request.form.get("password_lama", "")
        pw_baru = request.form.get("password_baru", "")
        pw_konfirmasi = request.form.get("konfirmasi_password_baru", "")

        if not nama:
            conn.close()
            flash("Nama lengkap wajib diisi.", "error")
            return redirect(url_for("mahasiswa_profil"))

        try:
            angkatan = int(angkatan_raw)
            semester = int(semester_raw)
        except ValueError:
            conn.close()
            flash("Angkatan dan Semester harus berupa angka yang valid.", "error")
            return redirect(url_for("mahasiswa_profil"))

        if not (2018 <= angkatan <= 2030) or not (1 <= semester <= 14):
            conn.close()
            flash("Angkatan harus di rentang 2018–2030 dan Semester di rentang 1–14.", "error")
            return redirect(url_for("mahasiswa_profil"))

        cursor = conn.cursor(dictionary=True)

        dosen_pa_id = None
        if pa_raw.isdigit():
            cursor.execute("SELECT id FROM dosen_pa WHERE id = %s AND deleted_at IS NULL", (int(pa_raw),))
            if cursor.fetchone():
                dosen_pa_id = int(pa_raw)

        if pw_baru:
            cursor.execute(
                "SELECT password_hash FROM mahasiswa WHERE id = %s AND deleted_at IS NULL",
                (session["mahasiswa_id"],),
            )
            row = cursor.fetchone()
            if not row or not check_password_hash(row["password_hash"], pw_lama):
                cursor.close()
                conn.close()
                flash("Kata sandi saat ini tidak cocok. Perubahan tidak disimpan.", "error")
                return redirect(url_for("mahasiswa_profil"))
            if len(pw_baru) < 5:
                cursor.close()
                conn.close()
                flash("Kata sandi baru minimal 5 karakter.", "error")
                return redirect(url_for("mahasiswa_profil"))
            if pw_baru != pw_konfirmasi:
                cursor.close()
                conn.close()
                flash("Konfirmasi kata sandi baru tidak cocok.", "error")
                return redirect(url_for("mahasiswa_profil"))

            cursor.execute("""
                UPDATE mahasiswa
                SET nama_lengkap = %s, angkatan = %s, semester = %s, dosen_pa_id = %s, password_hash = %s
                WHERE id = %s AND deleted_at IS NULL
            """, (nama, angkatan, semester, dosen_pa_id, generate_password_hash(pw_baru), session["mahasiswa_id"]))
        else:
            cursor.execute("""
                UPDATE mahasiswa
                SET nama_lengkap = %s, angkatan = %s, semester = %s, dosen_pa_id = %s
                WHERE id = %s AND deleted_at IS NULL
            """, (nama, angkatan, semester, dosen_pa_id, session["mahasiswa_id"]))

        conn.commit()
        cursor.close()
        conn.close()

        # Sinkronkan sesi agar sidebar & beranda langsung terbarui
        session["mahasiswa_nama"] = nama
        session["mahasiswa_angkatan"] = angkatan
        session["mahasiswa_semester"] = semester

        flash("Profil mahasiswamu berhasil diperbarui.", "success")
        return redirect(url_for("mahasiswa_profil"))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.id, m.nim, m.nama_lengkap, m.angkatan, m.semester, m.dosen_pa_id, m.created_at,
               COUNT(r.id) AS total_konsultasi
        FROM mahasiswa m
        LEFT JOIN riwayat_konsultasi r ON r.mahasiswa_id = m.id
        WHERE m.id = %s AND m.deleted_at IS NULL
        GROUP BY m.id
    """, (session["mahasiswa_id"],))
    mhs = cursor.fetchone()
    cursor.close()

    daftar_pa = ambil_daftar_pa_aktif(conn)
    info_pa = ambil_info_pa_mahasiswa(conn, session["mahasiswa_id"])
    conn.close()

    if not mhs:
        flash("Data akun tidak ditemukan. Silakan login kembali.", "error")
        return redirect(url_for("logout_mahasiswa"))

    return render_template(
        "mahasiswa/profil.html",
        mhs=mhs,
        daftar_pa=daftar_pa,
        info_pa=info_pa,
    )


@app.route("/mahasiswa/api/parse-transkrip", methods=["POST"])
@login_mahasiswa_required
def api_parse_transkrip():
    if "file_transkrip" not in request.files:
        return jsonify({"sukses": False, "pesan": "Berkas PDF Transkrip Nilai belum dipilih."}), 400

    berkas = request.files["file_transkrip"]
    if not berkas or not berkas.filename:
        return jsonify({"sukses": False, "pesan": "Berkas PDF Transkrip Nilai belum dipilih."}), 400

    if not berkas.filename.lower().endswith(".pdf"):
        return jsonify({"sukses": False, "pesan": "Format berkas harus berupa PDF (.pdf)."}), 400

    file_bytes = berkas.read()
    if not file_bytes:
        return jsonify({"sukses": False, "pesan": "Berkas PDF kosong."}), 400

    hasil = ekstrak_transkrip_pdf(file_bytes)
    status_code = 200 if hasil.get("sukses") else 422
    return jsonify(hasil), status_code


@app.route("/mahasiswa/konsultasi", methods=["GET", "POST"])
@login_mahasiswa_required
def mahasiswa_konsultasi():
    if request.method == "POST":
        try:
            ipk = round(float(request.form.get("ipk", "")), 2)
        except ValueError:
            flash("IPK harus diisi dengan angka yang valid (contoh: 3.45).", "error")
            return redirect(url_for("mahasiswa_konsultasi"))

        if not (0.0 <= ipk <= 4.0):
            flash("IPK harus berada pada rentang 0,00 sampai 4,00.", "error")
            return redirect(url_for("mahasiswa_konsultasi"))

        detail_khs = {"ipk": ipk}
        for col in KOLOM_MK_KHS:
            huruf = request.form.get(col, "").strip().upper()
            if huruf not in SKALA_HURUF_KHS:
                flash("Pastikan seluruh 10 mata kuliah prasyarat dipilih huruf mutunya (A, B, C, D, atau E).", "error")
                return redirect(url_for("mahasiswa_konsultasi"))
            detail_khs[col] = huruf

        detail_khs["portofolio_multimedia"] = 1 if request.form.get("portofolio_multimedia") == "1" else 0
        detail_khs["magang_it"] = 1 if request.form.get("magang_it") == "1" else 0

        sumber_input = request.form.get("sumber_input", "manual_khs").strip()
        detail_khs["sumber_input"] = "pdf_transkrip" if sumber_input == "pdf_transkrip" else "manual_khs"

        status_mkp = normalkan_istilah_teks(request.form.get("status_mkp_berjalan", "").strip())
        if status_mkp in PILIHAN_MKP_BERJALAN:
            detail_khs["status_mkp_berjalan"] = status_mkp
            detail_khs["ingin_transisi_skripsi"] = 1 if request.form.get("ingin_transisi_skripsi") == "1" else 0
        else:
            detail_khs["status_mkp_berjalan"] = ""
            detail_khs["ingin_transisi_skripsi"] = 0

        fakta = hitung_fakta_dari_huruf(detail_khs)

        conn = get_db_connection()
        rules_aktif = load_rules(conn, only_active=True)
        hasil = jalankan_inferensi(fakta, rules_aktif, detail_nilai=detail_khs)

        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO riwayat_konsultasi (
                mahasiswa_id, detail_nilai_json, fakta_inferensi_json,
                hasil_keputusan, status_keputusan, trace_json, gap_analysis_json
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            session["mahasiswa_id"],
            json.dumps(detail_khs),
            json.dumps(fakta),
            normalkan_istilah_teks(hasil["hasil_keputusan"]),
            hasil["status_keputusan"],
            json.dumps(hasil["trace"]),
            json.dumps(hasil["gap_analysis"]),
        ))
        riwayat_id = cursor.lastrowid
        conn.commit()
        cursor.close()
        conn.close()

        flash("Konsultasi berhasil diproses. Berikut hasil rekomendasi, penjelasan strategi, dan peta Mata Kuliah Peminatanmu.", "success")
        return redirect(url_for("mahasiswa_hasil", riwayat_id=riwayat_id))

    return render_template(
        "mahasiswa/konsultasi.html",
        skala_khs=SKALA_HURUF_KHS,
        pilihan_mkp_berjalan=PILIHAN_MKP_BERJALAN,
    )


@app.route("/mahasiswa/hasil/<int:riwayat_id>")
@login_mahasiswa_required
def mahasiswa_hasil(riwayat_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.*, m.nim, m.nama_lengkap, m.angkatan, m.semester
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s AND r.mahasiswa_id = %s
    """, (riwayat_id, session["mahasiswa_id"]))
    data = cursor.fetchone()

    if not data:
        cursor.close()
        conn.close()
        flash("Data konsultasi tidak ditemukan.", "error")
        return redirect(url_for("mahasiswa_dashboard"))

    cursor.execute("""
        SELECT id, pengirim, pesan, created_at
        FROM riwayat_chat
        WHERE riwayat_konsultasi_id = %s
        ORDER BY id ASC
    """, (riwayat_id,))
    riwayat_chat = cursor.fetchall()

    cursor.execute("""
        SELECT v.status_bimbingan, v.peminatan_disetujui, v.feedback_pa, v.updated_at,
               d.nama_lengkap AS validator_nama, d.nidn AS validator_nidn, d.kontak_wa AS validator_wa
        FROM validasi_bimbingan_pa v
        JOIN dosen_pa d ON v.dosen_pa_id = d.id
        WHERE v.riwayat_konsultasi_id = %s
    """, (riwayat_id,))
    validasi_pa = cursor.fetchone()
    cursor.close()

    info_pa = ambil_info_pa_mahasiswa(conn, session["mahasiswa_id"])
    conn.close()

    data["hasil_keputusan"] = normalkan_istilah_teks(data["hasil_keputusan"])
    data["detail_nilai"] = parse_json_field(data["detail_nilai_json"]) or {}
    data["fakta"] = parse_json_field(data["fakta_inferensi_json"]) or {}
    data["trace"] = parse_json_field(data["trace_json"]) or {}
    data["gap_analysis"] = parse_json_field(data["gap_analysis_json"]) or []

    if data["trace"].get("kandidat_peminatan"):
        data["trace"]["kandidat_peminatan"] = [
            normalkan_istilah_teks(k) for k in data["trace"]["kandidat_peminatan"]
        ]
    if isinstance(data["trace"].get("tahap_3_resolusi"), dict) and data["trace"]["tahap_3_resolusi"].get("alasan"):
        data["trace"]["tahap_3_resolusi"]["alasan"] = normalkan_istilah_teks(
            data["trace"]["tahap_3_resolusi"]["alasan"]
        )
    for g in data["gap_analysis"]:
        g["peminatan"] = normalkan_istilah_teks(g.get("peminatan", ""))
        if g.get("kekurangan"):
            g["kekurangan"] = [normalkan_istilah_teks(x) for x in g["kekurangan"]]
    if validasi_pa and validasi_pa.get("peminatan_disetujui"):
        validasi_pa["peminatan_disetujui"] = normalkan_istilah_teks(validasi_pa["peminatan_disetujui"])

    advisori = bangun_advisori_transisi(data["detail_nilai"], data["trace"], data["gap_analysis"])
    penjelasan = bangun_penjelasan_hasil(data, advisori)
    quick_prompts = bangun_quick_prompts(data, advisori)
    gemini_siap, gemini_pesan = cek_status_gemini()

    pa_kontak = info_pa if (info_pa and info_pa.get("kontak_wa")) else None
    if not pa_kontak and validasi_pa and validasi_pa.get("validator_wa"):
        pa_kontak = {"kontak_wa": validasi_pa["validator_wa"], "nama_lengkap": validasi_pa["validator_nama"]}

    wa_link_pa = ""
    if pa_kontak:
        wa_link_pa = bangun_link_wa_pa(
            pa_kontak["kontak_wa"],
            pa_kontak["nama_lengkap"],
            data["nama_lengkap"],
            data["nim"],
            data["semester"],
            hasil_keputusan=data["hasil_keputusan"],
        )

    return render_template(
        "mahasiswa/hasil.html",
        data=data,
        peta_kurikulum=PETA_KURIKULUM,
        advisori=advisori,
        penjelasan=penjelasan,
        riwayat_chat=riwayat_chat,
        quick_prompts=quick_prompts,
        gemini_siap=gemini_siap,
        gemini_pesan=gemini_pesan,
        info_pa=info_pa,
        validasi_pa=validasi_pa,
        wa_link_pa=wa_link_pa,
        status_pa_meta=STATUS_BIMBINGAN_META,
    )


@app.route("/mahasiswa/api/chat/<int:riwayat_id>", methods=["POST"])
@login_mahasiswa_required
def api_chat_konsultasi(riwayat_id):
    payload = request.get_json(silent=True) or {}
    pesan_user = str(payload.get("pesan", "")).strip()

    if not pesan_user:
        return jsonify({"sukses": False, "pesan": "Pertanyaan tidak boleh kosong."}), 400
    if len(pesan_user) > 1000:
        return jsonify({"sukses": False, "pesan": "Pertanyaan maksimal 1000 karakter."}), 400

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.*, m.semester
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s AND r.mahasiswa_id = %s
    """, (riwayat_id, session["mahasiswa_id"]))
    data = cursor.fetchone()

    if not data:
        cursor.close()
        conn.close()
        return jsonify({"sukses": False, "pesan": "Sesi konsultasi tidak ditemukan."}), 404

    cursor.execute("""
        SELECT pengirim, pesan
        FROM riwayat_chat
        WHERE riwayat_konsultasi_id = %s
        ORDER BY id ASC
    """, (riwayat_id,))
    riwayat_lama = cursor.fetchall()

    data["hasil_keputusan"] = normalkan_istilah_teks(data["hasil_keputusan"])
    data["detail_nilai"] = parse_json_field(data["detail_nilai_json"]) or {}
    data["fakta"] = parse_json_field(data["fakta_inferensi_json"]) or {}
    data["trace"] = parse_json_field(data["trace_json"]) or {}
    data["gap_analysis"] = parse_json_field(data["gap_analysis_json"]) or []
    advisori = bangun_advisori_transisi(data["detail_nilai"], data["trace"], data["gap_analysis"])

    hasil_ai = kirim_pesan_gemini(pesan_user, data, advisori, riwayat_sebelumnya=riwayat_lama)

    if not hasil_ai.get("sukses"):
        cursor.close()
        conn.close()
        return jsonify(hasil_ai), 503

    cursor.execute(
        "INSERT INTO riwayat_chat (riwayat_konsultasi_id, pengirim, pesan) VALUES (%s, 'mahasiswa', %s)",
        (riwayat_id, pesan_user),
    )
    cursor.execute(
        "INSERT INTO riwayat_chat (riwayat_konsultasi_id, pengirim, pesan) VALUES (%s, 'asisten', %s)",
        (riwayat_id, hasil_ai["balasan"]),
    )
    conn.commit()
    cursor.close()
    conn.close()

    return jsonify({
        "sukses": True,
        "balasan": hasil_ai["balasan"],
        "model": hasil_ai.get("model", "gemini-flash-lite-latest"),
    })


@app.route("/mahasiswa/api/chat/<int:riwayat_id>/reset", methods=["POST"])
@login_mahasiswa_required
def api_chat_reset(riwayat_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT id FROM riwayat_konsultasi WHERE id = %s AND mahasiswa_id = %s",
        (riwayat_id, session["mahasiswa_id"]),
    )
    if not cursor.fetchone():
        cursor.close()
        conn.close()
        return jsonify({"sukses": False, "pesan": "Sesi tidak ditemukan."}), 404

    cursor.execute("DELETE FROM riwayat_chat WHERE riwayat_konsultasi_id = %s", (riwayat_id,))
    cursor.execute("DELETE FROM ringkasan_chat WHERE riwayat_konsultasi_id = %s", (riwayat_id,))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({"sukses": True})
# ==========================================================
# PANEL ADMIN PRODI & WORKBENCH PENGUJIAN (MODUL 11)
# ==========================================================
@app.route("/admin/dashboard")
@login_admin_required
def admin_dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT COUNT(*) AS total FROM mahasiswa WHERE deleted_at IS NULL")
    total_mahasiswa = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM riwayat_konsultasi")
    total_konsultasi = cursor.fetchone()["total"]

    cursor.execute("""
        SELECT hasil_keputusan, COUNT(*) AS jumlah
        FROM riwayat_konsultasi
        GROUP BY hasil_keputusan
        ORDER BY jumlah DESC
    """)
    distribusi_raw = cursor.fetchall()
    dist_agg = {}
    for row in distribusi_raw:
        lbl = normalkan_istilah_teks(row["hasil_keputusan"])
        dist_agg[lbl] = dist_agg.get(lbl, 0) + int(row["jumlah"] or 0)
    distribusi = sorted(
        [{"hasil_keputusan": k, "jumlah": v} for k, v in dist_agg.items()],
        key=lambda x: (-x["jumlah"], x["hasil_keputusan"]),
    )

    cursor.execute("""
        SELECT status_keputusan, COUNT(*) AS jumlah
        FROM riwayat_konsultasi
        GROUP BY status_keputusan
    """)
    distribusi_status = cursor.fetchall()

    cursor.execute("""
        SELECT r.id, m.nim, m.nama_lengkap, r.hasil_keputusan, r.status_keputusan, r.created_at
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        ORDER BY r.created_at DESC
        LIMIT 8
    """)
    konsultasi_terbaru = cursor.fetchall()
    for kt in konsultasi_terbaru:
        kt["hasil_keputusan"] = normalkan_istilah_teks(kt["hasil_keputusan"])
    cursor.close()

    statis = jalankan_pemeriksaan_statis(conn)
    uji = jalankan_uji_regresi(conn)
    conn.close()

    return render_template(
        "admin/dashboard.html",
        total_mahasiswa=total_mahasiswa,
        total_konsultasi=total_konsultasi,
        distribusi=distribusi,
        distribusi_status=distribusi_status,
        konsultasi_terbaru=konsultasi_terbaru,
        statis=statis,
        uji=uji,
    )


@app.route("/admin/monitoring")
@login_admin_required
def admin_monitoring():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    sql = """
        SELECT r.id, m.nim, m.nama_lengkap, m.angkatan, m.semester, r.hasil_keputusan,
               r.status_keputusan, r.detail_nilai_json, r.fakta_inferensi_json,
               r.trace_json, r.created_at
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE 1=1
    """
    params = []
    if q:
        sql += " AND (m.nim LIKE %s OR m.nama_lengkap LIKE %s OR r.hasil_keputusan LIKE %s)"
        like_q = f"%{q}%"
        params.extend([like_q, like_q, like_q])
    if status_filter:
        sql += " AND r.status_keputusan = %s"
        params.append(status_filter)

    sql += " ORDER BY r.created_at DESC"
    cursor.execute(sql, tuple(params))
    daftar = cursor.fetchall()
    cursor.close()
    conn.close()

    for row in daftar:
        row["hasil_keputusan"] = normalkan_istilah_teks(row["hasil_keputusan"])
        row["detail_nilai"] = parse_json_field(row["detail_nilai_json"])
        row["fakta"] = parse_json_field(row["fakta_inferensi_json"])
        row["trace"] = parse_json_field(row["trace_json"])

    return render_template(
        "admin/monitoring.html",
        daftar=daftar,
        q=q,
        status_filter=status_filter,
    )


@app.route("/admin/monitoring/<int:riwayat_id>")
@login_admin_required
def admin_monitoring_detail(riwayat_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT r.*, m.nim, m.nama_lengkap, m.angkatan, m.semester
        FROM riwayat_konsultasi r
        JOIN mahasiswa m ON r.mahasiswa_id = m.id
        WHERE r.id = %s
    """, (riwayat_id,))
    data = cursor.fetchone()
    cursor.close()
    conn.close()

    if not data:
        flash("Riwayat konsultasi tidak ditemukan.", "error")
        return redirect(url_for("admin_monitoring"))

    data["hasil_keputusan"] = normalkan_istilah_teks(data["hasil_keputusan"])
    data["detail_nilai"] = parse_json_field(data["detail_nilai_json"]) or {}
    data["fakta"] = parse_json_field(data["fakta_inferensi_json"]) or {}
    data["trace"] = parse_json_field(data["trace_json"]) or {}
    data["gap_analysis"] = parse_json_field(data["gap_analysis_json"]) or []
    for g in data["gap_analysis"]:
        g["peminatan"] = normalkan_istilah_teks(g.get("peminatan", ""))

    return render_template(
        "admin/monitoring_detail.html",
        data=data,
        peta_kurikulum=PETA_KURIKULUM,
    )


# --- KELOLA AKUN MAHASISWA + IMPOR MASSAL (KHUSUS ADMIN PRODI) ---
@app.route("/admin/mahasiswa")
@login_admin_required
def admin_mahasiswa():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.id, m.nim, m.nama_lengkap, m.angkatan, m.semester, m.dosen_pa_id, m.created_at,
               MAX(d.nama_lengkap) AS nama_dosen_pa,
               COUNT(r.id) AS total_konsultasi
        FROM mahasiswa m
        LEFT JOIN dosen_pa d ON m.dosen_pa_id = d.id AND d.deleted_at IS NULL
        LEFT JOIN riwayat_konsultasi r ON m.id = r.mahasiswa_id
        WHERE m.deleted_at IS NULL
        GROUP BY m.id
        ORDER BY m.angkatan DESC, m.nim ASC
    """)
    daftar_mhs = cursor.fetchall()

    cursor.execute("""
        SELECT id, username, nama_lengkap
        FROM dosen_pa
        WHERE deleted_at IS NULL
        ORDER BY nama_lengkap ASC
    """)
    daftar_pa = cursor.fetchall()
    cursor.close()
    conn.close()

    angkatan_list = sorted({m["angkatan"] for m in daftar_mhs if m.get("angkatan")}, reverse=True)
    return render_template(
        "admin/mahasiswa.html",
        daftar_mhs=daftar_mhs,
        daftar_pa=daftar_pa,
        angkatan_list=angkatan_list,
    )


@app.route("/admin/mahasiswa/tambah", methods=["POST"])
@login_admin_required
def admin_mahasiswa_tambah():
    nim = request.form.get("nim", "").strip()
    nama = request.form.get("nama_lengkap", "").strip()
    angkatan = request.form.get("angkatan", "2024").strip()
    semester = request.form.get("semester", "4").strip()
    pa_raw = request.form.get("dosen_pa_id", "").strip()
    dosen_pa_id = int(pa_raw) if pa_raw.isdigit() else None
    password = request.form.get("password", "").strip() or nim

    if not nim or not nama:
        flash("NIM dan Nama Lengkap wajib diisi.", "error")
        return redirect(url_for("admin_mahasiswa"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id, deleted_at FROM mahasiswa WHERE nim = %s", (nim,))
    ex = cursor.fetchone()
    if ex:
        cursor.close()
        conn.close()
        if ex["deleted_at"] is not None:
            flash(f"NIM {nim} pernah dinonaktifkan. Gunakan fitur Impor Massal (opsi Aktifkan Ulang).", "warning")
        else:
            flash(f"NIM {nim} sudah terdaftar di sistem.", "error")
        return redirect(url_for("admin_mahasiswa"))

    cursor.execute("""
        INSERT INTO mahasiswa (nim, nama_lengkap, angkatan, semester, dosen_pa_id, password_hash)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (nim, nama, int(angkatan), int(semester), dosen_pa_id, generate_password_hash(password)))
    conn.commit()
    cursor.close()
    conn.close()

    flash(f"Akun mahasiswa {nama} ({nim}, Angkatan {angkatan}) berhasil dibuat.", "success")
    return redirect(url_for("admin_mahasiswa"))


@app.route("/admin/mahasiswa/edit/<int:mhs_id>", methods=["POST"])
@login_admin_required
def admin_mahasiswa_edit(mhs_id):
    nama = request.form.get("nama_lengkap", "").strip()
    angkatan = int(request.form.get("angkatan", "2024"))
    semester = int(request.form.get("semester", "4"))
    pa_raw = request.form.get("dosen_pa_id", "").strip()
    dosen_pa_id = int(pa_raw) if pa_raw.isdigit() else None
    password_baru = request.form.get("password_baru", "").strip()

    conn = get_db_connection()
    cursor = conn.cursor()
    if password_baru:
        cursor.execute("""
            UPDATE mahasiswa
            SET nama_lengkap = %s, angkatan = %s, semester = %s, dosen_pa_id = %s, password_hash = %s
            WHERE id = %s AND deleted_at IS NULL
        """, (nama, angkatan, semester, dosen_pa_id, generate_password_hash(password_baru), mhs_id))
    else:
        cursor.execute("""
            UPDATE mahasiswa
            SET nama_lengkap = %s, angkatan = %s, semester = %s, dosen_pa_id = %s
            WHERE id = %s AND deleted_at IS NULL
        """, (nama, angkatan, semester, dosen_pa_id, mhs_id))
    conn.commit()
    cursor.close()
    conn.close()

    flash("Data mahasiswa berhasil diperbarui.", "success")
    return redirect(url_for("admin_mahasiswa"))


@app.route("/admin/mahasiswa/hapus/<int:mhs_id>", methods=["POST"])
@login_admin_required
def admin_mahasiswa_hapus(mhs_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE mahasiswa SET deleted_at = NOW() WHERE id = %s", (mhs_id,))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Akun mahasiswa berhasil dinonaktifkan (soft delete).", "info")
    return redirect(url_for("admin_mahasiswa"))


@app.route("/admin/mahasiswa/template-excel")
@login_admin_required
def admin_mahasiswa_template_excel():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT username, nama_lengkap FROM dosen_pa WHERE deleted_at IS NULL ORDER BY nama_lengkap ASC")
    daftar_pa = cursor.fetchall()
    cursor.close()
    conn.close()

    buf = buat_template_excel_mahasiswa(daftar_pa=daftar_pa)
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="Template_Impor_Mahasiswa_SIPEMINATAN.xlsx",
    )


@app.route("/admin/api/mahasiswa/import-preview", methods=["POST"])
@login_admin_required
def api_admin_mahasiswa_import_preview():
    if "file_dokumen" not in request.files:
        return jsonify({"sukses": False, "pesan": "File dokumen belum dipilih."}), 400

    berkas = request.files["file_dokumen"]
    if not berkas or not berkas.filename:
        return jsonify({"sukses": False, "pesan": "File dokumen belum dipilih."}), 400

    file_bytes = berkas.read()
    if not file_bytes:
        return jsonify({"sukses": False, "pesan": "File dokumen kosong."}), 400

    try:
        default_semester = int(request.form.get("default_semester", "4"))
    except ValueError:
        default_semester = 4

    default_angkatan = request.form.get("default_angkatan", "auto").strip()
    pa_def_raw = request.form.get("default_dosen_pa_id", "").strip()
    default_dosen_pa_id = int(pa_def_raw) if pa_def_raw.isdigit() else None
    timpa_default = request.form.get("timpa_default", "0") == "1"

    conn = get_db_connection()
    hasil = pratinjau_impor_mahasiswa(
        conn,
        filename=berkas.filename,
        file_bytes=file_bytes,
        default_semester=default_semester,
        default_angkatan=default_angkatan,
        default_dosen_pa_id=default_dosen_pa_id,
        timpa_default=timpa_default,
    )
    conn.close()

    status_code = 200 if hasil.get("sukses") else 422
    return jsonify(hasil), status_code


@app.route("/admin/api/mahasiswa/import-simpan", methods=["POST"])
@login_admin_required
def api_admin_mahasiswa_import_simpan():
    payload = request.get_json(silent=True) or {}
    rows = payload.get("rows") or []
    aksi_duplikat = payload.get("aksi_duplikat", "perbarui")
    if aksi_duplikat not in ("perbarui", "lewati"):
        aksi_duplikat = "perbarui"

    conn = get_db_connection()
    hasil = simpan_impor_mahasiswa(conn, rows, aksi_duplikat=aksi_duplikat)
    conn.close()

    if hasil.get("sukses"):
        flash(hasil["pesan"], "success")
        return jsonify(hasil), 200
    return jsonify(hasil), 400


# --- KELOLA DOSEN PA & PLOTTING MASSAL MAHASISWA (KHUSUS ADMIN PRODI) ---
@app.route("/admin/dosen-pa")
@login_admin_required
def admin_dosen_pa():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT d.id, d.username, d.nama_lengkap, d.nidn, d.kontak_wa, d.created_at,
               COUNT(m.id) AS total_bimbingan
        FROM dosen_pa d
        LEFT JOIN mahasiswa m ON m.dosen_pa_id = d.id AND m.deleted_at IS NULL
        WHERE d.deleted_at IS NULL
        GROUP BY d.id
        ORDER BY d.nama_lengkap ASC
    """)
    daftar_pa = cursor.fetchall()

    cursor.execute("""
        SELECT m.id, m.nim, m.nama_lengkap, m.angkatan, m.semester, m.dosen_pa_id,
               d.nama_lengkap AS nama_dosen_pa
        FROM mahasiswa m
        LEFT JOIN dosen_pa d ON m.dosen_pa_id = d.id AND d.deleted_at IS NULL
        WHERE m.deleted_at IS NULL
        ORDER BY (m.dosen_pa_id IS NOT NULL) ASC, m.angkatan DESC, m.nim ASC
    """)
    daftar_mhs = cursor.fetchall()
    cursor.close()
    conn.close()

    total_terplot = sum(1 for m in daftar_mhs if m["dosen_pa_id"])
    total_belum_plot = len(daftar_mhs) - total_terplot
    angkatan_list = sorted({m["angkatan"] for m in daftar_mhs if m.get("angkatan")}, reverse=True)

    return render_template(
        "admin/dosen_pa.html",
        daftar_pa=daftar_pa,
        daftar_mhs=daftar_mhs,
        total_terplot=total_terplot,
        total_belum_plot=total_belum_plot,
        angkatan_list=angkatan_list,
    )


@app.route("/admin/dosen-pa/tambah", methods=["POST"])
@login_admin_required
def admin_dosen_pa_tambah():
    username = request.form.get("username", "").strip().lower()
    nama = request.form.get("nama_lengkap", "").strip()
    nidn = request.form.get("nidn", "").strip() or None
    kontak_wa = request.form.get("kontak_wa", "").strip() or None
    password = request.form.get("password", "").strip()

    if not username or not nama or not password:
        flash("Username, Nama Lengkap, dan Kata Sandi wajib diisi.", "error")
        return redirect(url_for("admin_dosen_pa"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM dosen_pa WHERE username = %s", (username,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        flash(f"Username '{username}' sudah digunakan.", "error")
        return redirect(url_for("admin_dosen_pa"))

    cursor.execute("""
        INSERT INTO dosen_pa (username, nama_lengkap, nidn, kontak_wa, password_hash)
        VALUES (%s, %s, %s, %s, %s)
    """, (username, nama, nidn, kontak_wa, generate_password_hash(password)))
    conn.commit()
    cursor.close()
    conn.close()

    flash(f"Akun Dosen PA {nama} (@{username}) berhasil dibuat.", "success")
    return redirect(url_for("admin_dosen_pa"))


@app.route("/admin/dosen-pa/edit/<int:pa_id>", methods=["POST"])
@login_admin_required
def admin_dosen_pa_edit(pa_id):
    nama = request.form.get("nama_lengkap", "").strip()
    nidn = request.form.get("nidn", "").strip() or None
    kontak_wa = request.form.get("kontak_wa", "").strip() or None
    password_baru = request.form.get("password_baru", "").strip()

    conn = get_db_connection()
    cursor = conn.cursor()
    if password_baru:
        cursor.execute("""
            UPDATE dosen_pa
            SET nama_lengkap = %s, nidn = %s, kontak_wa = %s, password_hash = %s
            WHERE id = %s AND deleted_at IS NULL
        """, (nama, nidn, kontak_wa, generate_password_hash(password_baru), pa_id))
    else:
        cursor.execute("""
            UPDATE dosen_pa
            SET nama_lengkap = %s, nidn = %s, kontak_wa = %s
            WHERE id = %s AND deleted_at IS NULL
        """, (nama, nidn, kontak_wa, pa_id))
    conn.commit()
    cursor.close()
    conn.close()

    flash("Data Dosen PA berhasil diperbarui.", "success")
    return redirect(url_for("admin_dosen_pa"))


@app.route("/admin/dosen-pa/hapus/<int:pa_id>", methods=["POST"])
@login_admin_required
def admin_dosen_pa_hapus(pa_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE mahasiswa SET dosen_pa_id = NULL WHERE dosen_pa_id = %s", (pa_id,))
    cursor.execute("UPDATE dosen_pa SET deleted_at = NOW() WHERE id = %s", (pa_id,))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Akun Dosen PA berhasil dinonaktifkan dan mahasiswa bimbingannya telah dilepas.", "info")
    return redirect(url_for("admin_dosen_pa"))


@app.route("/admin/dosen-pa/plotting", methods=["POST"])
@login_admin_required
def admin_dosen_pa_plotting():
    mhs_ids = [int(x) for x in request.form.getlist("mahasiswa_ids[]") if x.isdigit()]
    target = request.form.get("target_pa_id", "").strip()

    if not mhs_ids:
        flash("Pilih minimal satu mahasiswa untuk di-plotting.", "warning")
        return redirect(url_for("admin_dosen_pa"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    placeholders = ",".join(["%s"] * len(mhs_ids))

    if target == "lepas":
        cursor.execute(
            f"UPDATE mahasiswa SET dosen_pa_id = NULL WHERE id IN ({placeholders}) AND deleted_at IS NULL",
            tuple(mhs_ids),
        )
        conn.commit()
        cursor.close()
        conn.close()
        flash(f"{len(mhs_ids)} mahasiswa berhasil dilepas dari plotting Dosen PA.", "info")
        return redirect(url_for("admin_dosen_pa"))

    if not target.isdigit():
        cursor.close()
        conn.close()
        flash("Target Dosen PA tidak valid.", "error")
        return redirect(url_for("admin_dosen_pa"))

    pa_id = int(target)
    cursor.execute("SELECT nama_lengkap FROM dosen_pa WHERE id = %s AND deleted_at IS NULL", (pa_id,))
    pa = cursor.fetchone()
    if not pa:
        cursor.close()
        conn.close()
        flash("Dosen PA tujuan tidak ditemukan.", "error")
        return redirect(url_for("admin_dosen_pa"))

    cursor.execute(
        f"UPDATE mahasiswa SET dosen_pa_id = %s WHERE id IN ({placeholders}) AND deleted_at IS NULL",
        tuple([pa_id] + mhs_ids),
    )
    conn.commit()
    cursor.close()
    conn.close()

    flash(f"{len(mhs_ids)} mahasiswa berhasil di-plotting ke {pa['nama_lengkap']}.", "success")
    return redirect(url_for("admin_dosen_pa"))


# --- GABUNGAN 1: ATURAN & KESEHATAN (KELOLA ATURAN + PEMERIKSAAN STATIS) ---
@app.route("/admin/aturan")
@login_admin_required
def admin_aturan():
    active_tab = request.args.get("tab", "aturan").strip()
    if active_tab not in ("aturan", "kesehatan"):
        active_tab = "aturan"

    conn = get_db_connection()
    rules = load_rules(conn, only_active=False)
    statis = jalankan_pemeriksaan_statis(conn)
    conn.close()
    return render_template(
        "admin/aturan.html",
        rules=rules,
        statis=statis,
        active_tab=active_tab,
    )


@app.route("/admin/pemeriksaan-statis")
@login_admin_required
def admin_statis():
    return redirect(url_for("admin_aturan", tab="kesehatan"))


@app.route("/admin/aturan/tambah", methods=["GET", "POST"])
@login_admin_required
def admin_aturan_tambah():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM pedoman ORDER BY kode_pedoman ASC")
    pedoman_list = cursor.fetchall()

    if request.method == "POST":
        kode_aturan = request.form.get("kode_aturan", "").strip().upper()
        kode_pedoman = request.form.get("kode_pedoman", "").strip()
        nama_aturan = normalkan_istilah_teks(request.form.get("nama_aturan", "").strip())
        tipe_aturan = request.form.get("tipe_aturan", "rekomendasi").strip()
        operator_logika = "SYSTEM" if tipe_aturan == "conflict_rule" else request.form.get("operator_logika", "AND")
        hasil_keputusan = normalkan_istilah_teks(request.form.get("hasil_keputusan", "").strip())
        prioritas = int(request.form.get("prioritas", "10"))

        cursor.execute("SELECT kode_aturan FROM aturan WHERE kode_aturan = %s", (kode_aturan,))
        if cursor.fetchone():
            cursor.close()
            conn.close()
            flash(f"Kode aturan {kode_aturan} sudah ada di database.", "error")
            return redirect(url_for("admin_aturan_tambah"))

        cursor.execute("""
            INSERT INTO aturan (
                kode_aturan, kode_pedoman, nama_aturan, tipe_aturan,
                operator_logika, hasil_keputusan, prioritas, is_active
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, 1)
        """, (kode_aturan, kode_pedoman, nama_aturan, tipe_aturan, operator_logika, hasil_keputusan, prioritas))

        if tipe_aturan != "conflict_rule":
            atribut_list = request.form.getlist("atribut[]")
            op_list = request.form.getlist("operator[]")
            ambang_list = request.form.getlist("nilai_ambang[]")
            for atr, op, amb in zip(atribut_list, op_list, ambang_list):
                if atr and op and amb != "":
                    label = KAMUS_ATRIBUT.get(atr, {}).get("label", atr)
                    cursor.execute("""
                        INSERT INTO kondisi_aturan (kode_aturan, atribut, label_atribut, operator, nilai_ambang)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (kode_aturan, atr, label, op, float(amb)))

        conn.commit()
        cursor.close()
        conn.close()
        flash(f"Aturan {kode_aturan} berhasil ditambahkan. Status kesehatan & validasi telah diperbarui.", "success")
        return redirect(url_for("admin_aturan"))

    cursor.close()
    conn.close()
    return render_template(
        "admin/aturan_form.html",
        mode="tambah",
        rule=None,
        pedoman_list=pedoman_list,
        kamus_atribut=KAMUS_ATRIBUT,
    )


@app.route("/admin/aturan/edit/<kode_aturan>", methods=["GET", "POST"])
@login_admin_required
def admin_aturan_edit(kode_aturan):
    conn = get_db_connection()
    rules = load_rules(conn, only_active=False)
    rule = next((r for r in rules if r["kode_aturan"] == kode_aturan), None)

    if not rule:
        conn.close()
        flash("Aturan tidak ditemukan.", "error")
        return redirect(url_for("admin_aturan"))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM pedoman ORDER BY kode_pedoman ASC")
    pedoman_list = cursor.fetchall()

    if request.method == "POST":
        kode_pedoman = request.form.get("kode_pedoman", "").strip()
        nama_aturan = normalkan_istilah_teks(request.form.get("nama_aturan", "").strip())
        tipe_aturan = request.form.get("tipe_aturan", "rekomendasi").strip()
        operator_logika = "SYSTEM" if tipe_aturan == "conflict_rule" else request.form.get("operator_logika", "AND")
        hasil_keputusan = normalkan_istilah_teks(request.form.get("hasil_keputusan", "").strip())
        prioritas = int(request.form.get("prioritas", "10"))

        cursor.execute("""
            UPDATE aturan
            SET kode_pedoman = %s, nama_aturan = %s, tipe_aturan = %s,
                operator_logika = %s, hasil_keputusan = %s, prioritas = %s
            WHERE kode_aturan = %s
        """, (kode_pedoman, nama_aturan, tipe_aturan, operator_logika, hasil_keputusan, prioritas, kode_aturan))

        cursor.execute("DELETE FROM kondisi_aturan WHERE kode_aturan = %s", (kode_aturan,))
        if tipe_aturan != "conflict_rule":
            atribut_list = request.form.getlist("atribut[]")
            op_list = request.form.getlist("operator[]")
            ambang_list = request.form.getlist("nilai_ambang[]")
            for atr, op, amb in zip(atribut_list, op_list, ambang_list):
                if atr and op and amb != "":
                    label = KAMUS_ATRIBUT.get(atr, {}).get("label", atr)
                    cursor.execute("""
                        INSERT INTO kondisi_aturan (kode_aturan, atribut, label_atribut, operator, nilai_ambang)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (kode_aturan, atr, label, op, float(amb)))

        conn.commit()
        cursor.close()
        conn.close()
        flash(f"Aturan {kode_aturan} berhasil diperbarui. Disarankan mengecek tab Kesehatan & Validasi.", "success")
        return redirect(url_for("admin_aturan"))

    cursor.close()
    conn.close()
    return render_template(
        "admin/aturan_form.html",
        mode="edit",
        rule=rule,
        pedoman_list=pedoman_list,
        kamus_atribut=KAMUS_ATRIBUT,
    )


@app.route("/admin/aturan/toggle/<kode_aturan>", methods=["POST"])
@login_admin_required
def admin_aturan_toggle(kode_aturan):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE aturan SET is_active = IF(is_active = 1, 0, 1)
        WHERE kode_aturan = %s AND deleted_at IS NULL
    """, (kode_aturan,))
    conn.commit()
    cursor.close()
    conn.close()
    flash(f"Status aktif aturan {kode_aturan} berhasil diubah.", "info")
    return redirect(url_for("admin_aturan"))


@app.route("/admin/aturan/hapus/<kode_aturan>", methods=["POST"])
@login_admin_required
def admin_aturan_hapus(kode_aturan):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE aturan SET deleted_at = NOW(), is_active = 0 WHERE kode_aturan = %s", (kode_aturan,))
    conn.commit()
    cursor.close()
    conn.close()
    flash(f"Aturan {kode_aturan} berhasil dihapus (soft delete).", "info")
    return redirect(url_for("admin_aturan"))


# --- GABUNGAN 2: VALIDASI & PETA PEDOMAN (UJI SKENARIO + RTM) ---
@app.route("/admin/pengujian")
@login_admin_required
def admin_pengujian():
    active_tab = request.args.get("tab", "skenario").strip()
    if active_tab not in ("skenario", "peta"):
        active_tab = "skenario"

    conn = get_db_connection()
    uji = jalankan_uji_regresi(conn)
    matriks = bangun_matriks_keterlacakan(conn, uji)
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT kode_pedoman, judul_singkat FROM pedoman ORDER BY kode_pedoman ASC")
    pedoman_list = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template(
        "admin/pengujian.html",
        uji=uji,
        matriks=matriks,
        pedoman_list=pedoman_list,
        active_tab=active_tab,
    )


@app.route("/admin/keterlacakan")
@login_admin_required
def admin_keterlacakan():
    return redirect(url_for("admin_pengujian", tab="peta"))


@app.route("/admin/pengujian/tambah", methods=["POST"])
@login_admin_required
def admin_pengujian_tambah():
    kode_uji = request.form.get("kode_uji", "").strip().upper()
    nama_skenario = normalkan_istilah_teks(request.form.get("nama_skenario", "").strip())
    kategori_uji = request.form.get("kategori_uji", "Skenario Kustom").strip()
    kode_pedoman = request.form.get("kode_pedoman_terkait", "P1").strip()
    expected = normalkan_istilah_teks(request.form.get("expected_keputusan", "").strip())
    catatan = normalkan_istilah_teks(request.form.get("catatan", "").strip())

    try:
        input_fakta = {
            "ipk": float(request.form.get("ipk", 3.20)),
            "rata_data": float(request.form.get("rata_data", 2.50)),
            "nilai_struktur_data": float(request.form.get("nilai_struktur_data", 2.00)),
            "rata_algoritma_ai": float(request.form.get("rata_algoritma_ai", 2.50)),
            "nilai_statistika": float(request.form.get("nilai_statistika", 2.00)),
            "rata_rpl_cloud": float(request.form.get("rata_rpl_cloud", 2.50)),
            "nilai_sistem_operasi": float(request.form.get("nilai_sistem_operasi", 2.00)),
            "nilai_imk": float(request.form.get("nilai_imk", 2.00)),
            "portofolio_multimedia": int(request.form.get("portofolio_multimedia", 0)),
            "magang_it": int(request.form.get("magang_it", 0)),
        }
    except ValueError:
        flash("Nilai input skenario uji harus berupa angka skala 0.00-4.00.", "error")
        return redirect(url_for("admin_pengujian"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT kode_uji FROM skenario_uji WHERE kode_uji = %s", (kode_uji,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        flash(f"Kode skenario {kode_uji} sudah terdaftar.", "error")
        return redirect(url_for("admin_pengujian"))

    cursor.execute("""
        INSERT INTO skenario_uji (
            kode_uji, nama_skenario, kategori_uji, kode_pedoman_terkait,
            input_json, expected_keputusan, catatan
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (kode_uji, nama_skenario, kategori_uji, kode_pedoman, json.dumps(input_fakta), expected, catatan))
    conn.commit()
    cursor.close()
    conn.close()

    flash(f"Skenario uji {kode_uji} berhasil ditambahkan dan langsung dieksekusi.", "success")
    return redirect(url_for("admin_pengujian"))


@app.route("/admin/pengujian/hapus/<kode_uji>", methods=["POST"])
@login_admin_required
def admin_pengujian_hapus(kode_uji):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE skenario_uji SET deleted_at = NOW() WHERE kode_uji = %s", (kode_uji,))
    conn.commit()
    cursor.close()
    conn.close()
    flash(f"Skenario uji {kode_uji} berhasil dihapus.", "info")
    return redirect(url_for("admin_pengujian"))


# ==========================================================
# PUSAT LAPORAN ADMIN (01 KONSULTASI, 02 BIMBINGAN, 03 PERCAKAPAN AI)
# ==========================================================
@app.route("/admin/laporan/konsultasi")
@login_admin_required
def admin_laporan_konsultasi():
    filters = {
        "q": request.args.get("q", "").strip(),
        "tgl_mulai": request.args.get("tgl_mulai", "").strip(),
        "tgl_selesai": request.args.get("tgl_selesai", "").strip(),
        "status": request.args.get("status", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "sumber": request.args.get("sumber", "").strip(),
    }
    conn = get_db_connection()
    rows, ringkasan = ambil_laporan_konsultasi(conn, filters)
    angkatan_list = ambil_daftar_angkatan(conn)
    conn.close()
    export_params = {k: v for k, v in filters.items() if v}
    return render_template(
        "admin/laporan_konsultasi.html",
        rows=rows,
        ringkasan=ringkasan,
        filters=filters,
        angkatan_list=angkatan_list,
        export_params=export_params,
    )


@app.route("/admin/laporan/bimbingan")
@login_admin_required
def admin_laporan_bimbingan():
    filters = {
        "q": request.args.get("q", "").strip(),
        "tgl_mulai": request.args.get("tgl_mulai", "").strip(),
        "tgl_selesai": request.args.get("tgl_selesai", "").strip(),
        "kategori": request.args.get("kategori", "").strip(),
        "dosen_pa_id": request.args.get("dosen_pa_id", "").strip(),
        "status_pa": request.args.get("status_pa", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "ipk_maks": request.args.get("ipk_maks", "").strip(),
    }
    conn = get_db_connection()
    rows, ringkasan = ambil_laporan_bimbingan(conn, filters)
    angkatan_list = ambil_daftar_angkatan(conn)
    daftar_pa = ambil_daftar_pa_aktif(conn)
    conn.close()
    export_params = {k: v for k, v in filters.items() if v}
    return render_template(
        "admin/laporan_bimbingan.html",
        rows=rows,
        ringkasan=ringkasan,
        filters=filters,
        angkatan_list=angkatan_list,
        daftar_pa=daftar_pa,
        export_params=export_params,
    )


@app.route("/admin/laporan/percakapan")
@login_admin_required
def admin_laporan_percakapan():
    filters = {
        "q": request.args.get("q", "").strip(),
        "tgl_mulai": request.args.get("tgl_mulai", "").strip(),
        "tgl_selesai": request.args.get("tgl_selesai", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "kategori": request.args.get("kategori", "").strip(),
        "urgensi": request.args.get("urgensi", "").strip(),
    }
    conn = get_db_connection()
    rows, agregat, ringkasan = ambil_laporan_percakapan(conn, filters)
    angkatan_list = ambil_daftar_angkatan(conn)
    conn.close()
    export_params = {k: v for k, v in filters.items() if v}
    gemini_siap, gemini_pesan = cek_status_gemini()
    return render_template(
        "admin/laporan_percakapan.html",
        rows=rows,
        agregat=agregat,
        ringkasan=ringkasan,
        filters=filters,
        angkatan_list=angkatan_list,
        export_params=export_params,
        kategori_list=KATEGORI_KENDALA,
        urgensi_list=TINGKAT_URGENSI,
        gemini_siap=gemini_siap,
        gemini_pesan=gemini_pesan,
    )


@app.route("/admin/api/laporan/percakapan/analisis", methods=["POST"])
@login_admin_required
def api_admin_analisis_percakapan():
    payload = request.get_json(silent=True) or {}
    filters = {
        "q": str(payload.get("q", "")).strip(),
        "tgl_mulai": str(payload.get("tgl_mulai", "")).strip(),
        "tgl_selesai": str(payload.get("tgl_selesai", "")).strip(),
        "angkatan": str(payload.get("angkatan", "")).strip(),
        "semester": str(payload.get("semester", "")).strip(),
        "kategori": str(payload.get("kategori", "")).strip(),
        "urgensi": str(payload.get("urgensi", "")).strip(),
    }
    conn = get_db_connection()
    hasil = jalankan_analisis_kolektif(conn, filters)
    conn.close()
    status_code = 200 if hasil.get("sukses") else 503
    return jsonify(hasil), status_code


@app.route("/admin/api/laporan/percakapan/<int:riwayat_id>/transkrip")
@login_admin_required
def api_admin_transkrip_chat(riwayat_id):
    conn = get_db_connection()
    data = ambil_transkrip_sesi(conn, riwayat_id)
    conn.close()
    if not data:
        return jsonify({"sukses": False, "pesan": "Transkrip sesi tidak ditemukan."}), 404
    return jsonify({"sukses": True, "data": data})


@app.route("/admin/laporan/<jenis>/export/<fmt>")
@login_admin_required
def admin_laporan_export(jenis, fmt):
    if jenis not in ("konsultasi", "bimbingan", "percakapan") or fmt not in ("pdf", "excel"):
        flash("Format atau jenis laporan tidak valid.", "error")
        return redirect(url_for("admin_laporan_konsultasi"))

    filters = {
        "q": request.args.get("q", "").strip(),
        "tgl_mulai": request.args.get("tgl_mulai", "").strip(),
        "tgl_selesai": request.args.get("tgl_selesai", "").strip(),
        "status": request.args.get("status", "").strip(),
        "kategori": request.args.get("kategori", "").strip(),
        "dosen_pa_id": request.args.get("dosen_pa_id", "").strip(),
        "status_pa": request.args.get("status_pa", "").strip(),
        "urgensi": request.args.get("urgensi", "").strip(),
        "angkatan": request.args.get("angkatan", "").strip(),
        "semester": request.args.get("semester", "").strip(),
        "sumber": request.args.get("sumber", "").strip(),
        "ipk_maks": request.args.get("ipk_maks", "").strip(),
    }

    conn = get_db_connection()
    buf, filename, mimetype = ekspor_laporan(
        conn, jenis, fmt, filters, nama_admin=session.get("admin_nama", "Admin Prodi")
    )
    conn.close()

    return send_file(
        buf,
        mimetype=mimetype,
        as_attachment=True,
        download_name=filename,
    )


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "true").lower() == "true")