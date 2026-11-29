import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4
from werkzeug.utils import secure_filename
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from database import fetch_all, fetch_one, init_db, insert, run

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "development-key-change-before-deploy")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
PRODUCT_UPLOAD_DIR = Path(app.root_path) / "static" / "uploads" / "products"
ALLOWED_PRODUCT_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

@app.before_request
def ensure_schema():
    # Keep Railway's health probe independent of database availability.
    # Normal application pages initialise the SmartShop tables before use.
    if request.endpoint != "health":
        init_db()

@app.get("/")
def home():
    return redirect(url_for("dashboard", role="owner"))

@app.get("/dashboard/<role>")
def dashboard(role):
    if role not in {"owner", "manager", "employee"}:
        role = "owner"
    totals = fetch_one("""SELECT COALESCE(SUM(storage_quantity), 0) AS stock FROM smartshop_products""")
    product_count = fetch_one("SELECT COUNT(*) AS count FROM smartshop_products")["count"]
    today_sales = fetch_one("""SELECT COALESCE(SUM(total_amount), 0) AS amount
        FROM smartshop_sales WHERE DATE(created_at) = CURRENT_DATE""")["amount"]
    smartshop_products = fetch_all("SELECT * FROM smartshop_products ORDER BY name LIMIT 12")
    return render_template("dashboard.html", role=role, totals=totals,
        product_count=product_count, today_sales=today_sales, products=smartshop_products)

@app.route("/manager/receive", methods=["GET", "POST"])
def receive_stock():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        product_size = request.form.get("product_size", "").strip() or None
        box_barcode = request.form.get("box_barcode", "").strip() or None
        image = request.files.get("product_image")
        image_path = None
        if image and image.filename:
            safe_name = secure_filename(image.filename)
            extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
            if extension not in ALLOWED_PRODUCT_IMAGE_EXTENSIONS or not (image.mimetype or "").startswith("image/"):
                flash("Use a JPG, PNG or WEBP product photo.", "error")
                return redirect(url_for("receive_stock"))
            PRODUCT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid4().hex}.{extension}"
            image.save(PRODUCT_UPLOAD_DIR / filename)
            image_path = f"uploads/products/{filename}"
        try:
            boxes = int(request.form.get("boxes", "0"))
            units_per_box = int(request.form.get("units_per_box", "0"))
            selling_price = Decimal(request.form.get("selling_price", "0"))
        except (ValueError, InvalidOperation):
            flash("Enter valid numbers for quantities and prices.", "error")
            return redirect(url_for("receive_stock"))
        quantity = boxes * units_per_box
        if not name or quantity <= 0 or min(boxes, units_per_box) < 0 or selling_price < 0:
            flash("Enter a product name and valid quantities and prices.", "error")
            return redirect(url_for("receive_stock"))
        existing = fetch_one("SELECT id FROM smartshop_products WHERE LOWER(name)=LOWER(:name)", {"name": name})
        if existing:
            product_id = existing["id"]
            run("""UPDATE smartshop_products SET storage_quantity = storage_quantity + :quantity,
                boxes_quantity = boxes_quantity + :boxes, units_per_box = :units_per_box,
                selling_price = :selling_price, product_size = COALESCE(:product_size, product_size),
                box_barcode = COALESCE(:box_barcode, box_barcode),
                image_path = COALESCE(:image_path, image_path) WHERE id = :product_id""",
                {"quantity": quantity, "boxes": boxes, "units_per_box": units_per_box,
                 "selling_price": str(selling_price), "product_size": product_size,
                 "box_barcode": box_barcode, "image_path": image_path, "product_id": product_id})
        else:
            product_id = insert("""INSERT INTO smartshop_products
                (name, product_size, box_barcode, storage_quantity, boxes_quantity, units_per_box, selling_price, image_path)
                VALUES (:name, :product_size, :box_barcode, :quantity, :boxes, :units_per_box, :selling_price, :image_path)""",
                {"name": name, "product_size": product_size, "box_barcode": box_barcode, "quantity": quantity,
                 "boxes": boxes, "units_per_box": units_per_box,
                 "selling_price": str(selling_price), "image_path": image_path})
        run("""INSERT INTO smartshop_stock_movements
            (product_id, movement_type, quantity, source_location, destination_location, note)
            VALUES (:product_id, 'RECEIVE', :quantity, 'SUPPLIER', 'STORAGE', 'Stock received')""",
            {"product_id": product_id, "quantity": quantity})
        flash(f"Received {quantity} units of {name} into storage.", "success")
        return redirect(url_for("dashboard", role="manager"))
    return render_template("form.html", mode="receive", products=[])

@app.route("/manager/register-item-barcode", methods=["GET", "POST"])
def register_item_barcode():
    if request.method == "POST":
        try:
            product_id = int(request.form.get("product_id", "0"))
        except ValueError:
            product_id = 0
        barcode = request.form.get("scanned_barcode", "").strip()
        product = fetch_one("SELECT id, name FROM smartshop_products WHERE id=:id", {"id": product_id})
        if not product or not barcode:
            flash("Search for a product and scan its individual barcode before registering.", "error")
        else:
            try:
                run("INSERT INTO smartshop_item_barcodes (product_id, barcode) VALUES (:product_id, :barcode)",
                    {"product_id": product_id, "barcode": barcode})
                flash(f"Individual barcode registered for {product['name']}.", "success")
            except Exception:
                flash("That barcode is already registered. Scan a different item's barcode.", "error")
        return redirect(url_for("register_item_barcode", product_id=product_id))
    search = request.args.get("search", "").strip()
    selected_id = request.args.get("product_id", type=int)
    matches = fetch_all("SELECT id, name, storage_quantity FROM smartshop_products WHERE LOWER(name) LIKE LOWER(:term) ORDER BY name LIMIT 20",
                        {"term": f"%{search}%"}) if search else []
    selected = fetch_one("SELECT id, name FROM smartshop_products WHERE id=:id", {"id": selected_id}) if selected_id else None
    barcode_count = fetch_one("SELECT COUNT(*) AS count FROM smartshop_item_barcodes WHERE product_id=:id",
                              {"id": selected_id})["count"] if selected_id else 0
    return render_template("form.html", mode="register_barcode", products=matches,
                           selected_product=selected, barcode_count=barcode_count, search=search)

@app.route("/employee/pos", methods=["GET", "POST"])
def point_of_sale():
    if request.method == "POST":
        barcode = request.form.get("barcode", "").strip()
        try:
            quantity = int(request.form.get("quantity", "1"))
            selected_product_id = int(request.form.get("link_product_id", "0"))
        except ValueError:
            quantity = 0
            selected_product_id = 0

        product = None
        sale_as_boxes = False
        if barcode:
            # A box/pack barcode represents whole boxes, not single units.
            product = fetch_one(
                "SELECT * FROM smartshop_products WHERE box_barcode=:barcode",
                {"barcode": barcode})
            if product:
                sale_as_boxes = True
            else:
                product = fetch_one("""SELECT p.* FROM smartshop_products p
                    JOIN smartshop_item_barcodes b ON b.product_id=p.id
                    WHERE b.barcode=:barcode""", {"barcode": barcode})

            # An unknown item barcode is linked inline at the till as an individual item barcode.
            if not product and selected_product_id:
                selected = fetch_one(
                    "SELECT id, name FROM smartshop_products WHERE id=:id",
                    {"id": selected_product_id})
                if selected:
                    try:
                        run("""INSERT INTO smartshop_item_barcodes (product_id, barcode)
                            VALUES (:product_id, :barcode)""",
                            {"product_id": selected_product_id, "barcode": barcode})
                    except Exception:
                        pass
                    product = fetch_one("""SELECT p.* FROM smartshop_products p
                        JOIN smartshop_item_barcodes b ON b.product_id=p.id
                        WHERE b.barcode=:barcode""", {"barcode": barcode})

            if not product:
                products = fetch_all(
                    "SELECT id, name, storage_quantity, selling_price FROM smartshop_products ORDER BY name")
                return render_template("form.html", mode="pos", products=products,
                    unknown_barcode=barcode, scanned_quantity=max(quantity, 1))
        else:
            try:
                product_id = int(request.form.get("product_id", "0"))
            except ValueError:
                product_id = 0
            product = fetch_one(
                "SELECT * FROM smartshop_products WHERE id=:id", {"id": product_id})

        if not product or quantity <= 0:
            flash("Product not found or enter a valid sale quantity.", "error")
        else:
            payment_method = request.form.get("payment_method", "CASH").strip().upper()
            if payment_method not in {"CASH", "MOBILE_MONEY"}:
                payment_method = "CASH"
            try:
                amount_received = Decimal(request.form.get("amount_received", "0").strip())
            except (InvalidOperation, ValueError):
                amount_received = Decimal("0")
            units_sold = quantity * int(product["units_per_box"] or 1) if sale_as_boxes else quantity
            boxes_sold = quantity if sale_as_boxes else 0
            insufficient_boxes = sale_as_boxes and quantity > int(product["boxes_quantity"] or 0)
            amount = (Decimal(str(product["selling_price"])) * units_sold).quantize(Decimal("0.01"))
            change_due = (amount_received - amount).quantize(Decimal("0.01"))
            if insufficient_boxes or units_sold > int(product["storage_quantity"]):
                flash("Insufficient stock. Check the number of complete boxes and available units.", "error")
            elif amount_received < amount:
                flash(f"Amount received (K{amount_received}) is less than the total (K{amount}).", "error")
            else:
                sale_id = insert(
                    """INSERT INTO smartshop_sales
                    (total_amount, payment_method, amount_received, change_due)
                    VALUES (:amount, :payment_method, :amount_received, :change_due)""",
                    {"amount": str(amount), "payment_method": payment_method,
                     "amount_received": str(amount_received), "change_due": str(change_due)})
                run("""INSERT INTO smartshop_sale_items
                    (sale_id, product_id, quantity, unit_price)
                    VALUES (:sale_id, :product_id, :quantity, :price)""",
                    {"sale_id": sale_id, "product_id": product["id"],
                     "quantity": units_sold, "price": str(product["selling_price"])})
                run("""UPDATE smartshop_products
                    SET storage_quantity = storage_quantity - :units,
                        boxes_quantity = boxes_quantity - :boxes
                    WHERE id = :product_id""",
                    {"units": units_sold, "boxes": boxes_sold, "product_id": product["id"]})
                run("""INSERT INTO smartshop_stock_movements
                    (product_id, movement_type, quantity, source_location, destination_location, note)
                    VALUES (:product_id, 'SALE', :quantity, 'SHOP_STOCK', 'SOLD', :note)""",
                    {"product_id": product["id"], "quantity": units_sold,
                     "note": f"POS sale: {boxes_sold} box(es)" if sale_as_boxes else "POS item sale"})
                payment_label = "Cash" if payment_method == "CASH" else "Mobile Money"
                if sale_as_boxes:
                    flash(f"Sale completed: {quantity} box(es) of {product['name']} ({units_sold} items) = K{amount}. {payment_label} received: K{amount_received}. Change: K{change_due}.", "success")
                else:
                    flash(f"Sale completed: {quantity} × {product['name']} = K{amount}. {payment_label} received: K{amount_received}. Change: K{change_due}.", "success")
        return redirect(url_for("point_of_sale"))

    smartshop_products = fetch_all("SELECT * FROM smartshop_products ORDER BY name")
    return render_template("form.html", mode="pos", products=smartshop_products)


@app.get("/api/product/barcode/<barcode>")
def barcode_lookup(barcode):
    product = fetch_one("""SELECT p.id, p.name, p.selling_price, p.storage_quantity FROM smartshop_products p
        LEFT JOIN smartshop_item_barcodes b ON b.product_id=p.id
        WHERE b.barcode=:barcode OR p.box_barcode=:barcode""", {"barcode": barcode})
    if not product:
        return jsonify({"error": "Product not found"}), 404
    return jsonify(dict(product))



@app.get("/health")
def health():
    return jsonify({"status": "ok", "application": "SmartShop", "framework": "Flask"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
