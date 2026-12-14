import io
import re

from helpers import N_PRODUK, T

from tapak.extensions import db
from tapak.models import Order, Product, User

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


SHIP = dict(ship_name="Budi Santoso", ship_phone="081234567890", ship_address="Jl. Ahmad Yani No. 1, Batam Kota")


def html(r):
    return r.get_data(as_text=True)


# ---- FR: register / login / hash ----
def test_register_validasi_server():
    t = T()
    c = t.web()
    bad = [dict(full_name="Pengguna Baru", username="a", email="x@y.id", password="abcd1234", confirm="abcd1234"),
           dict(full_name="Pengguna Baru", username="baru", email="bukan-email", password="abcd1234", confirm="abcd1234"),
           dict(full_name="Pengguna Baru", username="baru", email="x@y.id", password="abcdefgh", confirm="abcdefgh"),
           dict(full_name="Pengguna Baru", username="baru", email="x@y.id", password="abcd1234", confirm="beda1234")]
    bad += [dict(username="baru", email="x@y.id", password="abcd1234", confirm="abcd1234"),            # tanpa nama
            dict(full_name="12345", username="baru", email="x@y.id", password="abcd1234", confirm="abcd1234")]  # tanpa huruf
    for d in bad:
        assert c.post("/register", data=d).status_code == 200, d
    assert c.post("/register", data=dict(full_name="Pengguna Baru", username="baru", email="x@y.id", password="abcd1234", confirm="abcd1234")).status_code == 302
    with t.app.app_context():
        u = db.session.scalars(db.select(User).filter_by(username="baru")).one()
        assert u.password_hash.startswith("scrypt:") and "abcd1234" not in u.password_hash
        assert u.role == "client" and u.is_active
        assert u.full_name == "Pengguna Baru"
    r = c.post("/register", data=dict(full_name="Pengguna Baru", username="baru", email="x@y.id", password="abcd1234", confirm="abcd1234"))
    assert "sudah dipakai" in html(r)
    assert re.search(r"event=REGISTER_FAILED user=baru .*reason=username_taken", t.log_text)


def test_login_logout_web():
    t = T()
    c = t.web()
    assert "Username atau kata sandi salah" in html(c.post("/login", data=dict(username="budi", password="salah")))
    assert re.search(r"LOGIN_FAILED user=budi .*reason=bad_password", t.log_text)
    assert c.get("/orders").status_code == 302  # belum login -> ke halaman login
    c = t.web("budi", "password123")
    assert c.get("/orders").status_code == 200
    assert re.search(r"INFO event=LOGIN_OK user=budi role=client", t.log_text)
    assert c.post("/logout").status_code == 302
    assert c.get("/orders").status_code == 302


def test_open_redirect_ditolak():
    t = T()
    for nxt in ["https://evil.example/", "//evil.example/", "javascript:alert(1)"]:
        r = t.new_client().post(f"/login?next={nxt}", data=dict(username="budi", password="password123"))
        assert r.status_code == 302 and "evil" not in r.headers["Location"] and "javascript" not in r.headers["Location"]
    r = t.new_client().post("/login?next=/orders", data=dict(username="budi", password="password123"))
    assert r.headers["Location"] == "/orders"


def test_akun_nonaktif_tidak_bisa_masuk():
    t = T()
    a = t.web("admin", "Admin#2026")
    with t.app.app_context():
        uid = db.session.scalars(db.select(User).filter_by(username="sari")).one().id
    c = t.web("sari", "qwerty123")
    assert a.post(f"/panel/users/{uid}/toggle").status_code == 302
    assert c.get("/orders").status_code == 302  # sesi lama otomatis tidak berlaku
    assert t.new_client().post("/login", data=dict(username="sari", password="qwerty123")).status_code == 401
    assert t.login("sari", "qwerty123") is None  # API juga menolak
    assert re.search(r"LOGIN_FAILED user=sari .*reason=inactive", t.log_text)
    assert re.search(r"WARNING event=USER_STATUS target=sari active=0 by=admin", t.log_text)


# ---- FR: katalog + filter harga ----
def test_katalog_filter_harga():
    t = T()
    c = t.web()
    assert f"{N_PRODUK} produk ditemukan" in html(c.get("/products"))
    r = html(c.get("/products?min_price=500000&max_price=700000"))
    assert "Langkah Runner Pro" in r and "Rimba Trail X" in r and "Bayu Street Low" not in r
    assert "Harga maks harus" in html(c.get("/products?min_price=700000&max_price=500000"))
    assert "Rimba Trail X" in html(c.get("/products?q=rimba&category=gunung"))
    assert "0 produk ditemukan" in html(c.get("/products?q=%27+OR+%271%27%3D%271"))  # SQLi di web: tidak rentan (ORM)
    assert "Halaman 1 dari 3" in html(c.get("/products"))  # 36 produk, 12 per halaman
    assert c.get("/").status_code == 200 and c.get("/products/1").status_code == 200
    assert c.get("/products/9999").status_code == 404


# ---- hak akses admin ----
def test_panel_admin_hak_akses():
    t = T()
    assert t.new_client().get("/panel/").status_code == 302
    assert t.web("budi", "password123").get("/panel/").status_code == 404
    assert t.web("admin", "Admin#2026").get("/panel/").status_code == 200
    assert re.search(r"WARNING event=ADMIN_ACCESS .*user=anonymous result=DENIED reason=unauthenticated", t.log_text)
    assert re.search(r"WARNING event=ADMIN_ACCESS .*user=budi result=DENIED reason=not_admin", t.log_text)
    assert re.search(r"INFO event=ADMIN_ACCESS .*user=admin result=GRANTED", t.log_text)


# ---- CRUD produk + unggah gambar ----
def test_panel_crud_produk_dan_gambar():
    t = T()
    a = t.web("admin", "Admin#2026")
    form = dict(name="Uji Web", brand="Bayu", category="lari", price="123000", stock="5", size_min="38", size_max="44",
                description="deskripsi")
    r = a.post("/panel/products/new", data={**form, "image": (io.BytesIO(PNG), "foto.png")}, content_type="multipart/form-data")
    assert r.status_code == 302
    with t.app.app_context():
        p = db.session.scalars(db.select(Product).filter_by(name="Uji Web")).one()
        pid, img = p.id, p.image
    assert img and img.endswith(".png")
    assert a.get(f"/uploads/products/{img}").data.startswith(b"\x89PNG")
    # berkas bukan gambar (nama .png tetapi isinya skrip) ditolak
    r = a.post("/panel/products/new", data={**form, "name": "Palsu", "image": (io.BytesIO(b"<?php echo 1;"), "x.png")}, content_type="multipart/form-data")
    assert r.status_code == 200 and "bukan gambar valid" in html(r)
    r = a.post("/panel/products/new", data={**form, "name": "Eks", "image": (io.BytesIO(PNG), "x.exe")}, content_type="multipart/form-data")
    assert r.status_code == 200
    for bad in [dict(price="-1"), dict(price="abc"), dict(category="roket"), dict(name="")]:
        assert a.post("/panel/products/new", data={**form, **bad}).status_code == 200, bad
    assert a.post(f"/panel/products/{pid}/edit", data={**form, "price": "99000"}).status_code == 302
    with t.app.app_context():
        assert db.session.get(Product, pid).price == 99000
    assert a.post(f"/panel/products/{pid}/delete").status_code == 302
    with t.app.app_context():
        assert db.session.get(Product, pid) is None
    assert re.search(r'event=PRODUCT_CREATE id=\d+ name="Uji Web" by=admin', t.log_text)
    assert re.search(r"WARNING event=PRODUCT_DELETE .*by=admin", t.log_text)
    assert t.web("budi", "password123").post("/panel/products/1/delete").status_code == 404


# ---- alur pembelian: keranjang -> pesanan -> bukti bayar -> verifikasi -> laporan ----
def test_alur_pembelian_dan_laporan():
    t = T()
    b = t.web("budi", "password123")
    assert b.post("/cart/add", data=dict(product_id=1, size=99, qty=1)).status_code == 302  # ukuran tak valid ditolak
    assert "Keranjang kosong" in html(b.get("/cart")) or "kosong" in html(b.get("/cart"))
    b.post("/cart/add", data=dict(product_id=1, size=40, qty=2))
    assert "Rp 1.098.000" in html(b.get("/cart"))
    r = b.post("/checkout", data=SHIP)
    assert r.status_code == 302
    oid = int(r.headers["Location"].rsplit("/", 1)[1])
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "pending"
    # bukti bukan gambar ditolak; gambar valid diterima
    b.post(f"/orders/{oid}/proof", data={"proof": (io.BytesIO(b"bukan gambar"), "b.png")}, content_type="multipart/form-data")
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "pending"
    b.post(f"/orders/{oid}/proof", data={"proof": (io.BytesIO(PNG), "b.png")}, content_type="multipart/form-data")
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "waiting"
    assert b.get(f"/orders/{oid}/proof").data.startswith(b"\x89PNG")
    # pengguna lain tidak boleh melihat pesanan maupun bukti
    s = t.web("sari", "qwerty123")
    assert s.get(f"/orders/{oid}").status_code == 403 and s.get(f"/orders/{oid}/proof").status_code == 403
    assert re.search(r"WARNING event=ORDER_ACCESS_DENIED order=\d+ user=sari", t.log_text)
    # klien biasa tidak bisa menyetujui; admin bisa
    assert b.post(f"/panel/orders/{oid}/approve").status_code == 404
    a = t.web("admin", "Admin#2026")
    assert "Menunggu verifikasi" in html(a.get("/panel/orders"))
    assert a.post(f"/panel/orders/{oid}/approve").status_code == 302
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "paid"
    assert re.search(r"event=PAYMENT_DECISION order=\d+ result=paid by=admin", t.log_text)
    # laporan: rentang tanggal, CSV, XLSX
    rep = html(a.get("/panel/reports"))
    assert "<b>1</b> pesanan" in rep and "Rp 1.098.000" in rep
    assert "tidak ada data" in html(a.get("/panel/reports?date_from=2000-01-01&date_to=2000-01-02")).lower()
    assert "Tanggal akhir harus" in html(a.get("/panel/reports?date_from=2026-02-01&date_to=2026-01-01"))
    csv = a.get("/panel/reports/export?format=csv")
    assert csv.mimetype == "text/csv" and "TOTAL,1,1098000" in csv.get_data(as_text=True)
    assert a.get("/panel/reports/export?format=xlsx").data[:2] == b"PK"
    assert a.get("/panel/reports/export?date_from=bukan-tanggal").status_code == 400
    assert t.call("/admin/stats", token=t.login("admin", "Admin#2026"))[1]["revenue"] == 1098000


def test_tolak_pembayaran_dan_unggah_ulang():
    t = T()
    b = t.web("budi", "password123")
    b.post("/cart/add", data=dict(product_id=2, size=42, qty=1))
    oid = int(b.post("/checkout", data=SHIP).headers["Location"].rsplit("/", 1)[1])
    b.post(f"/orders/{oid}/proof", data={"proof": (io.BytesIO(PNG), "b.png")}, content_type="multipart/form-data")
    a = t.web("admin", "Admin#2026")
    a.post(f"/panel/orders/{oid}/reject")
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "rejected"
    b.post(f"/orders/{oid}/proof", data={"proof": (io.BytesIO(PNG), "c.png")}, content_type="multipart/form-data")
    with t.app.app_context():
        assert db.session.get(Order, oid).status == "waiting"
    assert a.post(f"/panel/orders/{oid}/hapus").status_code == 404


def test_hapus_pengguna():
    t = T()
    a = t.web("admin", "Admin#2026")
    with t.app.app_context():
        ids = {u.username: u.id for u in db.session.scalars(db.select(User))}
    b = t.web("budi", "password123")
    b.post("/cart/add", data=dict(product_id=1, size=40, qty=1))
    b.post("/checkout", data=SHIP)
    a.post(f"/panel/users/{ids['budi']}/delete")      # punya pesanan -> ditolak
    a.post(f"/panel/users/{ids['admin']}/delete")     # diri sendiri -> ditolak
    a.post(f"/panel/users/{ids['andi']}/delete")      # boleh
    with t.app.app_context():
        names = {u.username for u in db.session.scalars(db.select(User))}
    assert names == {"admin", "budi", "sari"}
    assert re.search(r"WARNING event=USER_DELETE target=andi by=admin", t.log_text)


# ---- CSRF, XSS (flag), IP klien ----
def test_csrf_aktif_di_web_tapi_tidak_di_api():
    t = T()
    t.app.config["WTF_CSRF_ENABLED"] = True
    assert t.new_client().post("/login", data=dict(username="budi", password="password123")).status_code == 400
    assert t.login("budi", "password123")  # API (token Bearer) tidak terpengaruh


def test_xss_ulasan_web_mengikuti_flag():
    for flag, raw in [(False, False), (True, True)]:
        t = T(VULN_XSS=flag)
        b = t.web("budi", "password123")
        b.post("/products/1/reviews", data=dict(rating="5", comment="<script>alert(1)</script>"))
        assert ("<script>alert(1)</script>" in html(b.get("/products/1"))) == raw


def test_ip_klien_proksi_tepercaya():
    t = T()
    t.app.config["TRUSTED_PROXIES"] = ["172.16.0.0/12"]
    h = {"X-Real-IP": "203.0.113.9"}
    t.client.post("/api/login", json=dict(username="x", password="y"), headers=h, environ_overrides={"REMOTE_ADDR": "172.18.0.2"})
    t.client.post("/api/login", json=dict(username="y", password="y"), headers=h, environ_overrides={"REMOTE_ADDR": "198.51.100.7"})
    assert re.search(r"user=x ip=203.0.113.9 ", t.log_text)       # dari proksi tepercaya: header dipakai
    assert re.search(r"user=y ip=198.51.100.7 ", t.log_text)      # bukan proksi: header palsu diabaikan


def test_halaman_galat():
    t = T()
    r = t.new_client().get("/tidak-ada")
    assert r.status_code == 404 and "<html" in html(r)
    assert t.call("/api/tidak-ada")[0] == 404


def test_ilustrasi_svg_dan_log_search_tidak_berisik():
    t = T()
    c = t.web()
    page = html(c.get("/products"))
    assert page.count("<svg") >= 12 and 'class="ph' not in page   # tiap kartu: ilustrasi SVG bila belum ada foto
    assert not any("event=SEARCH" in l for l in t.logs)           # membuka katalog tanpa pencarian tidak dicatat
    c.get("/products?q=rimba")
    assert any("event=SEARCH q=rimba" in l for l in t.logs)
    a = t.web("admin", "Admin#2026")
    a.post("/panel/products/new", data=dict(name="Berfoto", brand="Bayu", category="lari", price="1000", stock="1", size_min="36", size_max="46",
                                            image=(io.BytesIO(PNG), "f.png")), content_type="multipart/form-data")
    assert '<img class="photo"' in html(c.get("/products?q=Berfoto"))


def test_pilihan_ukuran_berupa_tombol_36_sampai_46():
    r = html(T().web().get("/products/1"))
    assert r.count('type="radio" name="size"') == 11
    assert 'value="36"' in r and 'value="46"' in r and 'value="47"' not in r


def test_laporan_pesanan_lama_tanpa_tanggal():
    t = T()
    with t.app.app_context():
        # SQL langsung: lewat ORM, created_at=None justru diisi nilai bawaan
        db.session.execute(db.text("INSERT INTO orders (user_id, total, status, created_at) VALUES (2, 5000, 'paid', NULL)"))
        db.session.commit()
    a = t.web("admin", "Admin#2026")
    page = html(a.get("/panel/reports"))
    assert "(tanpa tanggal)" in page and "None" not in page
    assert "(tanpa tanggal),1,5000" in a.get("/panel/reports/export?format=csv").get_data(as_text=True)


# ---- catatan dosen (November 2026) ----
def test_admin_login_langsung_ke_panel():
    t = T()
    r = t.new_client().post("/login", data=dict(username="admin", password="Admin#2026"))
    assert r.status_code == 302 and r.headers["Location"] == "/panel/"
    # tujuan awal di luar panel diabaikan untuk admin; tujuan di dalam panel tetap dihormati
    assert t.new_client().post("/login?next=/orders", data=dict(username="admin", password="Admin#2026")).headers["Location"] == "/panel/"
    assert t.new_client().post("/login?next=/panel/orders", data=dict(username="admin", password="Admin#2026")).headers["Location"] == "/panel/orders"
    assert t.new_client().post("/login?next=//evil.example/", data=dict(username="admin", password="Admin#2026")).headers["Location"] == "/panel/"
    # pelanggan tetap ke beranda
    assert t.new_client().post("/login", data=dict(username="budi", password="password123")).headers["Location"] == "/"


def test_kolom_wajib_dan_opsional_di_form_produk():
    t = T()
    a = t.web("admin", "Admin#2026")
    page = html(a.get("/panel/products/new"))
    assert 'required="None"' not in page
    req = set(re.findall(r'<(?:input|select|textarea)[^>]*\bname="(\w+)"[^>]*\brequired', page))
    assert req == {"name", "brand", "category", "price", "stock", "size_min", "size_max"}
    assert page.count("(opsional)") == 2  # deskripsi, foto
    # minimal: hanya kolom wajib, opsional dikosongkan -> berhasil; harga dan stok 0 boleh
    ok = dict(name="Minimal", brand="Bayu", category="lari", price="0", stock="0", size_min="38", size_max="42")
    assert a.post("/panel/products/new", data=ok).status_code == 302
    for k in ["name", "brand", "price", "stock", "size_min", "size_max"]:
        r = a.post("/panel/products/new", data={**ok, "name": "Gagal", k: ""})
        assert r.status_code == 200, k
    assert "Harus berupa bilangan bulat" in html(a.post("/panel/products/new", data={**ok, "stock": "abc"}))
    with t.app.app_context():
        assert not db.session.scalars(db.select(Product).filter_by(name="Gagal")).first()


def test_validasi_ukuran_produk():
    t = T()
    a = t.web("admin", "Admin#2026")
    base = dict(name="Ukuran", brand="Bayu", category="lari", price="1000", stock="5")
    for lo, hi in [("35", "40"), ("38", "47"), ("44", "40")]:
        assert a.post("/panel/products/new", data={**base, "size_min": lo, "size_max": hi}).status_code == 200, (lo, hi)
    assert "Ukuran terbesar harus" in html(a.post("/panel/products/new", data={**base, "size_min": "44", "size_max": "40"}))
    assert a.post("/panel/products/new", data={**base, "size_min": "39", "size_max": "42"}).status_code == 302
    with t.app.app_context():
        pid = db.session.scalars(db.select(Product).filter_by(name="Ukuran")).one().id
    page = html(t.web().get(f"/products/{pid}"))
    assert page.count('type="radio" name="size"') == 4 and 'value="38"' not in page and 'value="43"' not in page
    c = t.web()
    c.post("/cart/add", data=dict(product_id=pid, size=43, qty=1))
    assert "tidak tersedia" in html(c.get(f"/products/{pid}"))
    assert c.post("/cart/add", data=dict(product_id=pid, size=40, qty=1)).headers["Location"] == "/cart"
    # API juga menolak ukuran di luar rentang produk
    b = t.login("budi", "password123")
    st, j = t.call("/api/orders", "POST", {"items": [{"product_id": pid, "qty": 1, "size": 45}]}, b)
    assert st == 400 and "tidak tersedia" in j["error"]


def test_stok_dicek_dikurangi_dan_dikembalikan():
    t = T()
    a = t.web("admin", "Admin#2026")
    a.post("/panel/products/new", data=dict(name="Langka", brand="Bayu", category="lari", price="1000", stock="2",
                                            size_min="36", size_max="46"))
    with t.app.app_context():
        pid = db.session.scalars(db.select(Product).filter_by(name="Langka")).one().id
    c = t.web("budi", "password123")
    c.post("/cart/add", data=dict(product_id=pid, size=40, qty=2))
    c.post("/cart/add", data=dict(product_id=pid, size=41, qty=1))
    assert "Stok tidak cukup" in html(c.get("/cart"))
    assert c.post("/checkout", data=SHIP).status_code == 302
    with t.app.app_context():
        assert db.session.get(Product, pid).stock == 0
        o = db.session.scalars(db.select(Order).order_by(Order.id.desc())).first()
        o.status = "waiting"
        db.session.commit()
        oid = o.id
    a.post(f"/panel/orders/{oid}/reject")
    with t.app.app_context():
        assert db.session.get(Product, pid).stock == 2
    b = t.login("budi", "password123")
    assert t.call("/api/orders", "POST", {"items": [{"product_id": pid, "qty": 3, "size": 40}]}, b)[0] == 400


def test_produk_tambahan_tersedia():
    t = T()
    r = html(t.web().get("/products?category=formal"))
    assert "Nusa Oxford Klasik" in r and "3 produk ditemukan" in r


def test_ubah_jumlah_di_keranjang():
    """FR-006: jumlah item di keranjang bisa diubah, dibatasi 1-10 dan stok."""
    t = T()
    a = t.web("admin", "Admin#2026")
    a.post("/panel/products/new", data=dict(name="Stok Lima", brand="Bayu", category="lari", price="1000", stock="5",
                                            size_min="36", size_max="46"))
    with t.app.app_context():
        pid = db.session.scalars(db.select(Product).filter_by(name="Stok Lima")).one().id
    c = t.web("budi", "password123")
    c.post("/cart/add", data=dict(product_id=pid, size=40, qty=1))
    c.post("/cart/add", data=dict(product_id=pid, size=41, qty=1))
    assert 'action="/cart/update/0"' in html(c.get("/cart"))
    assert c.post("/cart/update/0", data=dict(qty=3)).status_code == 302
    page = html(c.get("/cart"))
    assert "Jumlah diperbarui" in page and "Rp 4.000" in page  # 3 + 1 item x Rp 1.000
    # Melebihi stok: item lain sudah 1, jadi item pertama maksimal 4.
    c.post("/cart/update/0", data=dict(qty=5))
    page = html(c.get("/cart"))
    assert "Stok tidak cukup" in page and "Rp 4.000" in page
    # Di luar 1-10 dan bukan angka ditolak; indeks tidak ada ditolak.
    for bad in ("0", "11", "abc"):
        c.post("/cart/update/0", data=dict(qty=bad))
        assert "Gagal mengubah jumlah" in html(c.get("/cart"))
    c.post("/cart/update/9", data=dict(qty=1))
    assert "Item keranjang tidak ditemukan" in html(c.get("/cart"))
    with c.session_transaction() as s:
        assert s["cart"] == [[pid, 40, 3], [pid, 41, 1]]


def test_checkout_mengisi_data_pengiriman():
    """FR-006: checkout menampilkan ringkasan belanja dan form data pengiriman yang divalidasi di server."""
    t = T()
    b = t.web("budi", "password123")
    assert b.get("/checkout").status_code == 302  # keranjang kosong -> kembali ke keranjang
    b.post("/cart/add", data=dict(product_id=1, size=40, qty=2))
    page = html(b.get("/checkout"))
    assert "Ringkasan belanja" in page and "Rp 1.098.000" in page and 'name="ship_address"' in page
    bad = [{**SHIP, "ship_name": ""}, {**SHIP, "ship_phone": "08-abc"}, {**SHIP, "ship_phone": "0812"},
           {**SHIP, "ship_address": "pendek"}, {**SHIP, "ship_note": "x" * 256}]
    for d in bad:
        assert b.post("/checkout", data=d).status_code == 200, d
    with t.app.app_context():
        assert db.session.scalar(db.select(db.func.count(Order.id))) == 0
    r = b.post("/checkout", data={**SHIP, "ship_note": "Titip di pos satpam"})
    assert r.status_code == 302
    oid = int(r.headers["Location"].rsplit("/", 1)[1])
    with t.app.app_context():
        o = db.session.get(Order, oid)
        assert (o.ship_name, o.ship_phone, o.ship_note) == ("Budi Santoso", "081234567890", "Titip di pos satpam")
    assert "Jl. Ahmad Yani No. 1" in html(b.get(f"/orders/{oid}"))
    a = t.web("admin", "Admin#2026")
    assert "Budi Santoso" in html(a.get("/panel/orders"))
    # Catatan opsional boleh kosong; pesanan lewat API tetap tanpa data pengiriman.
    b.post("/cart/add", data=dict(product_id=2, size=42, qty=1))
    assert b.post("/checkout", data=SHIP).status_code == 302
    tok = t.login("sari", "qwerty123")
    code, body = t.call("/api/orders", "POST", {"items": [{"product_id": 3, "qty": 1, "size": 40}]}, token=tok)
    assert code == 201, body


def test_nama_lengkap_tampil_di_panel_pengguna():
    """FR-001: nama lengkap disimpan saat daftar dan terlihat di kelola pengguna; akun lama tanpa nama tetap tampil."""
    t = T()
    c = t.web()
    c.post("/register", data=dict(full_name="Sari Wulandari", username="sariw", email="s@w.id", password="abcd1234",
                                  confirm="abcd1234"))
    page = html(t.web("admin", "Admin#2026").get("/panel/users"))
    assert "Nama lengkap" in page and "Sari Wulandari" in page and "budi" in page
