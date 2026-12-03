import mysql.connector
from werkzeug.security import generate_password_hash

conn = mysql.connector.connect(
    host="localhost",
    user="root",
    password="",  # sesuaikan jika MySQL kamu memakai password
    database="db_peminatan_skripsi"
)
cursor = conn.cursor()

# 1. Akun Admin Demo (username: admin | password: admin123)
cursor.execute("""
    INSERT INTO admins (username, nama_lengkap, password_hash)
    VALUES (%s, %s, %s)
    ON DUPLICATE KEY UPDATE nama_lengkap = VALUES(nama_lengkap)
""", ("admin", "Administrator Prodi SI", generate_password_hash("admin123")))

# 2. Tiga Akun Mahasiswa Demo (password default semua: mhs123)
mahasiswa_demo = [
    ("0702242001", "Ahmad Fajar Pratama", 5, generate_password_hash("mhs123")),
    ("0702242002", "Siti Rahmawati", 6, generate_password_hash("mhs123")),
    ("0702242003", "Budi Santoso", 5, generate_password_hash("mhs123")),
]

cursor.executemany("""
    INSERT INTO mahasiswa (nim, nama_lengkap, semester, password_hash)
    VALUES (%s, %s, %s, %s)
    ON DUPLICATE KEY UPDATE nama_lengkap = VALUES(nama_lengkap)
""", mahasiswa_demo)

conn.commit()
cursor.close()
conn.close()
print("Sukses! 1 akun Admin dan 3 akun Mahasiswa demo berhasil dibuat.")