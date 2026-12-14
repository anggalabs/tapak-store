"""Halaman web pelanggan: beranda, katalog + filter harga, detail, keranjang, pesanan, bukti bayar."""
import os
from types import SimpleNamespace

from flask import (Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory,
                   session, url_for)
from sqlalchemy import or_

from tapak.blueprints.api import store_review
from tapak.config import CATEGORIES
from tapak.blueprints.auth import login_required
from tapak.errors import ApiError
from tapak.extensions import db
from tapak.forms import CartAddForm, CartQtyForm, CheckoutForm, FilterForm, ProofForm, ReviewForm
from tapak.logs import L, client_ip
from tapak.models import Order, Product, Review
from tapak.security import web_user
from tapak.services import create_order
from tapak.uploads import remove_image, save_image

bp = Blueprint("shop", __name__)


@bp.get("/")
def home():
    featured = db.session.scalars(db.select(Product).order_by(Product.created_at.desc(), Product.id.desc()).limit(8)).all()
    tiles = []
    for c in CATEGORIES:
        items = db.session.scalars(db.select(Product).where(Product.category == c).order_by(Product.id)).all()
        if items:
            tiles.append(dict(cat=c, n=len(items), first=items[0]))
    hero = SimpleNamespace(id=3, brand="Langkah", category="basket", name="Koleksi TAPAK")
    return render_template("home.html", featured=featured, tiles=tiles, hero=hero)


@bp.get("/products")
def catalog():
    form = FilterForm(request.args)
    form.validate()  # GET: tampilkan galat bila rentang harga tidak valid
    q = db.select(Product)
    if not form.errors:
        term = (form.q.data or "").strip()
        if term:
            q = q.where(or_(Product.name.like(f"%{term}%"), Product.brand.like(f"%{term}%")))
        if form.category.data:
            q = q.where(Product.category == form.category.data)
        if form.min_price.data is not None:
            q = q.where(Product.price >= form.min_price.data)
        if form.max_price.data is not None:
            q = q.where(Product.price <= form.max_price.data)
        if term or form.category.data or form.min_price.data is not None or form.max_price.data is not None:
            L("INFO", "SEARCH", q=term, ip=client_ip())
    else:
        q = q.where(db.false())
    page = db.paginate(q.order_by(Product.id), page=request.args.get("page", 1, type=int), per_page=current_app.config["PER_PAGE"], error_out=False)
    args = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template("catalog.html", form=form, page=page, args=args)


@bp.get("/products/<int:pid>")
def product(pid):
    p = db.get_or_404(Product, pid)
    reviews = db.session.scalars(db.select(Review).where(Review.product_id == pid).order_by(Review.id.desc())).all()
    return render_template("product.html", p=p, reviews=reviews, cart_form=CartAddForm(product_id=pid, qty=1), review_form=ReviewForm())


@bp.post("/products/<int:pid>/reviews")
@login_required
def add_review(pid):
    db.get_or_404(Product, pid)
    form = ReviewForm()
    if form.validate_on_submit():
        store_review(pid, web_user(), form.rating.data, form.comment.data)
        flash("Ulasan terkirim.", "ok")
    else:
        flash("Ulasan tidak valid: " + "; ".join(m for e in form.errors.values() for m in e), "err")
    return redirect(url_for("shop.product", pid=pid))


# ---- keranjang (disimpan di sesi) ----
def cart_items():
    out = []
    for i, (pid, size, qty) in enumerate(session.get("cart", [])):
        p = db.session.get(Product, pid)
        if p:
            out.append(dict(idx=i, p=p, size=size, qty=qty, sub=p.price * qty))
    return out


@bp.post("/cart/add")
def cart_add():
    form = CartAddForm()
    p = db.session.get(Product, form.product_id.data) if form.validate_on_submit() else None
    back = url_for("shop.product", pid=p.id) if p else (request.referrer or url_for("shop.catalog"))
    cart = session.get("cart", [])
    if not p:
        errs = [m for e in form.errors.values() for m in e] or ["Produk tidak ditemukan."]
        flash("Gagal menambah ke keranjang: " + " ".join(errs), "err")
        return redirect(back)
    if not p.has_size(form.size.data):
        flash(f"Ukuran {form.size.data} tidak tersedia. Pilih ukuran {p.size_min}-{p.size_max}.", "err")
        return redirect(back)
    in_cart = sum(q for pid, _s, q in cart if pid == p.id)
    if in_cart + form.qty.data > p.stock:
        flash(f"Stok tidak cukup: tersisa {p.stock}, di keranjang sudah {in_cart}.", "err")
        return redirect(back)
    cart.append([p.id, form.size.data, form.qty.data])
    session["cart"] = cart
    flash("Ditambahkan ke keranjang.", "ok")
    return redirect(url_for("shop.cart"))


@bp.get("/cart")
def cart():
    items = cart_items()
    return render_template("cart.html", items=items, total=sum(i["sub"] for i in items))


@bp.post("/cart/update/<int:idx>")
def cart_update(idx):
    """Ubah jumlah satu item. Jumlah 1-10 dan total produk yang sama di keranjang tidak boleh melebihi stok."""
    c = session.get("cart", [])
    if not 0 <= idx < len(c):
        flash("Item keranjang tidak ditemukan.", "err")
        return redirect(url_for("shop.cart"))
    form = CartQtyForm()
    if not form.validate_on_submit():
        flash("Gagal mengubah jumlah: " + " ".join(m for e in form.errors.values() for m in e), "err")
        return redirect(url_for("shop.cart"))
    pid, size, _old = c[idx]
    p = db.session.get(Product, pid)
    if not p:
        flash("Produk tidak ditemukan.", "err")
        return redirect(url_for("shop.cart"))
    others = sum(q for i, (other_pid, _s, q) in enumerate(c) if other_pid == pid and i != idx)
    if others + form.qty.data > p.stock:
        flash(f"Stok tidak cukup: tersisa {p.stock}, di item lain keranjang sudah {others}.", "err")
        return redirect(url_for("shop.cart"))
    c[idx] = [pid, size, form.qty.data]
    session["cart"] = c
    flash("Jumlah diperbarui.", "ok")
    return redirect(url_for("shop.cart"))


@bp.post("/cart/remove/<int:idx>")
def cart_remove(idx):
    c = session.get("cart", [])
    if 0 <= idx < len(c):
        c.pop(idx)
        session["cart"] = c
    return redirect(url_for("shop.cart"))


@bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    """Ringkasan belanja dan pengisian data pengiriman (FR-006), lalu buat pesanan."""
    cart_rows = cart_items()
    if not cart_rows:
        flash("Keranjang kosong.", "err")
        return redirect(url_for("shop.cart"))
    u = web_user()
    form = CheckoutForm()
    if request.method == "GET" and not form.ship_name.data:
        form.ship_name.data = u.full_name or ""
    if not form.validate_on_submit():
        return render_template("checkout.html", form=form, items=cart_rows, total=sum(i["sub"] for i in cart_rows))
    items = [dict(product_id=pid, size=size, qty=qty) for pid, size, qty in session.get("cart", [])]
    shipping = {k: form[k].data for k in ("ship_name", "ship_phone", "ship_address", "ship_note")}
    try:
        o = create_order(u, items, status="pending", shipping=shipping)
    except ApiError as e:
        flash(e.msg, "err")
        return redirect(url_for("shop.cart"))
    session.pop("cart", None)
    flash("Pesanan dibuat. Unggah bukti pembayaran agar diverifikasi admin.", "ok")
    return redirect(url_for("shop.order_detail", oid=o.id))


# ---- pesanan ----
def own_order_or_404(oid):
    o = db.get_or_404(Order, oid)
    u = web_user()
    if o.user_id != u.id and u.role != "admin":
        L("WARNING", "ORDER_ACCESS_DENIED", order=o.id, user=u.username, ip=client_ip())
        abort(403)
    return o


@bp.get("/orders")
@login_required
def orders():
    rows = db.session.scalars(db.select(Order).where(Order.user_id == web_user().id).order_by(Order.id.desc())).all()
    return render_template("orders.html", orders=rows)


@bp.get("/orders/<int:oid>")
@login_required
def order_detail(oid):
    return render_template("order_detail.html", o=own_order_or_404(oid), form=ProofForm())


@bp.post("/orders/<int:oid>/proof")
@login_required
def upload_proof(oid):
    o = own_order_or_404(oid)
    form = ProofForm()
    if o.status not in ("pending", "rejected"):
        flash("Pesanan ini tidak menerima bukti pembayaran lagi.", "err")
    elif form.validate_on_submit():
        name = save_image(form.proof.data, "proofs")
        if not name:
            flash("Berkas bukan gambar valid atau lebih dari 2 MB.", "err")
        else:
            remove_image("proofs", o.payment_proof)
            o.payment_proof, o.status = name, "waiting"
            db.session.commit()
            L("INFO", "PAYMENT_PROOF_UPLOADED", order=o.id, user=web_user().username, ip=client_ip())
            flash("Bukti pembayaran terkirim. Menunggu verifikasi admin.", "ok")
    else:
        flash("; ".join(m for e in form.errors.values() for m in e), "err")
    return redirect(url_for("shop.order_detail", oid=oid))


@bp.get("/orders/<int:oid>/proof")
@login_required
def proof_file(oid):
    o = own_order_or_404(oid)
    if not o.payment_proof:
        abort(404)
    return send_from_directory(os.path.join(current_app.config["UPLOAD_DIR"], "proofs"), o.payment_proof)


@bp.get("/uploads/products/<path:name>")
def product_image(name):
    return send_from_directory(os.path.join(current_app.config["UPLOAD_DIR"], "products"), name)
