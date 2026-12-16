import re

from flask import Blueprint, Flask

from app.common.auth import login_required, permission_required
from app.common.response import fail, ok
from app.services.access import get_user_access, serialize_access
from app.services.tokens import issue_session, revoke_session, rotate_session

# permission "*" means any authenticated user.
# "a|b" means either permission is enough.
STUBS = [
    ("GET", "/products/export", "product.export"),
    ("POST", "/products/batch-import", "product.import"),
    ("POST", "/products/batch-update", "product.update"),
    ("POST", "/products/batch-delete", "product.archive"),
    ("POST", "/products/<int:product_id>/submit-review", "product.update"),
    ("POST", "/products/<int:product_id>/review", "product.review"),
    ("POST", "/files/uploads", "product.create|menu.ai.recognition"),
    ("GET", "/ai/tasks", "menu.ai.records"),
    ("POST", "/ai/product-match", "menu.ai.recognition"),
    ("DELETE", "/platforms/accounts/<int:account_id>", "account.authorize"),
    ("POST", "/platforms/accounts/<int:account_id>/authorize", "account.authorize"),
    ("POST", "/platforms/accounts/<int:account_id>/refresh", "account.authorize"),
    ("POST", "/platforms/accounts/<int:account_id>/batch-unpublish", "publishing.store_unpublish"),
    ("GET", "/platforms/accounts/<int:account_id>/mappings", "menu.platforms.mappings"),
    ("PUT", "/platforms/accounts/<int:account_id>/mappings", "menu.platforms.mappings"),
    ("POST", "/publishing/validate", "publishing.publish"),
    ("GET", "/publishing/tasks", "menu.publishing.records"),
    ("GET", "/publishing/tasks/<int:task_id>", "menu.publishing.records"),
    ("GET", "/platform-products/<int:listing_id>", "menu.publishing.records"),
    ("GET", "/tasks/<int:task_id>", "menu.tasks"),
    ("POST", "/tasks/<int:task_id>/retry", "menu.tasks"),
    ("POST", "/tasks/<int:task_id>/cancel", "menu.tasks"),
]


def register_blueprints(app: Flask) -> None:
    bp = Blueprint("api_v1", __name__)
    _register_health(bp)
    _register_public_listing_media(bp)
    _register_auth(bp)
    _register_catalog(bp)
    _register_publishing(bp)
    _register_ai(bp)
    _register_collection(bp)
    _register_orders(bp)
    _register_dashboard(bp)
    _register_tasks(bp)
    from app.api.system import register_system_routes

    register_system_routes(bp)
    from app.api.procurement import register_procurement_routes

    register_procurement_routes(bp)
    from app.api.suppliers import register_supplier_routes

    register_supplier_routes(bp)
    from app.api.inventory import register_inventory_routes

    register_inventory_routes(bp)
    from app.api.notifications import register_notification_routes

    register_notification_routes(bp)
    _register_stubs(bp)
    _register_webhooks(bp)
    app.register_blueprint(bp, url_prefix="/api/v1")
    _register_public_product_media(app)


def _register_public_product_media(app: Flask) -> None:
    """本地商品图静态路由（/media/product-images/<relative>）。

    生产环境由站点 nginx 直接 alias 上传目录（/opt/shop_platform/backend/media），
    请求不会到达本路由；这里保留仅为本地开发兜底（Next dev 无法直接读文件系统，
    /media rewrite 到此）与异常回退。文件名是内容哈希、不可枚举；COS 图片不走本路由。
    """
    from flask import send_from_directory

    from app.services.product_media_storage import local_media_root

    media_bp = Blueprint("public_product_media", __name__, url_prefix="/media/product-images")

    @media_bp.get("/<path:relative>")
    def product_media_file(relative: str):
        response = send_from_directory(local_media_root(), relative, conditional=True)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.register_blueprint(media_bp)


def _category_subtree_ids(root_id: int) -> list[int]:
    """根类目及其全部后代 id（商品录入只允许选箱包类目的范围限制）。"""
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import ProductCategory

    scope_ids = [root_id]
    frontier = [root_id]
    while frontier:
        children = list(
            db.session.scalars(select(ProductCategory.id).where(ProductCategory.parent_id.in_(frontier))).all()
        )
        frontier = [child_id for child_id in children if child_id not in scope_ids]
        scope_ids.extend(frontier)
    return scope_ids


def _category_leaf_condition():
    """排除仍有子类目的父级，只保留叶子类目（商品录入只可选最末级类目）。"""
    from sqlalchemy import select

    from app.models.entities import ProductCategory

    child_parent_ids = select(ProductCategory.parent_id).where(ProductCategory.parent_id.is_not(None))
    return ProductCategory.id.not_in(child_parent_ids)


def _category_search_condition(query_text: str):
    """名称/编码模糊匹配；命中父类目名时同时带出其子类目（如搜「箱包」列出全部箱包子类）。"""
    from sqlalchemy import or_, select

    from app.models.entities import ProductCategory

    pattern = f"%{query_text}%"
    parent_match_ids = select(ProductCategory.id).where(ProductCategory.name.ilike(pattern))
    return or_(
        ProductCategory.name.ilike(pattern),
        ProductCategory.code.ilike(pattern),
        ProductCategory.parent_id.in_(parent_match_ids),
    )


def _register_health(bp: Blueprint) -> None:
    @bp.get("/health")
    def health():
        from app.services.product_media_storage import (
            _cos_block,
            cos_is_configured,
            default_storage_driver,
        )

        cos = _cos_block()
        return ok({
            "status": "up",
            "service": "mall-erp-api",
            "capabilities": {"ebay_policy_detect": True},
            "product_media": {
                "driver": default_storage_driver(),
                "cos_configured": cos_is_configured(),
                "bucket": str(cos.get("bucket") or ""),
                "storage_impl": 2,
            },
        })


def _register_public_listing_media(bp: Blueprint) -> None:
    """供 eBay 等平台抓图的匿名主图（需配置 public_api_url）。"""

    @bp.get("/public/product-images/<int:product_id>/<int:image_id>.jpg")
    def public_product_gallery_image(product_id: int, image_id: int):
        from pathlib import Path

        from flask import current_app, send_file
        from sqlalchemy import select

        from app.extensions import db
        from app.models.entities import ProductImage

        if not current_app.config.get("EBAY_PUBLIC_PRODUCT_IMAGES", True):
            return fail("公网商品图未启用", 40300, 403)
        image = db.session.scalar(
            select(ProductImage).where(ProductImage.id == image_id, ProductImage.product_id == product_id)
        )
        if image is None:
            return fail("商品图片不存在", 40400, 404)
        from app.services.product_media_storage import make_product_image_response

        response = make_product_image_response(image, cache_control="public, max-age=3600", public=True)
        if response is None:
            return fail("商品图片文件不存在", 40400, 404)
        return response

    @bp.get("/public/product-images/<int:product_id>/primary.jpg")
    def public_product_primary_image(product_id: int):
        from pathlib import Path

        from flask import current_app, send_file
        from sqlalchemy import select

        from app.extensions import db
        from app.models.entities import ProductImage

        if not current_app.config.get("EBAY_PUBLIC_PRODUCT_IMAGES", True):
            return fail("公网商品图未启用", 40300, 403)
        image = db.session.scalar(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
        )
        if image is None:
            return fail("商品图片不存在", 40400, 404)
        from app.services.product_media_storage import make_product_image_response

        response = make_product_image_response(image, cache_control="public, max-age=3600", public=True)
        if response is None:
            return fail("商品图片文件不存在", 40400, 404)
        return response


def _register_auth(bp: Blueprint) -> None:
    @bp.post("/auth/login")
    def login():
        from flask import current_app, request
        from werkzeug.security import check_password_hash

        from app.common.time import utcnow
        from sqlalchemy import select

        from app.extensions import db
        from app.models.entities import User

        body = request.get_json(silent=True) or {}
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        if not username or not password:
            return fail("用户名和密码不能为空", 42201, 422)

        user = db.session.scalar(select(User).where(User.username == username))
        if (
            user is None
            or user.deleted_at is not None
            or user.status != "active"
            or not check_password_hash(user.password_hash, password)
        ):
            return fail("用户名或密码错误", 40101, 401)

        access = get_user_access(user.id)
        if access is None:
            return fail("用户名或密码错误", 40101, 401)
        user.last_login_at = utcnow()
        access_token, refresh_token = issue_session(user)
        db.session.commit()
        expires = int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds())
        return ok(
            {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": expires,
                "user": serialize_access(access),
            }
        )

    @bp.post("/auth/refresh")
    def refresh():
        from flask import current_app, request

        body = request.get_json(silent=True) or {}
        raw = str(body.get("refresh_token") or "")
        if not raw:
            return fail("缺少刷新令牌", 42201, 422)
        rotated = rotate_session(raw)
        if rotated is None:
            return fail("刷新令牌无效", 40100, 401)
        access_token, refresh_token, user = rotated
        access = get_user_access(user.id)
        if access is None:
            return fail("刷新令牌无效", 40100, 401)
        return ok(
            {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds()),
                "user": serialize_access(access),
            }
        )

    @bp.post("/auth/logout")
    def logout():
        from flask import request

        body = request.get_json(silent=True) or {}
        raw = str(body.get("refresh_token") or "")
        if raw:
            revoke_session(raw)
        return ok({"logged_out": True})

    @bp.get("/auth/profile")
    @login_required
    def profile():
        from flask import g

        return ok(serialize_access(g.access))

    @bp.post("/auth/change-password")
    @login_required
    def change_password():
        from flask import g, request
        from werkzeug.security import check_password_hash, generate_password_hash

        from app.extensions import db

        body = request.get_json(silent=True) or {}
        old_password = str(body.get("old_password") or "")
        new_password = str(body.get("new_password") or "")
        if len(new_password) < 8:
            return fail("新密码至少 8 位", 42201, 422)
        user = g.access["user"]
        if not old_password or not check_password_hash(user.password_hash, old_password):
            return fail("原密码不正确", 42201, 422)
        user.password_hash = generate_password_hash(new_password)
        user.must_change_password = False
        db.session.commit()
        return ok({"must_change_password": False})



def _register_catalog(bp: Blueprint) -> None:
    from flask import current_app, request, send_file
    from pathlib import Path
    from urllib.parse import urlparse
    from sqlalchemy import func, or_, select, update

    from app.common.auth import permission_required
    from app.extensions import db
    from app.models.entities import Product, ProductBrand, ProductCategory, ProductImage, ProductSku

    @bp.post("/products")
    @permission_required("product.create")
    def create_product():
        import secrets
        from datetime import date
        from decimal import Decimal, InvalidOperation

        from flask import g

        payload = request.get_json(silent=True) or {}
        title = str(payload.get("title") or "").strip()
        if not title:
            return fail("请填写商品名称", 42201, 422)
        category_id = payload.get("category_id")
        brand_id = payload.get("brand_id")
        submit_review = bool(payload.get("submit_review"))
        if submit_review and not category_id:
            return fail("提交审核前请选择类目", 42201, 422)
        if category_id is not None:
            category = db.session.get(ProductCategory, int(category_id))
            if category is None:
                return fail("类目不存在", 42201, 422)
        if brand_id is not None:
            brand = db.session.get(ProductBrand, int(brand_id))
            if brand is None:
                return fail("品牌不存在", 42201, 422)

        def parse_money(key: str, default: str = "0") -> Decimal | None:
            raw = payload.get(key, default)
            if raw in (None, ""):
                return Decimal(default)
            try:
                value = Decimal(str(raw))
            except (InvalidOperation, ValueError):
                return None
            if value < 0:
                return None
            return value

        cost_price = parse_money("cost_price", "0")
        sale_price = parse_money("sale_price", "0")
        if cost_price is None or sale_price is None:
            return fail("价格必须为非负数字", 42201, 422)
        currency = str(payload.get("currency") or "CNY").strip().upper()
        if len(currency) != 3:
            return fail("币种无效", 42201, 422)
        try:
            on_hand = int(payload.get("on_hand", 1))
        except (TypeError, ValueError):
            return fail("库存数量无效", 42201, 422)
        if on_hand < 0:
            return fail("库存数量无效", 42201, 422)

        stamp = date.today().strftime("%Y%m%d")
        product_no = None
        for _ in range(12):
            candidate = f"OWN-{stamp}-{secrets.token_hex(3).upper()}"
            exists = db.session.scalar(select(Product.id).where(Product.product_no == candidate))
            if not exists:
                product_no = candidate
                break
        if product_no is None:
            return fail("生成商品编号失败，请重试", 50000, 500)

        user_id = getattr(g, "current_user_id", None)
        product = Product(
            product_no=product_no,
            title=title[:255],
            brand_id=int(brand_id) if brand_id else None,
            category_id=int(category_id) if category_id else None,
            series=(str(payload.get("series") or "").strip() or None),
            article_no=(str(payload.get("article_no") or "").strip() or None),
            model_name=(str(payload.get("model_name") or "").strip() or None),
            color=(str(payload.get("color") or "").strip() or None),
            material=(str(payload.get("material") or "").strip() or None),
            specification=(str(payload.get("specification") or "").strip() or None),
            condition_grade=(str(payload.get("condition_grade") or "").strip() or None),
            defects=(str(payload.get("defects") or "").strip() or None),
            description=(str(payload.get("description") or "").strip() or None),
            review_status="pending_review" if submit_review else "draft",
            lifecycle_status="available",
            source_type="manual",
            attributes={"platform_status": "unknown"},
            created_by=user_id,
            updated_by=user_id,
        )
        db.session.add(product)
        db.session.flush()

        sku = ProductSku(
            product_id=product.id,
            sku_code=product_no,
            cost_price=cost_price,
            sale_price=sale_price,
            currency=currency,
        )
        db.session.add(sku)
        db.session.flush()

        from app.services.inventory import InventoryError, ensure_opening_stock

        try:
            ensure_opening_stock(
                sku.id,
                on_hand,
                event_key=f"inbound:product:{product.product_no}",
                operator_id=user_id,
                remark="建档期初入库",
            )
        except InventoryError as exc:
            db.session.rollback()
            return fail(exc.message, 42201, 422)

        db.session.commit()
        return ok({
            "id": product.id,
            "product_no": product.product_no,
            "title": product.title,
            "review_status": product.review_status,
        })

    CATALOG_SALES_CHANNELS = ("wechat_mp", "fen95", "ebay", "hongbulin")
    LISTING_STATUS_PRIORITY = {"active": 5, "sold": 4, "pending": 3, "failed": 2, "inactive": 1, "none": 0}

    def _listing_display_status(remote_status: str | None, desired_status: str | None) -> str:
        remote = (remote_status or "unknown").lower()
        desired = (desired_status or "draft").lower()
        if remote == "active":
            return "active"
        if remote == "sold":
            return "sold"
        if remote == "failed" or desired == "failed":
            return "failed"
        if remote == "inactive" or desired == "inactive":
            return "inactive"
        return "pending"

    def _product_channel_listings(skus_by_product: dict[int, ProductSku]) -> tuple[dict[int, dict[str, dict]], dict[str, str]]:
        from app.models.entities import Platform, PlatformAccount, PlatformProduct
        from app.services.publishing import listing_offline, sync_state_from_payload

        product_ids = list(skus_by_product.keys())
        if not product_ids:
            return {}, {}
        sku_to_product = {sku.id: product_id for product_id, sku in skus_by_product.items()}
        platform_names = {
            row.code: row.name
            for row in db.session.scalars(select(Platform).where(Platform.code.in_(CATALOG_SALES_CHANNELS))).all()
        }
        listing_rows = db.session.execute(
            select(
                PlatformProduct.sku_id,
                PlatformProduct.id,
                Platform.code,
                PlatformProduct.remote_status,
                PlatformProduct.desired_status,
                PlatformProduct.payload,
            )
            .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(
                PlatformProduct.sku_id.in_(sku_to_product.keys()),
                Platform.code.in_(CATALOG_SALES_CHANNELS),
            )
        ).all()
        by_product: dict[int, dict[str, dict]] = {product_id: {} for product_id in product_ids}
        for sku_id, listing_id, code, remote, desired, payload in listing_rows:
            product_id = sku_to_product.get(sku_id)
            if product_id is None:
                continue
            bucket = _listing_display_status(remote, desired)
            entry = by_product[product_id].setdefault(code, {"status": "none", "listing_ids": []})
            if LISTING_STATUS_PRIORITY[bucket] > LISTING_STATUS_PRIORITY[entry["status"]]:
                entry["status"] = bucket
            if listing_id not in entry["listing_ids"]:
                entry["listing_ids"].append(listing_id)
            sync_state = sync_state_from_payload(payload)
            if sync_state is not None and not listing_offline(remote, desired):
                entry["needs_sync"] = True
                entry["sync_fields"] = sorted(
                    {str(field) for field in entry.get("sync_fields") or []} | set(sync_state.get("fields") or [])
                )
        return by_product, platform_names

    def _serialize_product_channel_listings(
        product_id: int,
        by_product: dict[int, dict[str, dict]],
        platform_names: dict[str, str],
    ) -> list[dict]:
        channels = by_product.get(product_id, {})
        rows = []
        for code in CATALOG_SALES_CHANNELS:
            meta = channels.get(code) or {"status": "none", "listing_ids": []}
            status = meta.get("status", "none")
            listing_ids = meta.get("listing_ids") if isinstance(meta.get("listing_ids"), list) else []
            rows.append(
                {
                    "code": code,
                    "name": platform_names.get(code, code),
                    "status": status,
                    "listing_ids": listing_ids,
                    "can_unpublish": status in {"active", "pending", "failed"} and bool(listing_ids),
                    "needs_sync": bool(meta.get("needs_sync")),
                    "sync_fields": meta.get("sync_fields") or [],
                }
            )
        return rows

    def _channels_inactive(product_id: int, sku: ProductSku) -> bool:
        channel_by, _ = _product_channel_listings({product_id: sku})
        for code in CATALOG_SALES_CHANNELS:
            status = (channel_by.get(product_id, {}).get(code) or {}).get("status", "none")
            if status in {"active", "pending", "sold"}:
                return False
        return True

    @bp.get("/products")
    @permission_required("menu.products")
    def list_products():
        try:
            page = max(1, int(request.args.get("page", "1")))
        except ValueError:
            return fail("页码无效", 42201, 422)
        page = min(page, 100000)
        query = request.args.get("q", "").strip()[:100]
        status = request.args.get("status", "all")
        if status not in {"all", "available", "sold", "archived", "selling", "offline", "draft", "pending_review"}:
            return fail("商品状态无效", 42201, 422)
        origin = request.args.get("origin", "all")
        brand_id = request.args.get("brand_id", type=int)
        category_id = request.args.get("category_id", type=int)
        platforms = {"share", "plums", "zgyp", "huimai", "eco"}
        if origin not in {"all", "owned", *platforms}:
            return fail("商品来源无效", 42201, 422)
        origin_conditions = []
        if origin in platforms:
            origin_conditions.append(Product.source_ref.like(f"django_luxury:{origin}:%"))
        elif origin == "owned":
            origin_conditions.append(or_(Product.source_ref.is_(None), ~Product.source_ref.like("django_luxury:%"),
                                         Product.source_ref.like("django_luxury:procurement_purchaseitem:%")))
        source_status = func.json_unquote(func.json_extract(Product.attributes, "$.platform_status"))
        confirmed_status = or_(source_status.is_(None), source_status != "unknown")
        if status == "archived":
            conditions = [Product.archived_at.is_not(None)]
        elif status == "offline":
            conditions = [source_status == "offline", Product.archived_at.is_(None)]
        else:
            conditions = [Product.archived_at.is_(None)]
        conditions.extend(origin_conditions)
        if brand_id is not None:
            conditions.append(Product.brand_id == brand_id)
        if category_id is not None:
            conditions.append(Product.category_id == category_id)
        if status == "selling":
            conditions.append(source_status == "selling")
        elif status == "draft":
            conditions.append(Product.review_status == "draft")
        elif status == "pending_review":
            conditions.append(Product.review_status == "pending_review")
        elif status in {"available", "sold"}:
            conditions.append(Product.lifecycle_status == status)
            if status == "available":
                conditions.append(confirmed_status)
        if query:
            like = f"%{query}%"
            sku_ids = select(ProductSku.product_id).where(ProductSku.sku_code.like(like))
            conditions.append(or_(Product.product_no.like(like), Product.title.like(like), Product.id.in_(sku_ids)))
        total = db.session.scalar(select(func.count(Product.id)).where(*conditions)) or 0
        rows = db.session.execute(
            select(Product, ProductBrand.name, ProductCategory.name)
            .outerjoin(ProductBrand, Product.brand_id == ProductBrand.id)
            .outerjoin(ProductCategory, Product.category_id == ProductCategory.id)
            .where(*conditions)
            .order_by(Product.created_at.desc(), Product.id.desc())
            .limit(20).offset((page - 1) * 20)
        ).all()
        ids = [product.id for product, _, _ in rows]
        skus = {}
        images = {}
        from app.services.inventory import empty_stock, stock_totals

        if ids:
            for sku in db.session.scalars(select(ProductSku).where(ProductSku.product_id.in_(ids)).order_by(ProductSku.id)):
                skus.setdefault(sku.product_id, sku)
            for image in db.session.scalars(select(ProductImage).where(ProductImage.product_id.in_(ids)).order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)):
                images.setdefault(image.product_id, image)
        stock_by_sku = stock_totals([sku.id for sku in skus.values()])
        channel_by_product, channel_platform_names = _product_channel_listings(skus)
        from app.models.entities import Platform, PlatformAccount, PlatformProduct

        summary = {
            "total": db.session.scalar(select(func.count(Product.id)).where(Product.archived_at.is_(None), *origin_conditions)) or 0,
            "available": db.session.scalar(select(func.count(Product.id)).where(Product.archived_at.is_(None), Product.lifecycle_status == "available", confirmed_status, *origin_conditions)) or 0,
            "sold": db.session.scalar(select(func.count(Product.id)).where(Product.archived_at.is_(None), Product.lifecycle_status == "sold", *origin_conditions)) or 0,
            "archived": db.session.scalar(select(func.count(Product.id)).where(Product.archived_at.is_not(None), *origin_conditions)) or 0,
            "unknown": db.session.scalar(select(func.count(Product.id)).where(Product.archived_at.is_(None), source_status == "unknown", *origin_conditions)) or 0,
            # 上架总数：未归档商品当前在各销售渠道挂售中（remote_status=active）的刊登数
            "listed": db.session.scalar(
                select(func.count(PlatformProduct.id))
                .join(ProductSku, ProductSku.id == PlatformProduct.sku_id)
                .join(Product, Product.id == ProductSku.product_id)
                .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
                .join(Platform, Platform.id == PlatformAccount.platform_id)
                .where(
                    Product.archived_at.is_(None),
                    PlatformProduct.remote_status == "active",
                    Platform.code.in_(CATALOG_SALES_CHANNELS),
                    *origin_conditions,
                )
            )
            or 0,
        }
        from app.services.product_media_storage import product_image_access_url
        from app.services.publishing import fen95_public_from_publish

        items = []
        for product, brand_name, category_name in rows:
            attributes = product.attributes or {}
            source_record = attributes.get("source_record") if isinstance(attributes.get("source_record"), dict) else {}
            fen95_publish = attributes.get("fen95_publish") if isinstance(attributes.get("fen95_publish"), dict) else {}
            ebay_publish = attributes.get("ebay_publish") if isinstance(attributes.get("ebay_publish"), dict) else {}
            platform_status = attributes.get("platform_status")
            platform_sku = attributes.get("platform_sku") or source_record.get("sku")
            sku = skus.get(product.id)
            stock = stock_by_sku.get(sku.id, empty_stock()) if sku is not None else empty_stock()
            can_shelf_up, can_shelf_down = _product_shelf_actions(product, platform_status)
            items.append({
                "id": product.id, "product_no": product.product_no, "title": product.title,
                "brand": brand_name, "category": category_name, "category_id": product.category_id,
                "series": product.series, "color": product.color, "material": product.material,
                "specification": product.specification,
                "article_no": product.article_no, "model_name": product.model_name,
                "condition": product.condition_grade or attributes.get("condition_text"),
                "lifecycle_status": product.lifecycle_status,
                "review_status": product.review_status,
                "origin": next((platform for platform in platforms if (product.source_ref or "").startswith(f"django_luxury:{platform}:")), "owned"),
                "platform_status": platform_status,
                "has_image": product.id in images,
                "image_url": product_image_access_url(product.id, images.get(product.id))
                if product.id in images
                else None,
                "sku_id": sku.id if sku is not None else None,
                "sku_code": sku.sku_code if sku is not None else None,
                "source_sku": platform_sku if isinstance(platform_sku, str) and platform_sku.strip() else None,
                "fen95_properties": fen95_publish.get("properties") if isinstance(fen95_publish.get("properties"), dict) else {},
                "fen95_public": fen95_public_from_publish(fen95_publish),
                "ebay_aspects": ebay_publish.get("aspects") if isinstance(ebay_publish.get("aspects"), dict) else {},
                "cost_price": str(sku.cost_price) if sku is not None else None,
                "sale_price": str(sku.sale_price) if sku is not None else None,
                "currency": sku.currency if sku is not None else None,
                "on_hand": stock["on_hand"],
                "reserved": stock["reserved"],
                "available": stock["available"],
                "created_at": product.created_at.isoformat() if product.created_at else None,
                "can_shelf_up": can_shelf_up,
                "can_shelf_down": can_shelf_down,
                "channel_listings": _serialize_product_channel_listings(
                    product.id, channel_by_product, channel_platform_names
                ),
            })
        return ok({
            "items": items,
            "total": total, "page": page, "page_size": 20, "summary": summary,
        })

    from app.services.publishing import product_shelf_actions as _product_shelf_actions

    def _apply_product_shelf(product: Product, action: str):
        if product.lifecycle_status == "sold":
            return fail("已售商品不能变更上下架状态", 42201, 422)
        attributes = dict(product.attributes or {})
        platform_status = attributes.get("platform_status")
        if action == "up":
            if product.archived_at is None and platform_status == "selling" and product.lifecycle_status == "available":
                return fail("商品已在售", 42201, 422)
            from app.services.inventory import available_for_product

            if available_for_product(product.id) <= 0:
                return fail("可售库存不足，不能挂售", 42201, 422)
            attributes["platform_status"] = "selling"
            product.lifecycle_status = "available"
            product.archived_at = None
        elif action == "down":
            if platform_status == "offline":
                return fail("商品已下架", 42201, 422)
            attributes["platform_status"] = "offline"
        else:
            return fail("操作无效", 42201, 422)
        product.attributes = attributes
        return None

    @bp.post("/products/<int:product_id>/shelf-up")
    @permission_required("publishing.publish")
    def shelf_up_product(product_id: int):
        from app.services.tracing import record_event

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        before = {
            "platform_status": (product.attributes or {}).get("platform_status"),
            "lifecycle_status": product.lifecycle_status,
        }
        error = _apply_product_shelf(product, "up")
        if error is not None:
            return error
        record_event(
            "product",
            product.id,
            "product.shelf_up",
            entity_no=product.product_no,
            message=f"商品挂售：{product.title}",
            detail={
                "before": before,
                "after": {
                    "platform_status": (product.attributes or {}).get("platform_status"),
                    "lifecycle_status": product.lifecycle_status,
                },
            },
        )
        db.session.commit()
        platform_status = (product.attributes or {}).get("platform_status")
        can_shelf_up, can_shelf_down = _product_shelf_actions(product, platform_status)
        return ok({
            "id": product.id,
            "platform_status": platform_status,
            "lifecycle_status": product.lifecycle_status,
            "can_shelf_up": can_shelf_up,
            "can_shelf_down": can_shelf_down,
        })

    @bp.post("/products/<int:product_id>/shelf-down")
    @permission_required("publishing.unpublish")
    def shelf_down_product(product_id: int):
        from flask import g, request

        from app.services.publishing import PublishingError, unpublish_product_listings
        from app.services.tracing import record_event

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        body = request.get_json(silent=True) or {}
        platform_codes = None
        if "platforms" in body:
            raw = body.get("platforms")
            if not isinstance(raw, list) or not raw:
                return fail("platforms 需为非空平台代码数组", 42201, 422)
            platform_codes = [str(code).strip() for code in raw if str(code).strip()]
        before = {
            "platform_status": (product.attributes or {}).get("platform_status"),
            "lifecycle_status": product.lifecycle_status,
        }
        actor_id = getattr(g, "current_user_id", None)
        try:
            unpublish_results = unpublish_product_listings(product_id, platform_codes, actor_id=actor_id)
        except PublishingError as exc:
            return fail(str(exc), 42202, 422)
        sku = db.session.scalar(
            select(ProductSku).where(ProductSku.product_id == product_id).order_by(ProductSku.id).limit(1)
        )
        local_offline = body.get("local_offline")
        if local_offline is None:
            local_offline = platform_codes is None
        if sku is not None and not local_offline and _channels_inactive(product_id, sku):
            local_offline = True
        if local_offline and (product.attributes or {}).get("platform_status") != "offline":
            error = _apply_product_shelf(product, "down")
            if error is not None and platform_codes is None:
                return error
        record_event(
            "product",
            product.id,
            "product.shelf_down",
            entity_no=product.product_no,
            message=f"商品下架：{product.title}",
            detail={
                "before": before,
                "platforms": platform_codes,
                "unpublish": unpublish_results,
                "after": {
                    "platform_status": (product.attributes or {}).get("platform_status"),
                    "lifecycle_status": product.lifecycle_status,
                },
            },
        )
        db.session.commit()
        platform_status = (product.attributes or {}).get("platform_status")
        can_shelf_up, can_shelf_down = _product_shelf_actions(product, platform_status)
        channel_listings: list[dict] = []
        if sku is not None:
            channel_by, names = _product_channel_listings({product_id: sku})
            channel_listings = _serialize_product_channel_listings(product_id, channel_by, names)
        return ok({
            "id": product.id,
            "platform_status": platform_status,
            "lifecycle_status": product.lifecycle_status,
            "can_shelf_up": can_shelf_up,
            "can_shelf_down": can_shelf_down,
            "channel_listings": channel_listings,
            "unpublish": unpublish_results,
        })

    @bp.delete("/products/<int:product_id>")
    @permission_required("product.archive")
    def archive_product(product_id: int):
        """删除商品（归档）：已上架（在售/挂售中）的商品需先下架；采购单等关联记录保留。"""
        from sqlalchemy import and_, or_

        from app.common.time import utcnow
        from app.models.entities import Platform, PlatformAccount, PlatformProduct, ProcurementOrder, ProductSku
        from app.services.tracing import record_event

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        if product.archived_at is not None:
            return ok({"id": product.id, "archived": True}, message="商品已删除")
        if product.lifecycle_status == "sold":
            return fail("已售商品不能删除", 42201, 422)
        attributes = dict(product.attributes or {})
        if attributes.get("platform_status") == "selling":
            return fail("商品仍在售，请先下架再删除", 42201, 422)
        # 挂售记录在售/挂售中也视为已上架：与挂售记录删除的拦截口径保持一致
        sku_ids = db.session.scalars(select(ProductSku.id).where(ProductSku.product_id == product_id)).all()
        if sku_ids:
            listed_platforms = db.session.execute(
                select(Platform.name)
                .join(PlatformAccount, PlatformAccount.platform_id == Platform.id)
                .join(PlatformProduct, PlatformProduct.account_id == PlatformAccount.id)
                .where(
                    PlatformProduct.sku_id.in_(sku_ids),
                    or_(
                        PlatformProduct.desired_status == "publishing",
                        and_(
                            func.lower(func.coalesce(PlatformProduct.desired_status, "")) != "inactive",
                            func.lower(func.coalesce(PlatformProduct.remote_status, "")).in_(("active", "pending", "listed")),
                        ),
                    ),
                )
                .distinct()
            ).scalars().all()
            if listed_platforms:
                return fail(
                    f"商品已在 {'、'.join(listed_platforms)} 上架，请先下架后再删除",
                    42201,
                    422,
                )
        procurement_orders = db.session.scalars(
            select(ProcurementOrder)
            .where(
                ProcurementOrder.product_id == product_id,
                ProcurementOrder.status != "cancelled",
            )
            .with_for_update()
        ).all()
        product.archived_at = utcnow()
        product.lifecycle_status = "archived"
        attributes["platform_status"] = "offline"
        product.attributes = attributes
        # 商品删除后，关联采购单同步取消（采购管理状态与商品保持一致；库存流水保留不回退）
        for order in procurement_orders:
            previous_status = order.status
            order.status = "cancelled"
            record_event(
                "procurement",
                order.id,
                "procurement.cancelled",
                entity_no=order.procurement_no,
                message=f"采购单已取消（商品删除）：{product.title}",
                detail={"previous_status": previous_status, "reason": "product_archived"},
            )
        record_event(
            "product",
            product.id,
            "product.archive",
            entity_no=product.product_no,
            message=f"删除商品（归档）：{product.title}",
            detail={"procurement_orders": len(procurement_orders)},
        )
        db.session.commit()
        message = "商品已删除"
        if procurement_orders:
            message = f"商品已删除（归档），关联的 {len(procurement_orders)} 张采购单已同步取消"
        return ok(
            {"id": product.id, "archived": True, "procurement_orders": len(procurement_orders)},
            message=message,
        )

    @bp.get("/products/<int:product_id>/image")
    @permission_required("menu.products", "menu.procurement", mode="any")
    def product_image(product_id: int):
        image = db.session.scalar(select(ProductImage).where(ProductImage.product_id == product_id).order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id))
        return serve_product_image(image)

    def serve_product_image(image):
        from app.services.product_media_storage import make_product_image_response

        if image is None:
            return fail("商品图片不存在", 40400, 404)
        response = make_product_image_response(image, cache_control="private, max-age=300", public=False)
        if response is None:
            return fail("商品图片文件不存在", 40400, 404)
        return response

    @bp.get("/products/<int:product_id>/images/<int:image_id>")
    @permission_required("menu.products", "menu.procurement", mode="any")
    def product_gallery_image(product_id: int, image_id: int):
        image = db.session.scalar(select(ProductImage).where(ProductImage.id == image_id, ProductImage.product_id == product_id))
        return serve_product_image(image)

    @bp.get("/products/<int:product_id>/listing-template")
    @permission_required("menu.publishing", "menu.products", "publishing.publish", mode="any")
    def product_listing_template(product_id: int):
        from flask import request

        from app.services.listing_description_template import build_listing_description_template

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        lang = (request.args.get("lang") or "en").strip().lower()
        translate_arg = (request.args.get("translate") or "1").strip().lower()
        translate = translate_arg not in ("0", "false", "no")
        data = build_listing_description_template(product, lang=lang, translate=translate)
        return ok(data)

    @bp.put("/products/<int:product_id>")
    @permission_required("product.update")
    def update_product(product_id: int):
        """更新商品资料：基本信息、描述、价格与商品图片（支持 multipart 上传）。"""
        import json
        from decimal import Decimal, InvalidOperation
        from typing import Any

        from flask import g

        from app.services.product_media_storage import revert_stored_image
        from app.services.product_image_update import (
            apply_platform_image_changes,
            delete_image_files_by_keys,
            parse_image_id_list,
            read_upload_image,
            read_upload_images,
        )
        from app.services.publishing import (
            mark_product_listings_stale,
            product_sync_changes,
            product_sync_snapshot,
        )
        from app.services.tracing import record_event

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        if product.archived_at is not None or product.lifecycle_status == "archived":
            return fail("商品已归档，不能编辑", 42201, 422)
        sku = db.session.scalar(
            select(ProductSku).where(ProductSku.product_id == product_id).order_by(ProductSku.id).limit(1)
        )
        sync_before = product_sync_snapshot(product, sku)

        upload = None
        detail_uploads: list[Any] = []
        if request.content_type and "multipart/form-data" in request.content_type:
            try:
                body = json.loads(request.form.get("payload") or "{}")
            except json.JSONDecodeError:
                return fail("商品资料格式无效", 42201, 422)
            upload = request.files.get("image")
            detail_uploads = request.files.getlist("images")
        else:
            body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return fail("请求数据无效", 42201, 422)

        image = None
        if upload is not None and getattr(upload, "filename", ""):
            parsed_image = read_upload_image(upload)
            if isinstance(parsed_image, str):
                return fail(parsed_image, 42201, 422)
            image = parsed_image
        detail_images, upload_error = read_upload_images(detail_uploads)
        if upload_error is not None:
            return fail(upload_error, 42201, 422)
        remove_image_ids, remove_error = parse_image_id_list(body.get("remove_image_ids"))
        if remove_error is not None:
            return fail(remove_error, 42201, 422)
        image_order, order_error = parse_image_id_list(body.get("image_order"))
        if order_error is not None:
            return fail(order_error, 42201, 422)
        promote_image_id = None
        if body.get("promote_image_id") not in (None, ""):
            try:
                promote_image_id = int(body.get("promote_image_id"))
            except (TypeError, ValueError):
                return fail("设为的图片无效", 42201, 422)

        def _price(raw, label: str):
            try:
                value = Decimal(str(raw))
            except (InvalidOperation, ValueError):
                return None, fail(f"{label}格式无效", 42201, 422)
            if value < 0:
                return None, fail(f"{label}不能为负数", 42201, 422)
            return value, None

        updated_fields: list[str] = []
        attributes = dict(product.attributes or {})
        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                return fail("商品标题不能为空", 42201, 422)
            product.title = title[:255]
            updated_fields.append("title")
        for key, limit in (
            ("series", 128), ("article_no", 128), ("model_name", 128),
            ("color", 64), ("material", 128),
            ("specification", 255), ("condition_grade", 32),
        ):
            if key in body:
                raw = body.get(key)
                value = str(raw).strip() if raw is not None else ""
                setattr(product, key, value[:limit] or None)
                updated_fields.append(key)
        if "description" in body:
            raw = body.get("description")
            product.description = str(raw).strip() if raw is not None else None
            updated_fields.append("description")
        if "defects" in body:
            raw = body.get("defects")
            defects_text = str(raw).strip() if raw is not None else ""
            product.defects = defects_text[:2000] or None
            updated_fields.append("defects")
            # 同步覆盖导入缓存中的瑕疵数据，保证详情页与采购管理读取到同一份内容
            attributes.pop("flaws", None)
            source_detail = attributes.get("source_detail")
            if isinstance(source_detail, dict) and "flaws" in source_detail:
                source_detail = dict(source_detail)
                if defects_text:
                    source_detail["flaws"] = defects_text[:2000]
                else:
                    source_detail.pop("flaws", None)
                attributes["source_detail"] = source_detail

        if "ebay_aspects" in body:
            raw_aspects = body["ebay_aspects"]
            if not isinstance(raw_aspects, dict) or len(raw_aspects) > 100:
                return fail("类目属性格式无效", 42201, 422)
            cleaned_aspects = {}
            for name, raw_value in raw_aspects.items():
                if not isinstance(name, str) or not isinstance(raw_value, str) or len(name) > 128 or len(raw_value) > 512:
                    return fail("类目属性格式无效", 42201, 422)
                if name.strip() and raw_value.strip():
                    cleaned_aspects[name.strip()] = [raw_value.strip()]
            ebay_publish = attributes.get("ebay_publish")
            ebay_publish = dict(ebay_publish) if isinstance(ebay_publish, dict) else {}
            if cleaned_aspects:
                ebay_publish["aspects"] = cleaned_aspects
            else:
                ebay_publish.pop("aspects", None)
            if ebay_publish:
                attributes["ebay_publish"] = ebay_publish
            else:
                attributes.pop("ebay_publish", None)
            updated_fields.append("ebay_aspects")

        if "fen95_properties" in body:
            raw_properties = body["fen95_properties"]
            if not isinstance(raw_properties, dict) or len(raw_properties) > 100:
                return fail("95分属性格式无效", 42201, 422)
            cleaned_properties: dict[str, str] = {}
            for property_id, raw_value in raw_properties.items():
                try:
                    key = str(int(property_id))
                except (TypeError, ValueError):
                    return fail("95分属性格式无效", 42201, 422)
                if not isinstance(raw_value, str) or len(raw_value) > 512:
                    return fail("95分属性格式无效", 42201, 422)
                if raw_value.strip():
                    cleaned_properties[key] = raw_value.strip()
            fen95_publish = attributes.get("fen95_publish")
            fen95_publish = dict(fen95_publish) if isinstance(fen95_publish, dict) else {}
            if cleaned_properties:
                fen95_publish["properties"] = cleaned_properties
            else:
                fen95_publish.pop("properties", None)
            if fen95_publish:
                attributes["fen95_publish"] = fen95_publish
            else:
                attributes.pop("fen95_publish", None)
            updated_fields.append("fen95_properties")

        if "fen95_public" in body:
            raw_public = body["fen95_public"]
            if not isinstance(raw_public, dict):
                return fail("95分公共属性格式无效", 42201, 422)
            from app.services.publishing import FEN95_PUBLIC_KEYS, clean_fen95_public

            cleaned_public = clean_fen95_public(raw_public)
            fen95_publish = attributes.get("fen95_publish")
            fen95_publish = dict(fen95_publish) if isinstance(fen95_publish, dict) else {}
            # 整体替换公共属性：未填的字段从 fen95_publish 移除
            for key in FEN95_PUBLIC_KEYS:
                fen95_publish.pop(key, None)
            fen95_publish.update(cleaned_public)
            if fen95_publish:
                attributes["fen95_publish"] = fen95_publish
            else:
                attributes.pop("fen95_publish", None)
            updated_fields.append("fen95_public")

        if "wechat_mp_attributes" in body:
            if not isinstance(body["wechat_mp_attributes"], dict):
                return fail("小程序属性格式无效", 42201, 422)
            from app.api.procurement import _apply_wechat_mp_attributes

            product.attributes = attributes
            _apply_wechat_mp_attributes(product, {"wechat_mp_attributes": body["wechat_mp_attributes"]})
            attributes = dict(product.attributes or {})
            updated_fields.append("wechat_mp_attributes")

        for key, model_cls, label in (
            ("brand_id", ProductBrand, "品牌"),
            ("category_id", ProductCategory, "类目"),
        ):
            if key in body:
                raw = body.get(key)
                if raw in (None, ""):
                    setattr(product, key, None)
                else:
                    try:
                        target_id = int(raw)
                    except (TypeError, ValueError):
                        return fail(f"{label}无效", 42201, 422)
                    if db.session.get(model_cls, target_id) is None:
                        return fail(f"{label}不存在", 42201, 422)
                    setattr(product, key, target_id)
                updated_fields.append(key)

        for key, label in (("market_price", "参考价"), ("settlement_price", "到手价")):
            if key not in body:
                continue
            raw = body.get(key)
            if raw in (None, ""):
                attributes.pop(key, None)
            else:
                value, error = _price(raw, label)
                if error is not None:
                    return error
                attributes[key] = f"{value:.2f}"
            updated_fields.append(key)
        product.attributes = attributes

        for key, label in (("cost_price", "采购价"), ("sale_price", "售价")):
            if key not in body or body.get(key) in (None, ""):
                continue
            value, error = _price(body.get(key), label)
            if error is not None:
                return error
            if sku is None:
                return fail("商品没有 SKU，无法修改价格", 42201, 422)
            setattr(sku, key, value)
            updated_fields.append(key)

        image_changed = bool(
            image is not None
            or detail_images
            or remove_image_ids
            or promote_image_id is not None
            or image_order
        )
        if not updated_fields and not image_changed:
            return fail("没有可更新的字段", 42201, 422)
        written_images = []
        deleted_keys: list[str] = []
        if image_changed:
            try:
                written_images, deleted_keys = apply_platform_image_changes(
                    product,
                    image=image,
                    detail_images=detail_images,
                    remove_ids=remove_image_ids,
                    promote_id=promote_image_id,
                    order_ids=image_order,
                )
            except ValueError as exc:
                db.session.rollback()
                return fail(str(exc), 42201, 422)
            updated_fields.append("images")
        # 商品资料实际变化后，把已上架渠道标记为「待同步」，由人工确认后重新挂售覆盖远端
        sync_changed = product_sync_changes(
            sync_before,
            product_sync_snapshot(product, sku),
            extra={"images"} if image_changed else None,
        )
        if sync_changed:
            mark_product_listings_stale(
                product.id,
                sync_changed,
                actor_id=getattr(g, "current_user_id", None),
                commit=False,
            )
        product.updated_by = getattr(g, "current_user_id", None)
        record_event(
            "product", product.id, "product.update",
            entity_no=product.product_no,
            message=f"更新商品资料：{product.title}",
            detail={"fields": updated_fields},
        )
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail("保存商品资料失败，请重试", 40901, 409)
        if deleted_keys:
            try:
                delete_image_files_by_keys(deleted_keys)
            except Exception:  # 文件清理失败不影响本次修改
                pass
        return ok({"id": product.id, "title": product.title, "fields": updated_fields}, message="商品已更新")

    @bp.post("/products/<int:product_id>/republish")
    @permission_required("product.update")
    def republish_product_listings(product_id: int):
        """保存资料后重新上架：对已上架渠道用最新商品资料重新发布。

        eBay / 小程序 / 红布林 支持原地重新发布并覆盖远端资料；
        95分挂售需先在挂售记录下架，再通过「修改商品信息」提交审核，此处跳过。
        """
        from app.models.entities import Platform, PlatformAccount, PlatformProduct
        from app.services.publishing import PublishingError, publish_platform_product

        product = db.session.get(Product, product_id)
        if product is None:
            return fail("商品不存在", 40400, 404)
        sku_ids = list(db.session.scalars(select(ProductSku.id).where(ProductSku.product_id == product_id)).all())
        if not sku_ids:
            return fail("商品缺少 SKU，无法重新上架", 42201, 422)
        rows = db.session.execute(
            select(PlatformProduct, Platform.code, Platform.name)
            .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(PlatformProduct.sku_id.in_(sku_ids))
            .order_by(PlatformProduct.id)
        ).all()
        results = []
        for listing, code, platform_name in rows:
            if _listing_display_status(listing.remote_status, listing.desired_status) != "active":
                continue
            if code == "fen95":
                results.append({
                    "listing_id": listing.id, "platform": code, "platform_name": platform_name,
                    "ok": False, "skipped": True,
                    "error": "95分需先在挂售记录下架，再修改商品信息提交审核",
                })
                continue
            try:
                publish_platform_product(listing.account_id, listing.sku_id, price=listing.price)
                results.append({
                    "listing_id": listing.id, "platform": code, "platform_name": platform_name,
                    "ok": True, "skipped": False, "error": None,
                })
            except (PublishingError, ValueError, TypeError) as exc:
                results.append({
                    "listing_id": listing.id, "platform": code, "platform_name": platform_name,
                    "ok": False, "skipped": False, "error": str(exc)[:300],
                })
        succeeded = sum(1 for row in results if row["ok"])
        failed = sum(1 for row in results if not row["ok"] and not row["skipped"])
        skipped = sum(1 for row in results if row["skipped"])
        return ok({"results": results, "succeeded": succeeded, "failed": failed, "skipped": skipped})

    @bp.get("/products/<int:product_id>")
    @permission_required("menu.products", "procurement.update", mode="any")
    def product_detail(product_id: int):
        row = db.session.execute(
            select(Product, ProductBrand.name, ProductCategory.name)
            .outerjoin(ProductBrand, Product.brand_id == ProductBrand.id)
            .outerjoin(ProductCategory, Product.category_id == ProductCategory.id)
            .where(Product.id == product_id)
        ).first()
        if row is None:
            return fail("商品不存在", 40400, 404)
        product, brand_name, category_name = row
        skus = db.session.scalars(select(ProductSku).where(ProductSku.product_id == product_id).order_by(ProductSku.id)).all()
        images = db.session.scalars(select(ProductImage).where(ProductImage.product_id == product_id).order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)).all()
        from app.services.publishing import fen95_public_from_publish

        attributes = product.attributes or {}
        source_record = attributes.get("source_record") or {}
        source_detail = attributes.get("source_detail") or {}
        ebay_publish = attributes.get("ebay_publish") if isinstance(attributes.get("ebay_publish"), dict) else {}
        fen95_publish = attributes.get("fen95_publish") if isinstance(attributes.get("fen95_publish"), dict) else {}
        source_ref = product.source_ref or ""
        platforms = {"share", "plums", "zgyp", "huimai", "eco"}
        origin = next((platform for platform in platforms if source_ref.startswith(f"django_luxury:{platform}:")), "owned")
        image_hosts = {"share": {"img.goshare2.com"}, "plums": {"imgcdn.aplum.com"},
                       "zgyp": {"file.jiuzhuan.online", "f.sheshouduo.cn"},
                       "huimai": {"qiniu.huimaihuishou.com"}, "eco": {"assets.ecoauc.com"}}
        def safe_image_urls(candidates):
            safe = []
            if not isinstance(candidates, list):
                return safe
            for candidate in candidates:
                url = candidate.get("image_url") if isinstance(candidate, dict) else candidate
                if isinstance(url, str) and len(url) <= 1000:
                    parsed = urlparse(url)
                    if parsed.scheme == "https" and parsed.hostname in image_hosts.get(origin, set()) and not any(item["url"] == url for item in safe):
                        safe.append({"url": url, "label": candidate.get("label") if isinstance(candidate, dict) else ""})
                if len(safe) >= 30:
                    break
            return safe
        source_images = attributes.get("detail_image_urls") or source_detail.get("product_images") or []
        detail_images = safe_image_urls(source_images)
        flaw_images = safe_image_urls(attributes.get("flaw_image_urls") or source_detail.get("flaw_images") or [])
        primary_sku = skus[0] if skus else None
        from app.services.inventory import empty_stock, stock_totals
        from app.services.product_media_storage import product_image_access_url

        sku_stock = stock_totals([sku.id for sku in skus])
        stock = empty_stock()
        for row in sku_stock.values():
            stock["on_hand"] += row["on_hand"]
            stock["reserved"] += row["reserved"]
            stock["available"] += row["available"]
        channel_by, channel_names = (
            _product_channel_listings({product.id: primary_sku}) if primary_sku is not None else ({}, {})
        )
        return ok({
            "id": product.id, "product_no": product.product_no, "title": product.title,
            "brand_id": product.brand_id, "category_id": product.category_id,
            "brand": brand_name, "category": category_name, "series": product.series,
            "article_no": product.article_no, "model_name": product.model_name,
            "color": product.color, "material": product.material,
            "specification": product.specification,
            "condition_grade": product.condition_grade,
            "condition": product.condition_grade or attributes.get("condition_text") or source_record.get("degree_name"),
            "sale_price": str(primary_sku.sale_price) if primary_sku is not None else None,
            "description": product.description or attributes.get("condition_description") or source_detail.get("condition_description"),
            "defects": source_detail.get("flaws") or product.defects or attributes.get("flaws"),
            "accessories": attributes.get("accessories") or source_detail.get("accessories"),
            "care_note": attributes.get("care_note"),
            "authenticated": attributes.get("authenticated"),
            "wechat_mp_series_id": attributes.get("wechat_mp_series_id"),
            "wechat_mp_series_name": attributes.get("wechat_mp_series_name"),
            "wechat_mp_category_id": attributes.get("wechat_mp_category_id"),
            "wechat_mp_category_name": attributes.get("wechat_mp_category_name"),
            "wechat_mp_condition": attributes.get("wechat_mp_condition"),
            "wechat_mp_specs": attributes.get("wechat_mp_specs"),
            "origin": origin, "platform_status": attributes.get("platform_status"),
            "lifecycle_status": product.lifecycle_status,
            "source_sku": attributes.get("platform_sku") or source_record.get("sku"),
            "platform_item_id": attributes.get("platform_item_id"),
            "store": attributes.get("store"),
            "release_date": attributes.get("release_date") or source_record.get("release_date"),
            "sold_at": attributes.get("sold_at") or source_record.get("sold_at") or source_record.get("sold_date"),
            "market_price": attributes.get("market_price") or source_record.get("market_price"),
            "settlement_price": attributes.get("settlement_price") or source_record.get("settlement_price"),
            "source_url": source_record.get("source_url"),
            "details": attributes.get("detail_attributes") or source_detail.get("attributes") or {},
            "ebay_aspects": ebay_publish.get("aspects") if isinstance(ebay_publish.get("aspects"), dict) else {},
            "fen95_properties": fen95_publish.get("properties") if isinstance(fen95_publish.get("properties"), dict) else {},
            "fen95_public": fen95_public_from_publish(fen95_publish),
            "maintenance": source_detail.get("maintenance"),
            "inspection_details": source_detail.get("inspection_details"),
            "inspected_at": source_detail.get("inspected_at"),
            "stock": stock,
            "channel_listings": _serialize_product_channel_listings(product.id, channel_by, channel_names),
            "skus": [{"id": sku.id, "code": sku.sku_code, "cost_price": str(sku.cost_price),
                      "sale_price": str(sku.sale_price), "currency": sku.currency,
                      **sku_stock.get(sku.id, empty_stock())} for sku in skus],
            "images": [{"id": image.id, "is_primary": image.is_primary,
                        "width": image.width, "height": image.height,
                        "url": product_image_access_url(product.id, image)} for image in images],
            "detail_images": detail_images,
            "flaw_images": flaw_images,
            "created_at": product.created_at.isoformat() if product.created_at else None,
            "updated_at": product.updated_at.isoformat() if product.updated_at else None,
        })

    def _taxonomy_status_filter(default: str = "enabled"):
        status_filter = (request.args.get("status") or default).strip()
        if status_filter not in {"all", "enabled", "disabled"}:
            return None, fail("状态筛选无效", 42201, 422)
        return status_filter, None

    @bp.get("/brands")
    @permission_required("menu.brands", "product.create", mode="any")
    def list_brands():
        query_text = (request.args.get("q") or "").strip()
        selected_id = request.args.get("id", type=int)
        page = request.args.get("page", type=int)
        status_filter, status_error = _taxonomy_status_filter()
        if status_error is not None:
            return status_error

        conditions = []
        if status_filter != "all":
            conditions.append(ProductBrand.status == status_filter)
        if query_text:
            pattern = f"%{query_text}%"
            conditions.append(or_(ProductBrand.name.ilike(pattern), ProductBrand.normalized_name.ilike(pattern)))

        stmt = select(ProductBrand).where(*conditions).order_by(ProductBrand.name)
        page_size = None
        if page is not None:
            page = max(1, min(page, 100000))
            page_size = request.args.get("page_size", type=int) or 20
            page_size = max(1, min(page_size, 100))
            total = db.session.scalar(select(func.count(ProductBrand.id)).where(*conditions)) or 0
            brands = list(db.session.scalars(stmt.limit(page_size).offset((page - 1) * page_size)).all())
            if status_filter == "enabled":
                enabled_count, disabled_count = total, 0
            elif status_filter == "disabled":
                enabled_count, disabled_count = 0, total
            else:
                enabled_count = db.session.scalar(
                    select(func.count(ProductBrand.id)).where(*conditions, ProductBrand.status == "enabled")
                ) or 0
                disabled_count = total - enabled_count
        else:
            limit = request.args.get("limit", type=int) or (80 if query_text else 500)
            limit = max(1, min(limit, 500))
            brands = list(db.session.scalars(stmt.limit(limit)).all())
            if selected_id and selected_id not in {brand.id for brand in brands}:
                selected = db.session.get(ProductBrand, selected_id)
                if selected is not None and (status_filter == "all" or selected.status == status_filter):
                    brands.insert(0, selected)
            total = len(brands)
            enabled_count = sum(1 for brand in brands if brand.status == "enabled")
            disabled_count = len(brands) - enabled_count

        brand_ids = [brand.id for brand in brands]
        counts: dict[int, int] = {}
        if brand_ids:
            counts = dict(
                db.session.execute(
                    select(Product.brand_id, func.count(Product.id))
                    .where(Product.brand_id.in_(brand_ids))
                    .group_by(Product.brand_id)
                ).all()
            )
        from app.services.fen95_base_data import (
            fen95_brand_categories,
            fen95_brand_directory,
            match_ids_in_directory,
        )
        from app.services.order_sync import get_fen95_account

        fen95_account = get_fen95_account()
        fen95_account_id = fen95_account.id if fen95_account else None
        fen95_directory = fen95_brand_directory(fen95_account_id)
        fen95_category_map = fen95_brand_categories(fen95_account_id)

        def _brand_fen95_fields(brand: ProductBrand) -> tuple[list[int], str]:
            ids = [brand.fen95_brand_id] if brand.fen95_brand_id is not None else match_ids_in_directory(brand.name, fen95_directory)
            merged: list[str] = []
            for remote_id in ids:
                for part in (fen95_category_map.get(remote_id) or "").split("、"):
                    part = part.strip()
                    if part and part not in merged:
                        merged.append(part)
            return ids, "、".join(merged)

        return ok(
            {
                "items": [
                    _serialize_brand_row(brand, counts.get(brand.id, 0), *_brand_fen95_fields(brand))
                    for brand in brands
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
                "summary": {"enabled": enabled_count, "disabled": disabled_count},
            }
        )

    @bp.get("/brands/resolve")
    @permission_required("menu.brands", "product.create", mode="any")
    def resolve_brand():
        """把单一写法（如 Chanel / 香奈儿 / LV）解析到品牌字典中的品牌。

        品牌字典名称为「英文|中文」组合，AI 识别等场景只会给出单一写法，
        按别名段匹配后返回对应品牌，供前端自动选中。
        """
        from app.services.recognition import resolve_brand_id

        name = (request.args.get("name") or "").strip()
        if not name:
            return ok({"id": None, "name": None})
        from app.models.entities import ProductBrand

        brand_id = resolve_brand_id(name)
        brand = db.session.get(ProductBrand, brand_id) if brand_id else None
        return ok({"id": brand.id if brand else None, "name": brand.name if brand else None})

    def _is_multipart() -> bool:
        content_type = str(request.content_type or "").lower()
        return "multipart/form-data" in content_type

    def _brand_name_from_request() -> str:
        if _is_multipart():
            return (request.form.get("name") or "").strip()
        payload = request.get_json(silent=True) or {}
        return (payload.get("name") or "").strip()

    def _brand_miniprogram_id_from_request() -> tuple[bool, str | None]:
        """返回 (是否提供该字段, 规整后的值)。空串视为清除映射。"""
        if _is_multipart():
            if "miniprogram_brand_id" not in request.form:
                return False, None
            raw = request.form.get("miniprogram_brand_id")
        else:
            payload = request.get_json(silent=True) or {}
            if "miniprogram_brand_id" not in payload:
                return False, None
            raw = payload.get("miniprogram_brand_id")
        value = str(raw or "").strip()
        return True, value or None

    def _brand_fen95_id_from_request() -> tuple[bool, int | None, str | None]:
        from app.models.entities import Fen95BaseData

        payload = request.form if _is_multipart() else (request.get_json(silent=True) or {})
        if "fen95_brand_id" not in payload:
            return False, None, None
        raw = str(payload.get("fen95_brand_id") or "").strip()
        if not raw:
            return True, None, None
        try:
            value = int(raw)
        except ValueError:
            return True, None, "95分品牌 ID 无效"
        if value <= 0:
            return True, None, "95分品牌 ID 无效"
        from app.services.order_sync import get_fen95_account
        account = get_fen95_account()
        if account is None or db.session.scalar(select(Fen95BaseData.id).where(
            Fen95BaseData.account_id == account.id,
            Fen95BaseData.data_type == "brand",
            Fen95BaseData.remote_id == value,
        )) is None:
            return True, None, "95分品牌不存在"
        return True, value, None

    def _serialize_brand_row(
        brand: ProductBrand,
        product_count: int = 0,
        fen95_ids: list[int] | None = None,
        fen95_categories: str = "",
    ) -> dict:
        return {
            "id": brand.id,
            "name": brand.name,
            "normalized_name": brand.normalized_name,
            "miniprogram_brand_id": brand.miniprogram_brand_id,
            "fen95_brand_id": brand.fen95_brand_id,
            "status": brand.status,
            "product_count": product_count,
            "has_logo": bool(brand.logo_object_key),
            "fen95_ids": fen95_ids or [],
            "fen95_categories": fen95_categories or "",
        }

    @bp.post("/brands")
    @permission_required("product.update")
    def create_brand():
        from app.services import brand_media

        name = _brand_name_from_request()
        if not name or len(name) > 128:
            return fail("品牌名称无效", 42201, 422)
        normalized = name.casefold()
        existing = db.session.scalar(select(ProductBrand).where(ProductBrand.normalized_name == normalized))
        if existing is not None:
            return fail("品牌已存在", 42202, 422)
        miniprogram_provided, miniprogram_brand_id = _brand_miniprogram_id_from_request()
        if miniprogram_provided and miniprogram_brand_id is not None:
            if len(miniprogram_brand_id) > 64:
                return fail("小程序品牌 ID 无效", 42204, 422)
            mapped = db.session.scalar(
                select(ProductBrand).where(ProductBrand.miniprogram_brand_id == miniprogram_brand_id)
            )
            if mapped is not None:
                return fail("小程序品牌 ID 已被其他品牌映射", 42205, 422)
        fen95_provided, fen95_brand_id, fen95_error = _brand_fen95_id_from_request()
        if fen95_error:
            return fail(fen95_error, 42204, 422)
        if fen95_brand_id is not None and db.session.scalar(select(ProductBrand.id).where(ProductBrand.fen95_brand_id == fen95_brand_id)) is not None:
            return fail("95分品牌 ID 已被其他品牌映射", 42205, 422)
        brand = ProductBrand(name=name, normalized_name=normalized, status="enabled")
        if miniprogram_provided:
            brand.miniprogram_brand_id = miniprogram_brand_id
        if fen95_provided:
            brand.fen95_brand_id = fen95_brand_id
        db.session.add(brand)
        db.session.flush()
        logo = request.files.get("logo") if _is_multipart() else None
        if logo is not None and getattr(logo, "filename", ""):
            logo_error = brand_media.apply_logo_upload(brand, logo)
            if logo_error is not None:
                db.session.rollback()
                return fail(logo_error, 42203, 422)
        db.session.commit()
        return ok(_serialize_brand_row(brand, 0), status=201)

    @bp.put("/brands/<int:brand_id>")
    @permission_required("product.update")
    def update_brand(brand_id: int):
        from app.services import brand_media

        brand = db.session.get(ProductBrand, brand_id)
        if brand is None:
            return fail("品牌不存在", 40400, 404)

        if _is_multipart():
            name = (request.form.get("name") or brand.name).strip()
            status = (request.form.get("status") or brand.status).strip()
            remove_logo = str(request.form.get("remove_logo") or "").lower() in {"1", "true", "yes"}
            logo = request.files.get("logo")
        else:
            payload = request.get_json(silent=True) or {}
            name = (payload.get("name") or brand.name).strip()
            status = (payload.get("status") or brand.status).strip()
            remove_logo = bool(payload.get("remove_logo"))
            logo = None

        if status not in {"enabled", "disabled"}:
            return fail("状态无效", 42201, 422)
        if not name or len(name) > 128:
            return fail("品牌名称无效", 42201, 422)
        normalized = name.casefold()
        if normalized != brand.normalized_name:
            existing = db.session.scalar(
                select(ProductBrand).where(ProductBrand.normalized_name == normalized, ProductBrand.id != brand.id)
            )
            if existing is not None:
                return fail("品牌已存在", 42202, 422)
            brand.normalized_name = normalized
        brand.name = name
        brand.status = status

        miniprogram_provided, miniprogram_brand_id = _brand_miniprogram_id_from_request()
        if miniprogram_provided:
            if miniprogram_brand_id is not None:
                if len(miniprogram_brand_id) > 64:
                    return fail("小程序品牌 ID 无效", 42204, 422)
                mapped = db.session.scalar(
                    select(ProductBrand).where(
                        ProductBrand.miniprogram_brand_id == miniprogram_brand_id,
                        ProductBrand.id != brand.id,
                    )
                )
                if mapped is not None:
                    return fail("小程序品牌 ID 已被其他品牌映射", 42205, 422)
            brand.miniprogram_brand_id = miniprogram_brand_id

        fen95_provided, fen95_brand_id, fen95_error = _brand_fen95_id_from_request()
        if fen95_error:
            return fail(fen95_error, 42204, 422)
        if fen95_brand_id is not None and db.session.scalar(select(ProductBrand.id).where(ProductBrand.fen95_brand_id == fen95_brand_id, ProductBrand.id != brand.id)) is not None:
            return fail("95分品牌 ID 已被其他品牌映射", 42205, 422)
        if fen95_provided:
            brand.fen95_brand_id = fen95_brand_id

        if remove_logo:
            brand_media.clear_logo(brand)
        if logo is not None and getattr(logo, "filename", ""):
            logo_error = brand_media.apply_logo_upload(brand, logo)
            if logo_error is not None:
                return fail(logo_error, 42203, 422)

        product_count = db.session.scalar(select(func.count(Product.id)).where(Product.brand_id == brand.id)) or 0
        db.session.commit()
        return ok(_serialize_brand_row(brand, product_count))

    @bp.get("/brands/<int:brand_id>/logo")
    @permission_required("menu.brands", "product.create", mode="any")
    def get_brand_logo(brand_id: int):
        from app.services import brand_media

        brand = db.session.get(ProductBrand, brand_id)
        if brand is None:
            return fail("品牌不存在", 40400, 404)
        return brand_media.serve_brand_logo(brand)

    def _serialize_category_row(
        category: ProductCategory,
        parent_names: dict[int, str],
        counts: dict[int, int],
    ) -> dict:
        return {
            "id": category.id,
            "name": category.name,
            "code": category.code,
            "parent_id": category.parent_id,
            "parent_name": parent_names.get(category.parent_id) if category.parent_id else None,
            "sort_order": category.sort_order,
            "status": category.status,
            "product_count": counts.get(category.id, 0),
        }

    def _category_parent_error(category_id: int, parent_id: int | None) -> str | None:
        if parent_id is None:
            return None
        if parent_id == category_id:
            return "不能将自身设为上级类目"
        current = parent_id
        while current:
            if current == category_id:
                return "不能将下级类目设为上级"
            row = db.session.get(ProductCategory, current)
            if row is None:
                break
            current = row.parent_id
        return None

    @bp.get("/categories")
    @permission_required("menu.categories", "product.create", mode="any")
    def list_categories():
        query_text = (request.args.get("q") or "").strip()
        selected_id = request.args.get("id", type=int)
        page = request.args.get("page", type=int)
        root_code = (request.args.get("root_code") or "").strip()
        root_id = request.args.get("root_id", type=int)
        status_filter, status_error = _taxonomy_status_filter()
        if status_error is not None:
            return status_error

        conditions = []
        if status_filter != "all":
            conditions.append(ProductCategory.status == status_filter)
        if root_code or root_id:
            # 限定到某个根类目及其全部后代（商品录入只允许选箱包类目）
            root = (
                db.session.scalar(select(ProductCategory).where(ProductCategory.code == root_code))
                if root_code
                else db.session.get(ProductCategory, root_id)
            )
            conditions.append(
                ProductCategory.id.in_(_category_subtree_ids(root.id) if root is not None else [])
            )
        leaf_only = str(request.args.get("leaf_only") or "").lower() in ("1", "true")
        if leaf_only:
            # 商品录入只可选叶子类目（隐藏仍有子类目的父级，如「箱包」根）
            conditions.append(_category_leaf_condition())
        if query_text:
            conditions.append(_category_search_condition(query_text))

        stmt = select(ProductCategory).where(*conditions).order_by(ProductCategory.sort_order, ProductCategory.name)
        page_size = None
        if page is not None:
            page = max(1, min(page, 100000))
            page_size = request.args.get("page_size", type=int) or 20
            page_size = max(1, min(page_size, 100))
            total = db.session.scalar(select(func.count(ProductCategory.id)).where(*conditions)) or 0
            categories = list(db.session.scalars(stmt.limit(page_size).offset((page - 1) * page_size)).all())
            if status_filter == "enabled":
                enabled_count, disabled_count = total, 0
            elif status_filter == "disabled":
                enabled_count, disabled_count = 0, total
            else:
                enabled_count = (
                    db.session.scalar(
                        select(func.count(ProductCategory.id)).where(*conditions, ProductCategory.status == "enabled")
                    )
                    or 0
                )
                disabled_count = total - enabled_count
        else:
            limit = request.args.get("limit", type=int) or (80 if query_text else 500)
            limit = max(1, min(limit, 500))
            categories = list(db.session.scalars(stmt.limit(limit)).all())
            if selected_id and selected_id not in {category.id for category in categories}:
                selected = db.session.get(ProductCategory, selected_id)
                if selected is not None and (status_filter == "all" or selected.status == status_filter):
                    categories.insert(0, selected)
            total = len(categories)
            enabled_count = sum(1 for category in categories if category.status == "enabled")
            disabled_count = len(categories) - enabled_count

        parent_ids = {category.parent_id for category in categories if category.parent_id}
        parent_names: dict[int, str] = {}
        if parent_ids:
            parent_names = {
                row.id: row.name
                for row in db.session.scalars(select(ProductCategory).where(ProductCategory.id.in_(parent_ids))).all()
            }

        category_ids = [category.id for category in categories]
        counts: dict[int, int] = {}
        if category_ids:
            counts = dict(
                db.session.execute(
                    select(Product.category_id, func.count(Product.id))
                    .where(Product.category_id.in_(category_ids))
                    .group_by(Product.category_id)
                ).all()
            )
        return ok(
            {
                "items": [_serialize_category_row(category, parent_names, counts) for category in categories],
                "total": total,
                "page": page,
                "page_size": page_size,
                "summary": {"enabled": enabled_count, "disabled": disabled_count},
            }
        )

    @bp.post("/categories")
    @permission_required("product.update")
    def create_category():
        payload = request.get_json(silent=True) or {}
        name = (payload.get("name") or "").strip()
        code = (payload.get("code") or "").strip()
        parent_id = payload.get("parent_id")
        sort_order = payload.get("sort_order", 0)
        status = payload.get("status", "enabled")

        if status not in {"enabled", "disabled"}:
            return fail("状态无效", 42201, 422)
        if not name or len(name) > 128:
            return fail("类目名称无效", 42201, 422)
        if not code:
            code = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "-", name).strip("-").lower()[:64]
        if not code or len(code) > 64:
            return fail("类目编码无效", 42201, 422)
        try:
            sort_order = int(sort_order)
        except (TypeError, ValueError):
            return fail("排序值无效", 42201, 422)
        parent_row = None
        if parent_id is not None:
            try:
                parent_id = int(parent_id)
            except (TypeError, ValueError):
                return fail("上级类目无效", 42201, 422)
            parent_row = db.session.get(ProductCategory, parent_id)
            if parent_row is None:
                return fail("上级类目不存在", 42201, 422)
            if parent_row.status != "enabled" and status == "enabled":
                return fail("上级类目已停用，请先启用上级类目", 42201, 422)
        if db.session.scalar(select(ProductCategory).where(ProductCategory.code == code)):
            return fail("类目编码已存在", 42202, 422)
        category = ProductCategory(
            name=name,
            code=code,
            parent_id=parent_id,
            sort_order=sort_order,
            status=status,
        )
        db.session.add(category)
        db.session.commit()
        parent_name = parent_row.name if parent_row else None
        return ok(_serialize_category_row(category, {parent_row.id: parent_row.name} if parent_row else {}, {}), status=201)

    @bp.put("/categories/<int:category_id>")
    @permission_required("product.update")
    def update_category(category_id: int):
        category = db.session.get(ProductCategory, category_id)
        if category is None:
            return fail("类目不存在", 40400, 404)

        payload = request.get_json(silent=True) or {}
        name = (payload.get("name") or category.name).strip()
        code = (payload.get("code") or category.code).strip()
        parent_id = payload.get("parent_id", category.parent_id)
        sort_order = payload.get("sort_order", category.sort_order)
        status = (payload.get("status") or category.status).strip()

        if status not in {"enabled", "disabled"}:
            return fail("状态无效", 42201, 422)
        if not name or len(name) > 128:
            return fail("类目名称无效", 42201, 422)
        if not code:
            code = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "-", name).strip("-").lower()[:64]
        if not code or len(code) > 64:
            return fail("类目编码无效", 42201, 422)
        try:
            sort_order = int(sort_order)
        except (TypeError, ValueError):
            return fail("排序值无效", 42201, 422)

        parent_row = None
        if parent_id is not None and parent_id != "":
            try:
                parent_id = int(parent_id)
            except (TypeError, ValueError):
                return fail("上级类目无效", 42201, 422)
            parent_error = _category_parent_error(category_id, parent_id)
            if parent_error is not None:
                return fail(parent_error, 42203, 422)
            parent_row = db.session.get(ProductCategory, parent_id)
            if parent_row is None:
                return fail("上级类目不存在", 42201, 422)
        else:
            parent_id = None

        if parent_row is not None and parent_row.status != "enabled" and status == "enabled":
            return fail("上级类目已停用，请先启用上级类目", 42201, 422)

        if code != category.code:
            existing = db.session.scalar(
                select(ProductCategory).where(ProductCategory.code == code, ProductCategory.id != category_id)
            )
            if existing is not None:
                return fail("类目编码已存在", 42202, 422)

        category.name = name
        category.code = code
        category.parent_id = parent_id
        category.sort_order = sort_order
        category.status = status
        if status == "disabled":
            descendant_ids = _category_subtree_ids(category.id)[1:]
            if descendant_ids:
                db.session.execute(
                    update(ProductCategory)
                    .where(ProductCategory.id.in_(descendant_ids))
                    .values(status="disabled")
                )
        db.session.commit()

        parent_names = {parent_row.id: parent_row.name} if parent_row else {}
        product_count = db.session.scalar(select(func.count(Product.id)).where(Product.category_id == category.id)) or 0
        counts = {category.id: product_count}
        return ok(_serialize_category_row(category, parent_names, counts))


def _register_publishing(bp: Blueprint) -> None:
    from flask import request
    from sqlalchemy import func, or_, select

    from app.common.auth import permission_required
    from app.extensions import db
    from app.models.entities import Platform, PlatformAccount, PlatformProduct, Product, ProductImage, ProductSku

    FEN95_ENVIRONMENT_BASE_URLS = {
        "sandbox": "http://t1.95fenapp.com",
        "production": "https://www.95fenapp.com",
    }

    def _fen95_account_environment(config: dict | None) -> str:
        """95分店铺运行环境：优先读取已保存值，历史数据按 API 基址推断。"""
        config = config if isinstance(config, dict) else {}
        environment = str(config.get("environment") or "").strip().lower()
        if environment in FEN95_ENVIRONMENT_BASE_URLS:
            return environment
        base_url = str(config.get("base_url") or "").strip().lower()
        if "t1.95fenapp.com" in base_url or "test" in base_url or "sandbox" in base_url:
            return "sandbox"
        if "95fenapp.com" in base_url:
            return "production"
        return "sandbox"

    def _fen95_environment_snapshot(config: dict, creds: dict) -> dict:
        return {
            "base_url": str(config.get("base_url") or ""),
            "erp_header_name": str(config.get("erp_header_name") or creds.get("erp_header_name") or ""),
            "merchant_header_name": str(config.get("merchant_header_name") or creds.get("merchant_header_name") or ""),
            "erp_secret": str(creds.get("erp_secret") or ""),
            "merchant_secret": str(creds.get("merchant_secret") or ""),
        }

    @bp.get("/platforms")
    @permission_required("menu.platforms")
    def list_platforms():
        platforms = db.session.scalars(select(Platform).order_by(Platform.id)).all()
        counts = dict(db.session.execute(select(PlatformAccount.platform_id, func.count(PlatformAccount.id)).group_by(PlatformAccount.platform_id)).all())
        return ok({"items": [{"id": platform.id, "code": platform.code, "name": platform.name,
                              "enabled": platform.enabled, "capabilities": platform.capabilities or {},
                              "account_count": counts.get(platform.id, 0)} for platform in platforms], "total": len(platforms)})

    @bp.get("/platforms/accounts")
    @permission_required("menu.platforms")
    def list_platform_accounts():
        from app.common.credentials import CredentialError, decrypt_credentials

        rows = db.session.execute(select(PlatformAccount, Platform.name, Platform.code)
                                  .join(Platform, Platform.id == PlatformAccount.platform_id)
                                  .order_by(PlatformAccount.id)).all()

        def _user_authorized(account: PlatformAccount) -> bool | None:
            if not account.credentials_ciphertext:
                return False
            try:
                creds = decrypt_credentials(account.credentials_ciphertext) or {}
            except CredentialError:
                return False
            return bool(creds.get("user_refresh_token"))

        return ok({"items": [{"id": account.id, "name": account.shop_name,
                              "platform": platform_name, "platform_code": platform_code,
                              "status": account.status,
                              "health": account.health_status, "currency": account.currency,
                              "market": account.market,
                              "environment": (
                                  _fen95_account_environment(account.config)
                                  if platform_code == "fen95"
                                  else str((account.config or {}).get("environment") or "")
                              ) or None,
                              "user_authorized": _user_authorized(account),
                              "token_expires_at": account.token_expires_at.isoformat() if account.token_expires_at else None}
                             for account, platform_name, platform_code in rows], "total": len(rows)})

    @bp.post("/platforms/accounts/<int:account_id>/health")
    @permission_required("menu.platforms")
    def check_platform_account_health(account_id):
        from app.adapters import get_adapter

        row = db.session.execute(
            select(PlatformAccount, Platform.code)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(PlatformAccount.id == account_id)
        ).first()
        if row is None:
            return fail("店铺不存在", 40400, 404)
        account, platform_code = row
        result = get_adapter(platform_code).authorize(account)
        healthy = bool(result.get("success"))
        account.health_status = "healthy" if healthy else "down"
        db.session.commit()
        if not healthy:
            return fail(str(result.get("message") or "连接检测失败"), 50201, 502)
        return ok(
            {
                "account_id": account.id,
                "platform_code": platform_code,
                "health": account.health_status,
                "message": str(result.get("message") or "连接正常"),
            },
            message="连接正常",
        )

    _ACCOUNT_CONFIG_LABELS = {
        "environment": "运行环境",
        "ru_name": "RuName",
        "callback_base_url": "授权回调基址",
        "base_url": "API 基址",
        "erp_header_name": "ERP 标识",
        "merchant_header_name": "商家标识",
        "dev_id": "Dev ID",
        "oauth_scope": "应用授权 Scope",
        "user_oauth_scope": "卖家授权 Scope",
        "timeout": "请求超时（秒）",
        "category_id": "刊登类目 ID",
        "fulfillment_policy_id": "配送政策 ID",
        "payment_policy_id": "付款政策 ID",
        "return_policy_id": "退货政策 ID",
        "fulfillment_policy_name": "配送政策名称",
        "payment_policy_name": "付款政策名称",
        "return_policy_name": "退货政策名称",
        "marketplace_id": "Marketplace ID",
        "merchant_location_key": "发货仓 Key",
        "condition": "商品成色",
    }

    def _merge_ebay_account_listing_config(config: dict, body: dict) -> dict:
        from app.services.ebay_policies import merge_ebay_listing_config

        return merge_ebay_listing_config(config, body)
    _ACCOUNT_CONFIG_ENV_LABELS = {"sandbox": "沙箱", "production": "生产"}
    _ACCOUNT_CONFIG_SENSITIVE = ("token", "secret", "password", "cert", "key")
    _ACCOUNT_CONFIG_INTERNAL = {"oauth_state"}

    @bp.get("/platforms/accounts/<int:account_id>/config")
    @permission_required("menu.platforms", "account.authorize", mode="any")
    def get_platform_account_config(account_id):
        """店铺配置详情（凭据与敏感字段仅回显掩码；95 分密钥需完整回显供编辑查看）。?ebay_listing_setup=1 时附带 eBay 政策检测。"""
        from flask import request

        from app.common.credentials import CredentialError, decrypt_credentials, mask_secret

        row = db.session.execute(
            select(PlatformAccount, Platform)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(PlatformAccount.id == account_id)
        ).first()
        if row is None:
            return fail("店铺不存在", 40400, 404)
        account, platform = row
        config = account.config if isinstance(account.config, dict) else {}
        creds: dict = {}
        creds_error = None
        if account.credentials_ciphertext:
            try:
                creds = decrypt_credentials(account.credentials_ciphertext) or {}
            except CredentialError as exc:
                creds_error = str(exc)

        environment = (
            _fen95_account_environment(config)
            if platform.code == "fen95"
            else str(config.get("environment") or "").strip()
        )
        config_items = []
        for key, value in config.items():
            if key in _ACCOUNT_CONFIG_INTERNAL or value in (None, ""):
                continue
            # 环境已作为 environment_label 在基础信息展示，不在平台配置里重复
            if key == "environment":
                continue
            text = str(value)
            if any(word in key.lower() for word in _ACCOUNT_CONFIG_SENSITIVE):
                text = mask_secret(text)
            config_items.append({
                "key": key,
                "label": _ACCOUNT_CONFIG_LABELS.get(key, key),
                "value": text,
            })

        credential_items = []
        if platform.code == "wechat_mp":
            for key, label in (("token", "Token"), ("webhook_secret", "Webhook Secret")):
                value = str(creds.get(key) or "").strip()
                if value:
                    credential_items.append({"label": label, "value": mask_secret(value)})
        elif platform.code == "fen95":
            for key, label in (
                ("erp_header_name", "ERP 标识"),
                ("erp_secret", "ERP 密钥"),
                ("merchant_header_name", "商家标识"),
                ("merchant_secret", "商家密钥"),
            ):
                value = str(creds.get(key) or "").strip()
                if value:
                    # 95 分标签与密钥均在编辑弹窗完整回显（接口已受 menu.platforms/account.authorize 权限控制）
                    credential_items.append({"label": label, "value": value})
        else:
            for key, label in (("app_id", "App ID"), ("cert_id", "Cert ID"), ("dev_id", "Dev ID")):
                value = str(creds.get(key) or "").strip()
                if value:
                    credential_items.append({"label": label, "value": value})

        environments_payload = None
        if platform.code == "ebay":
            from app.services.ebay_policies import EBAY_LISTING_CONFIG_KEYS

            current_environment = environment or "sandbox"
            snapshots = creds.get("environment_snapshots")
            snapshots = snapshots if isinstance(snapshots, dict) else {}

            def _environment_payload(env: str) -> dict:
                if env == current_environment:
                    return {
                        "app_id": str(creds.get("app_id") or ""),
                        "cert_id": str(creds.get("cert_id") or ""),
                        "dev_id": str(creds.get("dev_id") or ""),
                        "ru_name": str(config.get("ru_name") or ""),
                        "callback_base_url": str(config.get("callback_base_url") or ""),
                        "user_authorized": bool(creds.get("user_refresh_token")),
                        "listing": {key: str(config.get(key) or "") for key in EBAY_LISTING_CONFIG_KEYS},
                    }
                snap = snapshots.get(env)
                snap = snap if isinstance(snap, dict) else {}
                return {
                    "app_id": str(snap.get("app_id") or ""),
                    "cert_id": str(snap.get("cert_id") or ""),
                    "dev_id": str(snap.get("dev_id") or ""),
                    "ru_name": str(snap.get("ru_name") or ""),
                    "callback_base_url": str(snap.get("callback_base_url") or ""),
                    "user_authorized": bool(snap.get("user_refresh_token")),
                    "listing": {key: str(snap.get(key) or "") for key in EBAY_LISTING_CONFIG_KEYS},
                }

            environments_payload = {env: _environment_payload(env) for env in ("sandbox", "production")}
        elif platform.code == "fen95":
            current_environment = environment or "sandbox"
            snapshots = creds.get("environment_snapshots")
            snapshots = snapshots if isinstance(snapshots, dict) else {}

            def _fen95_environment_payload(env: str) -> dict:
                if env == current_environment:
                    return _fen95_environment_snapshot(config, creds)
                snap = snapshots.get(env)
                snap = snap if isinstance(snap, dict) else {}
                return {
                    "base_url": str(snap.get("base_url") or ""),
                    "erp_header_name": str(snap.get("erp_header_name") or ""),
                    "merchant_header_name": str(snap.get("merchant_header_name") or ""),
                    "erp_secret": str(snap.get("erp_secret") or ""),
                    "merchant_secret": str(snap.get("merchant_secret") or ""),
                }

            environments_payload = {
                env: _fen95_environment_payload(env) for env in ("sandbox", "production")
            }

        environment_labels = (
            {"sandbox": "测试", "production": "生产"}
            if platform.code == "fen95"
            else _ACCOUNT_CONFIG_ENV_LABELS
        )

        payload = {
            "id": account.id,
            "shop_name": account.shop_name,
            "platform": {"code": platform.code, "name": platform.name},
            "external_shop_id": account.external_shop_id,
            "status": account.status,
            "health": account.health_status,
            "currency": account.currency,
            "market": account.market,
            "environment": environment or None,
            "environment_label": environment_labels.get(environment) if environment else None,
            "token_expires_at": account.token_expires_at.isoformat() if account.token_expires_at else None,
            "last_synced_at": account.last_synced_at.isoformat() if account.last_synced_at else None,
            "created_at": account.created_at.isoformat() if account.created_at else None,
            "updated_at": account.updated_at.isoformat() if account.updated_at else None,
            "credentials": {
                "has_credentials": bool(account.credentials_ciphertext),
                "hint": account.credentials_hint,
                "error": creds_error,
                "user_authorized": bool(creds.get("user_refresh_token")),
                "items": credential_items,
            },
            "config_items": config_items,
            "environments": environments_payload,
        }
        include_policies = (
            str(request.args.get("ebay_listing_setup") or "").lower() in {"1", "true", "yes"}
            or request.headers.get("X-Ebay-Listing-Setup") == "1"
        )
        if include_policies:
            from app.services.ebay_policies import detect_ebay_listing_setup, empty_ebay_listing_setup

            if platform.code != "ebay":
                payload["ebay_listing_setup"] = empty_ebay_listing_setup(message="仅 eBay 店铺支持政策检测")
            else:
                payload["ebay_listing_setup"] = detect_ebay_listing_setup(account)
        return ok(payload)

    @bp.get("/platforms/accounts/<int:account_id>/fen95-base-data")
    @permission_required("menu.platforms", "account.authorize", mode="any")
    def list_fen95_base_data(account_id):
        """95分基础数据（成色/品牌/类目）：?data_type=category|brand|quality&parent_id=&biz_line=&keyword=&limit="""
        from flask import request

        from app.extensions import db
        from app.models.entities import PlatformAccount
        from app.services.fen95_base_data import BaseDataError, list_rows

        account = db.session.get(PlatformAccount, account_id)
        if account is None:
            return fail("店铺不存在", 40400, 404)
        data_type = (request.args.get("data_type") or "").strip() or None
        parent_raw = request.args.get("parent_id")
        biz_line_raw = request.args.get("biz_line")
        try:
            parent_remote_id = int(parent_raw) if parent_raw not in (None, "") else None
            limit = int(request.args.get("limit") or 500)
        except ValueError:
            return fail("parent_id / limit 须为整数", 42201, 422)
        try:
            items = list_rows(
                account_id,
                data_type=data_type,
                parent_remote_id=parent_remote_id,
                biz_line=biz_line_raw if biz_line_raw not in (None, "") else None,
                keyword=request.args.get("keyword") or "",
                limit=limit,
            )
        except BaseDataError as exc:
            return fail(str(exc), 42201, 422)
        return ok({"items": items, "total": len(items)})

    def _validate_ebay_environment(environment: str, app_id: str, cert_id: str) -> str | None:
        markers = f"{app_id} {cert_id}".upper()
        if environment == "sandbox" and "SBX" not in markers:
            return "沙箱环境需要 SBX 开头的 eBay 凭据（App ID / Cert ID）"
        if environment == "production" and "SBX" in markers:
            return "生产环境不能使用 SBX 开头的沙箱凭据"
        return None

    def _validate_account_status(status: str) -> str | None:
        if status not in ("enabled", "disabled"):
            return "status 须为 enabled 或 disabled"
        return None

    @bp.post("/platforms/accounts")
    @permission_required("account.authorize")
    def create_platform_account():
        """新增店铺（支持 eBay / 微信小程序，凭据加密存储）。"""
        from flask import request

        from app.common.credentials import encrypt_credentials, mask_secret

        body = request.get_json(silent=True) or {}
        platform_code = str(body.get("platform_code") or "ebay").strip().lower()
        if platform_code not in ("ebay", "wechat_mp", "fen95"):
            return fail("当前支持新增 eBay / 微信小程序 / 95分 店铺", 42201, 422)
        platform = db.session.scalar(select(Platform).where(Platform.code == platform_code))
        if platform is None:
            return fail("未找到目标平台", 40400, 404)

        shop_name = str(body.get("shop_name") or "").strip()
        external_shop_id = str(body.get("external_shop_id") or "").strip()
        environment = str(body.get("environment") or "").strip().lower()
        status = str(body.get("status") or "enabled").strip()
        if not shop_name or not external_shop_id:
            return fail("店铺名称与外部店铺 ID 必填", 42201, 422)
        if platform_code == "fen95" and not environment:
            environment = "sandbox"
        if environment not in ("sandbox", "production"):
            return fail("environment 须为 sandbox 或 production", 42201, 422)
        if (status_error := _validate_account_status(status)) is not None:
            return fail(status_error, 42201, 422)

        exists = db.session.scalar(select(PlatformAccount).where(
            PlatformAccount.platform_id == platform.id,
            PlatformAccount.external_shop_id == external_shop_id,
        ))
        if exists is not None:
            return fail("该外部店铺 ID 已存在", 42202, 422)

        if platform_code == "ebay":
            app_id = str(body.get("app_id") or "").strip()
            cert_id = str(body.get("cert_id") or "").strip()
            dev_id = str(body.get("dev_id") or "").strip()
            if not app_id or not cert_id:
                return fail("App ID 与 Cert ID 必填", 42201, 422)
            if (env_error := _validate_ebay_environment(environment, app_id, cert_id)) is not None:
                return fail(env_error, 42201, 422)
            config = _merge_ebay_account_listing_config(
                {
                    "environment": environment,
                    "ru_name": str(body.get("ru_name") or "").strip(),
                },
                body,
            )
            callback_base_url = str(body.get("callback_base_url") or "").strip().rstrip("/")
            if callback_base_url:
                if not callback_base_url.startswith(("http://", "https://")):
                    return fail("授权回调基址需以 http:// 或 https:// 开头", 42201, 422)
                config["callback_base_url"] = callback_base_url
            from app.services.ebay_policies import EBAY_LISTING_CONFIG_KEYS

            creds = {
                "app_id": app_id,
                "cert_id": cert_id,
                "dev_id": dev_id,
                "environment_snapshots": {
                    environment: {
                        "app_id": app_id,
                        "cert_id": cert_id,
                        "dev_id": dev_id,
                        "ru_name": str(config.get("ru_name") or ""),
                        "callback_base_url": str(config.get("callback_base_url") or ""),
                        "user_refresh_token": "",
                        **{key: str(config.get(key) or "") for key in EBAY_LISTING_CONFIG_KEYS},
                    }
                },
            }
            credentials_hint = mask_secret(app_id)
            default_currency, default_market = "USD", "US"
        elif platform_code == "fen95":
            base_url = str(body.get("base_url") or "").strip().rstrip("/")
            if not base_url:
                base_url = FEN95_ENVIRONMENT_BASE_URLS.get(environment, "")
            erp_header_name = str(body.get("erp_header_name") or "").strip()
            erp_secret = str(body.get("erp_secret") or "").strip()
            merchant_header_name = str(body.get("merchant_header_name") or "").strip()
            merchant_secret = str(body.get("merchant_secret") or "").strip()
            if not base_url.startswith(("http://", "https://")):
                return fail("API 基址需以 http:// 或 https:// 开头", 42201, 422)
            if not erp_header_name or not erp_secret:
                return fail("ERP 标识与 ERP 密钥必填", 42201, 422)
            config = {
                "environment": environment,
                "base_url": base_url,
                "erp_header_name": erp_header_name,
                "merchant_header_name": merchant_header_name,
            }
            creds = {
                "erp_secret": erp_secret,
                "erp_header_name": erp_header_name,
                "merchant_header_name": merchant_header_name,
            }
            if merchant_secret:
                creds["merchant_secret"] = merchant_secret
            creds["environment_snapshots"] = {
                environment: {
                    "base_url": base_url,
                    "erp_header_name": erp_header_name,
                    "merchant_header_name": merchant_header_name,
                    "erp_secret": erp_secret,
                    "merchant_secret": merchant_secret,
                }
            }
            credentials_hint = mask_secret(merchant_header_name or erp_header_name)
            default_currency, default_market = "CNY", ""
        else:
            base_url = str(body.get("base_url") or "").strip().rstrip("/")
            token = str(body.get("token") or "").strip()
            webhook_secret = str(body.get("webhook_secret") or "").strip()
            if not base_url.startswith(("http://", "https://")):
                return fail("API 基址需以 http:// 或 https:// 开头", 42201, 422)
            if not token.startswith("pat_"):
                return fail("Token 格式无效：应以 pat_ 开头", 42201, 422)
            config = {"environment": environment, "base_url": base_url}
            creds = {"token": token}
            if webhook_secret:
                creds["webhook_secret"] = webhook_secret
            credentials_hint = mask_secret(token)
            default_currency, default_market = "CNY", ""

        account = PlatformAccount(
            platform_id=platform.id,
            external_shop_id=external_shop_id,
            shop_name=shop_name,
            status=status,
            currency=str(body.get("currency") or default_currency).strip().upper() or default_currency,
            market=str(body.get("market") or default_market).strip() or None,
            health_status="unknown",
            config={key: value for key, value in config.items() if value},
        )
        account.credentials_ciphertext = encrypt_credentials(creds)
        account.credentials_hint = credentials_hint
        db.session.add(account)
        db.session.commit()
        return ok({"id": account.id, "shop_name": account.shop_name, "environment": environment}, message="店铺已创建")

    @bp.put("/platforms/accounts/<int:account_id>")
    @permission_required("account.authorize")
    def update_platform_account(account_id):
        """编辑店铺信息与平台配置（eBay / 微信小程序）；凭据字段留空表示不修改。"""
        from flask import request

        from app.common.credentials import (
            CredentialError,
            decrypt_credentials,
            encrypt_credentials,
            mask_secret,
        )

        account = db.session.get(PlatformAccount, account_id)
        if account is None:
            return fail("店铺不存在", 40400, 404)
        platform = db.session.get(Platform, account.platform_id)
        if platform is None or platform.code not in ("ebay", "wechat_mp", "fen95"):
            return fail("当前支持编辑 eBay / 微信小程序 / 95分 店铺", 42201, 422)

        body = request.get_json(silent=True) or {}
        config = dict(account.config or {})

        raw_environment = str(body.get("environment") or "").strip().lower()
        if "environment" in body and raw_environment:
            environment = raw_environment
        elif platform.code == "fen95":
            environment = _fen95_account_environment(config)
        elif "environment" in body:
            environment = raw_environment
        else:
            environment = str(config.get("environment") or "sandbox").strip().lower()
        if environment not in ("sandbox", "production"):
            return fail("environment 须为 sandbox 或 production", 42201, 422)

        creds: dict = {}
        if account.credentials_ciphertext:
            try:
                creds = decrypt_credentials(account.credentials_ciphertext) or {}
            except CredentialError as exc:
                return fail(str(exc), 42203, 422)

        if platform.code == "ebay":
            from app.services.ebay_policies import EBAY_LISTING_CONFIG_KEYS

            current_environment = str(config.get("environment") or "sandbox").strip().lower()
            switching = environment != current_environment
            snapshots = creds.get("environment_snapshots")
            snapshots = dict(snapshots) if isinstance(snapshots, dict) else {}
            # 切换前先把当前环境的凭据 / RuName / 回调基址 / 刊登配置 / 卖家 token 存成快照
            snapshots[current_environment] = {
                "app_id": str(creds.get("app_id") or ""),
                "cert_id": str(creds.get("cert_id") or ""),
                "dev_id": str(creds.get("dev_id") or ""),
                "ru_name": str(config.get("ru_name") or ""),
                "callback_base_url": str(config.get("callback_base_url") or ""),
                "user_refresh_token": str(creds.get("user_refresh_token") or ""),
                **{key: str(config.get(key) or "") for key in EBAY_LISTING_CONFIG_KEYS},
            }
            previous = snapshots.get(environment)
            previous = previous if isinstance(previous, dict) else {}

            def _environment_field(name: str, fallback: str) -> str:
                value = str(body.get(name) or "").strip()
                if value:
                    return value
                if switching:
                    return str(previous.get(name) or "")
                return fallback

            app_id = _environment_field("app_id", str(creds.get("app_id") or ""))
            cert_id = _environment_field("cert_id", str(creds.get("cert_id") or ""))
            dev_id = _environment_field("dev_id", str(creds.get("dev_id") or ""))
            if not app_id or not cert_id:
                return fail("App ID 与 Cert ID 必填", 42201, 422)
            if (env_error := _validate_ebay_environment(environment, app_id, cert_id)) is not None:
                return fail(env_error, 42201, 422)
            config["ru_name"] = _environment_field("ru_name", str(config.get("ru_name") or ""))
            if "callback_base_url" in body:
                callback_base_url = str(body.get("callback_base_url") or "").strip().rstrip("/")
                if callback_base_url and not callback_base_url.startswith(("http://", "https://")):
                    return fail("授权回调基址需以 http:// 或 https:// 开头", 42201, 422)
                if callback_base_url:
                    config["callback_base_url"] = callback_base_url
                else:
                    config.pop("callback_base_url", None)
            elif switching and str(previous.get("callback_base_url") or "").strip():
                config["callback_base_url"] = str(previous.get("callback_base_url") or "").strip()
            if switching:
                # 沙箱与生产环境的刊登配置互不覆盖：切换时以目标环境快照为底
                for key in EBAY_LISTING_CONFIG_KEYS:
                    config.pop(key, None)
            for key in EBAY_LISTING_CONFIG_KEYS:
                if key in body:
                    value = str(body.get(key) or "").strip()
                    if value:
                        config[key] = value
                    else:
                        config.pop(key, None)
                elif switching and str(previous.get(key) or "").strip():
                    config[key] = str(previous.get(key) or "").strip()
            creds.update({"app_id": app_id, "cert_id": cert_id})
            if dev_id:
                creds["dev_id"] = dev_id
            elif switching:
                creds.pop("dev_id", None)
            if switching:
                # 卖家 token 与环境绑定：切到目标环境时恢复该环境 token，否则需重新授权
                saved_token = str(previous.get("user_refresh_token") or "")
                if saved_token:
                    creds["user_refresh_token"] = saved_token
                else:
                    creds.pop("user_refresh_token", None)
                account.token_expires_at = None
                account.health_status = "unknown"
            snapshots[environment] = {
                "app_id": app_id,
                "cert_id": cert_id,
                "dev_id": str(creds.get("dev_id") or ""),
                "ru_name": str(config.get("ru_name") or ""),
                "callback_base_url": str(config.get("callback_base_url") or ""),
                "user_refresh_token": str(creds.get("user_refresh_token") or ""),
                **{key: str(config.get(key) or "") for key in EBAY_LISTING_CONFIG_KEYS},
            }
            creds["environment_snapshots"] = snapshots
            credentials_hint = mask_secret(app_id)
        elif platform.code == "fen95":
            current_environment = _fen95_account_environment(config)
            switching = environment != current_environment
            snapshots = creds.get("environment_snapshots")
            snapshots = dict(snapshots) if isinstance(snapshots, dict) else {}
            # 切换前保存当前环境配置；切到目标环境时载入该环境快照（无快照则使用默认基址）
            snapshots[current_environment] = _fen95_environment_snapshot(config, creds)
            previous = snapshots.get(environment)
            previous = previous if isinstance(previous, dict) else {}
            if switching:
                for key in ("base_url", "erp_header_name", "merchant_header_name", "environment"):
                    config.pop(key, None)
                for key in ("erp_secret", "merchant_secret", "erp_header_name", "merchant_header_name"):
                    creds.pop(key, None)
                target_base_url = str(previous.get("base_url") or "").strip()
                if not target_base_url:
                    target_base_url = FEN95_ENVIRONMENT_BASE_URLS.get(environment, "")
                if target_base_url:
                    config["base_url"] = target_base_url
                for key in ("erp_header_name", "merchant_header_name"):
                    name = str(previous.get(key) or "").strip()
                    if name:
                        config[key] = name
                        creds[key] = name
                for key in ("erp_secret", "merchant_secret"):
                    secret = str(previous.get(key) or "").strip()
                    if secret:
                        creds[key] = secret

            base_url = str(body.get("base_url") or "").strip().rstrip("/")
            if base_url:
                if not base_url.startswith(("http://", "https://")):
                    return fail("API 基址需以 http:// 或 https:// 开头", 42201, 422)
                config["base_url"] = base_url
            elif not str(config.get("base_url") or "").strip():
                config["base_url"] = FEN95_ENVIRONMENT_BASE_URLS.get(environment, "")
            if "erp_header_name" in body:
                erp_header_name = str(body.get("erp_header_name") or "").strip()
                config["erp_header_name"] = erp_header_name
                if erp_header_name:
                    creds["erp_header_name"] = erp_header_name
                else:
                    creds.pop("erp_header_name", None)
            if "merchant_header_name" in body:
                merchant_header_name = str(body.get("merchant_header_name") or "").strip()
                config["merchant_header_name"] = merchant_header_name
                if merchant_header_name:
                    creds["merchant_header_name"] = merchant_header_name
                else:
                    creds.pop("merchant_header_name", None)
            erp_secret = str(body.get("erp_secret") or "").strip()
            if erp_secret:
                creds["erp_secret"] = erp_secret
            merchant_secret = str(body.get("merchant_secret") or "").strip()
            if merchant_secret:
                creds["merchant_secret"] = merchant_secret
            if not str(creds.get("erp_secret") or "").strip():
                return fail("ERP 密钥必填", 42201, 422)
            if not str(config.get("erp_header_name") or creds.get("erp_header_name") or "").strip():
                return fail("ERP 标识必填", 42201, 422)
            config["environment"] = environment
            snapshots[environment] = _fen95_environment_snapshot(config, creds)
            creds["environment_snapshots"] = snapshots
            credentials_hint = mask_secret(
                str(config.get("merchant_header_name") or config.get("erp_header_name") or "")
            )
        else:
            base_url = str(body.get("base_url") or "").strip().rstrip("/")
            if base_url:
                if not base_url.startswith(("http://", "https://")):
                    return fail("API 基址需以 http:// 或 https:// 开头", 42201, 422)
                config["base_url"] = base_url
            token = str(body.get("token") or "").strip()
            if token:
                if not token.startswith("pat_"):
                    return fail("Token 格式无效：应以 pat_ 开头", 42201, 422)
                creds["token"] = token
            webhook_secret = str(body.get("webhook_secret") or "").strip()
            if webhook_secret:
                creds["webhook_secret"] = webhook_secret
            if not str(creds.get("token") or "").strip():
                return fail("Token 必填", 42201, 422)
            credentials_hint = mask_secret(str(creds.get("token") or ""))

        if "shop_name" in body:
            shop_name = str(body.get("shop_name") or "").strip()
            if not shop_name:
                return fail("店铺名称不能为空", 42201, 422)
            account.shop_name = shop_name
        if "external_shop_id" in body:
            external_shop_id = str(body.get("external_shop_id") or "").strip()
            if not external_shop_id:
                return fail("外部店铺 ID 不能为空", 42201, 422)
            if external_shop_id != account.external_shop_id:
                exists = db.session.scalar(select(PlatformAccount).where(
                    PlatformAccount.platform_id == account.platform_id,
                    PlatformAccount.external_shop_id == external_shop_id,
                    PlatformAccount.id != account.id,
                ))
                if exists is not None:
                    return fail("该外部店铺 ID 已存在", 42202, 422)
                account.external_shop_id = external_shop_id
        if "market" in body:
            account.market = str(body.get("market") or "").strip() or None
        if "currency" in body:
            account.currency = str(body.get("currency") or "").strip().upper() or account.currency
        if "status" in body:
            status = str(body.get("status") or "").strip()
            if (status_error := _validate_account_status(status)) is not None:
                return fail(status_error, 42201, 422)
            account.status = status

        config["environment"] = environment
        account.config = {key: value for key, value in config.items() if value}
        account.credentials_ciphertext = encrypt_credentials(creds)
        account.credentials_hint = credentials_hint
        db.session.commit()
        return ok({"id": account.id, "shop_name": account.shop_name, "environment": environment}, message="店铺配置已更新")

    @bp.get("/publishing/overview")
    @permission_required("menu.publishing")
    def publishing_overview():
        platforms = db.session.scalars(select(Platform).order_by(Platform.id)).all()
        accounts = db.session.scalars(select(PlatformAccount).order_by(PlatformAccount.id)).all()
        accounts_by_platform = {}
        for account in accounts:
            accounts_by_platform.setdefault(account.platform_id, []).append({
                "id": account.id, "name": account.shop_name, "status": account.status,
                "health": account.health_status, "currency": account.currency,
                "market": account.market,
            })
        owned = or_(Product.source_ref.is_(None), ~Product.source_ref.like("django_luxury:%"),
                    Product.source_ref.like("django_luxury:procurement_purchaseitem:%"))
        available = [Product.archived_at.is_(None), Product.lifecycle_status == "available", owned]
        image_product_ids = select(ProductImage.product_id).distinct()
        return ok({
            "platforms": [{"id": platform.id, "code": platform.code, "name": platform.name,
                           "enabled": platform.enabled, "mode": (platform.capabilities or {}).get("mode", "manual"),
                           "automation_enabled": bool((platform.capabilities or {}).get("automation_enabled")),
                           "accounts": accounts_by_platform.get(platform.id, [])} for platform in platforms],
            "summary": {
                "available_owned": db.session.scalar(select(func.count(Product.id)).where(*available)) or 0,
                "image_ready_owned": db.session.scalar(select(func.count(Product.id)).where(*available, Product.id.in_(image_product_ids))) or 0,
                "connected_accounts": sum(account.status == "enabled" for account in accounts),
                "draft_listings": db.session.scalar(select(func.count(PlatformProduct.id)).where(PlatformProduct.desired_status == "draft")) or 0,
                "active_listings": db.session.scalar(select(func.count(PlatformProduct.id)).where(PlatformProduct.remote_status == "active")) or 0,
            },
        })

    @bp.get("/brands/fen95")
    @permission_required("menu.brands", "product.update", mode="any")
    def fen95_brands():
        from app.services.fen95_base_data import list_rows
        from app.services.order_sync import get_fen95_account

        account = get_fen95_account()
        if account is None:
            return ok({"items": []})
        items = list_rows(account.id, data_type="brand", keyword=(request.args.get("q") or "")[:100], limit=2000)
        return ok({"items": items})

    @bp.get("/brands/miniprogram")
    @permission_required("menu.brands", "product.update", mode="any")
    def miniprogram_brands():
        from app.adapters.miniprogram.adapter import MiniProgramOpenClient, MiniProgramOpenError

        page = request.args.get("page", 1, type=int)
        if page is None or page < 1:
            return fail("页码无效", 42201, 422)
        account = db.session.scalar(
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "wechat_mp", PlatformAccount.status == "enabled")
            .order_by(PlatformAccount.id)
        )
        try:
            data = MiniProgramOpenClient.from_account(account).list_brands(
                q=request.args.get("q", "").strip()[:100],
                page=page, pageSize=20, enabled="true",
            )
        except MiniProgramOpenError as exc:
            return fail(str(exc), 50201, 502)
        return ok(data)

    @bp.get("/platforms/miniprogram/health")
    @permission_required("menu.platforms")
    def miniprogram_health():
        """小程序开放接口连通性检查：优先校验已绑定店铺的凭据。"""
        from app.adapters import get_adapter

        account = db.session.scalar(
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "wechat_mp", PlatformAccount.status == "enabled")
            .order_by(PlatformAccount.id)
        )
        result = get_adapter("wechat_mp").authorize(account)
        if account is not None:
            account.health_status = "healthy" if result.get("success") else "down"
            db.session.commit()
        if not result.get("success"):
            return fail(str(result.get("message")), 50201, 502)
        return ok(result)

    @bp.get("/platform-products")
    @permission_required("menu.publishing.records")
    def list_platform_products():
        from typing import Any

        from flask import request

        from app.models.entities import PlatformProductLog
        from app.services.product_media_storage import primary_images_by_product
        from app.services.publishing import (
            _fen95_listing_editable,
            _wechat_mp_listing_editable,
            _wechat_mp_listing_fields,
            listing_offline,
            sync_state_from_payload,
        )

        def _int_arg(name: str, default: int) -> int:
            try:
                return int(request.args.get(name) or default)
            except (TypeError, ValueError):
                return default

        page = max(1, _int_arg("page", 1))
        page_size = min(100, max(1, _int_arg("page_size", 20)))
        platform_code = (request.args.get("platform_code") or "").strip()
        keyword = (request.args.get("q") or "").strip()

        filters = []
        if platform_code:
            filters.append(Platform.code == platform_code)
        if keyword:
            like = f"%{keyword}%"
            filters.append(or_(Product.title.like(like), Product.product_no.like(like)))

        list_stmt = (
            select(PlatformProduct, Product, PlatformAccount, Platform)
            .join(ProductSku, ProductSku.id == PlatformProduct.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
        )
        if filters:
            list_stmt = list_stmt.where(*filters)
        rows = db.session.execute(
            list_stmt.order_by(PlatformProduct.updated_at.desc(), PlatformProduct.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        total = db.session.scalar(
            select(func.count())
            .select_from(PlatformProduct)
            .join(ProductSku, ProductSku.id == PlatformProduct.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(*filters)
        ) or 0
        platform_options = [
            {"code": code, "name": name}
            for code, name in db.session.execute(
                select(Platform.code, Platform.name)
                .join(PlatformAccount, PlatformAccount.platform_id == Platform.id)
                .join(PlatformProduct, PlatformProduct.account_id == PlatformAccount.id)
                .distinct()
                .order_by(Platform.name)
            ).all()
        ]
        listing_ids = [listing.id for listing, _, _, _ in rows]
        product_ids = [product.id for _, product, _, _ in rows]
        primary_map = primary_images_by_product(product_ids) if product_ids else {}
        action_times: dict[int, dict[str, Any]] = {}
        last_errors: dict[int, str] = {}
        if listing_ids:
            log_rows = db.session.execute(
                select(
                    PlatformProductLog.platform_product_id,
                    PlatformProductLog.action,
                    func.max(PlatformProductLog.created_at),
                )
                .where(
                    PlatformProductLog.platform_product_id.in_(listing_ids),
                    PlatformProductLog.result == "succeeded",
                    PlatformProductLog.action.in_(("publish", "republish", "unpublish")),
                )
                .group_by(PlatformProductLog.platform_product_id, PlatformProductLog.action)
            ).all()
            for listing_id, action, created_at in log_rows:
                action_times.setdefault(listing_id, {})[action] = created_at
            # 每条记录最近一次失败原因，供挂售任务页展示
            error_rows = db.session.execute(
                select(
                    PlatformProductLog.platform_product_id,
                    PlatformProductLog.error,
                )
                .where(
                    PlatformProductLog.platform_product_id.in_(listing_ids),
                    PlatformProductLog.result == "failed",
                )
                .order_by(PlatformProductLog.platform_product_id, PlatformProductLog.created_at.desc(), PlatformProductLog.id.desc())
            ).all()
            for listing_id, error in error_rows:
                if error and listing_id not in last_errors:
                    last_errors[listing_id] = error
        items = []
        for listing, product, account, platform in rows:
            payload = listing.payload if isinstance(listing.payload, dict) else {}
            sync_state = sync_state_from_payload(payload)
            times = action_times.get(listing.id, {})
            publish_times = [ts for key in ("publish", "republish") if (ts := times.get(key))]
            published_at = max(publish_times) if publish_times else None
            unpublish_at = times.get("unpublish")
            delisted_at = unpublish_at if unpublish_at and (published_at is None or unpublish_at >= published_at) else None
            row = {
                "id": listing.id,
                "product_id": product.id,
                "product_title": product.title,
                "product_no": product.product_no,
                "has_image": primary_map.get(product.id) is not None,
                "platform": platform.name,
                "platform_code": platform.code,
                "shop": account.shop_name,
                "account_id": account.id,
                "sku_id": listing.sku_id,
                "desired_status": listing.desired_status,
                "remote_status": listing.remote_status,
                "price": str(listing.price),
                "currency": listing.currency,
                "external_listing_id": listing.external_listing_id,
                "external_sku": listing.external_sku,
                "published_at": published_at.isoformat() if published_at else None,
                "delisted_at": delisted_at.isoformat() if delisted_at else None,
                "last_error": last_errors.get(listing.id),
                "needs_sync": sync_state is not None and not listing_offline(listing.remote_status, listing.desired_status),
                "sync_fields": sync_state.get("fields") if sync_state else [],
                "sync_marked_at": sync_state.get("marked_at") if sync_state else None,
                "updated_at": listing.updated_at.isoformat() if listing.updated_at else None,
            }
            if platform.code == "ebay":
                row["ebay_offer_id"] = payload.get("ebay_offer_id") or listing.external_listing_id
                row["ebay_listing_id"] = payload.get("ebay_listing_id")
                row["ebay_view_item_url"] = payload.get("ebay_view_item_url")
            if platform.code == "fen95":
                audit = payload.get("fen95_audit")
                fields = payload.get("fen95")
                remote_status_meta = payload.get("fen95_remote_status")
                editable, edit_label = _fen95_listing_editable(listing)
                row["fen95_audit"] = audit if isinstance(audit, dict) else None
                row["fen95_remote_status"] = remote_status_meta if isinstance(remote_status_meta, dict) else None
                row["fen95_fields"] = fields if isinstance(fields, dict) else {}
                row["fen95_editable"] = editable
                row["fen95_edit_label"] = edit_label
            if platform.code == "wechat_mp":
                editable, edit_label = _wechat_mp_listing_editable(listing)
                row["wechat_mp_fields"] = _wechat_mp_listing_fields(listing, product)
                row["wechat_mp_editable"] = editable
                row["wechat_mp_edit_label"] = edit_label
            items.append(row)
        return ok(
            {
                "items": items,
                "total": total,
                "page": page,
                "page_size": page_size,
                "platforms": platform_options,
            }
        )

    @bp.get("/platforms/fen95/health")
    @permission_required("menu.platforms")
    def fen95_health():
        from app.adapters import get_adapter

        account = db.session.scalar(
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "fen95", PlatformAccount.status == "enabled")
            .order_by(PlatformAccount.id)
        )
        result = get_adapter("fen95").authorize(account)
        if account is not None:
            account.health_status = "healthy" if result.get("success") else "down"
            db.session.commit()
        if not result.get("success"):
            return fail(str(result.get("message")), 50201, 502)
        return ok(
            {
                "account_id": account.id if account is not None else None,
                "platform_code": "fen95",
                "health": "healthy",
                "message": str(result.get("message") or "95分连接正常"),
            }
        )

    @bp.get("/platforms/fen95/properties")
    @permission_required("publishing.publish")
    def fen95_category_properties():
        """按 95分 叶子类目返回属性定义，供挂售表单填写 property_list。"""
        from flask import request as flask_request

        from app.adapters import get_adapter
        from app.services.publishing import _fen95_category_remote_ids

        try:
            account_id = int(flask_request.args.get("account_id"))
        except (TypeError, ValueError):
            return fail("account_id 必填", 42201, 422)
        account = db.session.get(PlatformAccount, account_id)
        platform = db.session.get(Platform, account.platform_id) if account is not None else None
        if account is None or platform is None or platform.code != "fen95":
            return fail("95分店铺不存在", 40400, 404)
        if account.status != "enabled":
            return fail("店铺未启用", 42201, 422)

        category_id = flask_request.args.get("category_id")
        l1_id: int | None = None
        l2_id: int | None = None
        if category_id not in (None, ""):
            try:
                child_id = int(category_id)
            except (TypeError, ValueError):
                return fail("category_id 须为整数", 42201, 422)
        else:
            try:
                sku = db.session.get(ProductSku, int(flask_request.args.get("sku_id")))
            except (TypeError, ValueError):
                return fail("sku_id 或 category_id 必填", 42201, 422)
            product = db.session.get(Product, sku.product_id) if sku is not None else None
            if product is None:
                return fail("SKU 或商品不存在", 40400, 404)
            l1_id, l2_id = _fen95_category_remote_ids(product)
            child_id = l2_id or l1_id
            if child_id is None:
                return fail("商品未维护 95分类目，无法加载属性", 42201, 422)

        result = get_adapter("fen95").query_category_properties(account, child_id)
        if not result.get("success"):
            return fail(str(result.get("message") or "属性列表获取失败"), 50201, 502)
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        raw_list = data.get("list") if isinstance(data.get("list"), list) else []
        rows = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                property_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            try:
                property_type = int(item.get("property_type") or 0)
            except (TypeError, ValueError):
                property_type = 0
            try:
                is_required = int(item.get("is_required") or 0)
            except (TypeError, ValueError):
                is_required = 0
            rows.append(
                {
                    "id": property_id,
                    "name": str(item.get("name") or "").strip(),
                    "property_type": property_type,
                    "value_options": str(item.get("value_options") or "").strip(),
                    "is_required": 1 if is_required == 1 else 0,
                }
            )
        from app.services.fen95_base_data import fen95_quality_options

        return ok(
            {
                "child_category_id": child_id,
                "l1_category_id": l1_id,
                "l2_category_id": l2_id,
                "list": rows,
                # 当前类目业务线的 95分 成色候选，供挂售表单 quality 选择
                "qualities": fen95_quality_options(account.id, l1_id, child_id),
            }
        )

    @bp.get("/platforms/ebay/fx-rate")
    @permission_required("menu.publishing")
    def ebay_fx_rate():
        # 挂售表单用：CNY 售价 → USD（eBay 定价）的换算汇率
        from app.services.fx import usd_cny_rate

        rate, source = usd_cny_rate()
        return ok({"base": "USD", "quote": "CNY", "rate": str(rate), "source": source})

    @bp.get("/platforms/ebay/health")
    @permission_required("menu.platforms")
    def ebay_health():
        from app.adapters import get_adapter

        account = db.session.scalar(
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "ebay", PlatformAccount.status == "enabled")
            .order_by(PlatformAccount.id)
        )
        result = get_adapter("ebay").authorize(account)
        if account is not None:
            account.health_status = "healthy" if result.get("success") else "down"
            db.session.commit()
        if not result.get("success"):
            return fail(str(result.get("message")), 50201, 502)
        return ok(result)

    def _ebay_account_for_policies(account_id: int):
        row = db.session.execute(
            select(PlatformAccount, Platform)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(PlatformAccount.id == account_id)
        ).first()
        if row is None:
            return None, fail("店铺不存在", 40400, 404)
        account, platform = row
        if platform.code != "ebay":
            return None, fail("仅 eBay 店铺支持政策检测", 42201, 422)
        return account, None

    def _ebay_listing_setup_payload(account_id: int, *, persist: bool = False):
        from app.services.ebay_policies import detect_ebay_listing_setup

        account, error = _ebay_account_for_policies(account_id)
        if error is not None:
            return error
        return ok(detect_ebay_listing_setup(account, persist=persist))

    @bp.get("/platforms/accounts/<int:account_id>/ebay/listing-setup")
    @permission_required("menu.platforms", "account.authorize", mode="any")
    def ebay_account_listing_setup(account_id: int):
        """拉取 eBay 付款/配送/退货政策，并与店铺 config 中已保存的 ID 核对。"""
        return _ebay_listing_setup_payload(account_id)

    @bp.post("/platforms/accounts/<int:account_id>/ebay/policies/detect")
    @permission_required("menu.platforms", "account.authorize", mode="any")
    def ebay_account_policies_detect(account_id: int):
        """POST 检测政策（避免 GET 查询参数被代理丢弃）。"""
        return _ebay_listing_setup_payload(account_id, persist=True)

    @bp.post("/platforms/accounts/<int:account_id>/ebay/policies/bootstrap")
    @permission_required("account.authorize")
    def ebay_account_policies_bootstrap(account_id: int):
        """沙箱/生产：创建或选用 Business Policies 并写入店铺 config。"""
        from app.services.ebay_policies import EbayPolicyError, bootstrap_ebay_business_policies

        account, error = _ebay_account_for_policies(account_id)
        if error is not None:
            return error
        try:
            data = bootstrap_ebay_business_policies(account, persist=True)
            from app.services.ebay_policies import detect_ebay_listing_setup

            data["ebay_listing_setup"] = detect_ebay_listing_setup(account, persist=True)
        except EbayPolicyError as exc:
            return fail(str(exc), 42202, 422)
        return ok(data, message="Business Policies 已就绪")

    def _ebay_enabled_account(account_id: int | None = None):
        stmt = (
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "ebay", PlatformAccount.status == "enabled")
        )
        if account_id:
            stmt = stmt.where(PlatformAccount.id == account_id)
        return db.session.scalar(stmt.order_by(PlatformAccount.id))

    def _ebay_marketplace_or_default(param: str | None) -> str:
        from app.adapters.ebay import _marketplace_id

        text = str(param or "").strip()
        if text:
            return _marketplace_id(None, text)
        return _marketplace_id(_ebay_enabled_account(), None)

    @bp.get("/platforms/ebay/categories/status")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_category_tree_status():
        from app.services.ebay_categories import tree_status

        marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
        return ok(tree_status(marketplace_id))

    @bp.post("/platforms/ebay/categories/sync")
    @permission_required("publishing.publish")
    def ebay_category_tree_sync():
        from app.services.ebay_categories import EbayCategoryError, sync_category_tree

        body = request.get_json(silent=True) or {}
        account = _ebay_enabled_account(int(body["account_id"]) if body.get("account_id") else None)
        if account is None:
            return fail("未找到已启用的 eBay 店铺", 40400, 404)
        try:
            data = sync_category_tree(account)
        except Exception as exc:  # noqa: BLE001 - 包含 EbayCategoryError / EbayOpenError
            return fail(str(exc), 50201, 502)
        return ok(data, message=f"eBay 类目树已同步（{data['categories']} 个类目）")

    @bp.get("/platforms/ebay/categories/version")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_category_tree_version():
        from app.services.ebay_categories import EbayCategoryError, check_tree_version

        account = _ebay_enabled_account(request.args.get("account_id", type=int))
        if account is None:
            return fail("未找到已启用的 eBay 店铺", 40400, 404)
        try:
            return ok(check_tree_version(account))
        except EbayCategoryError as exc:
            return fail(str(exc), 42201, 422)

    @bp.get("/platforms/ebay/category-mapping")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_category_mapping_default():
        """商品本地类目对应的默认 eBay 类目（挂售表单自动预填用）。"""
        from app.models.entities import EbayCategory
        from app.services.ebay_categories import resolve_category_mapping

        category_id = request.args.get("category_id", type=int)
        if not category_id:
            return fail("category_id 必填", 42201, 422)
        marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
        mapping = resolve_category_mapping(category_id, marketplace_id)
        if mapping is not None:
            cached = EbayCategory.query.filter_by(
                marketplace_id=marketplace_id, category_id=str(mapping.get("ebay_category_id") or "")
            ).first()
            if cached is not None:
                mapping["ebay_category_name_zh"] = cached.name_zh or ""
                mapping["ebay_category_path_zh"] = cached.path_zh or ""
        return ok({"marketplace_id": marketplace_id, "mapping": mapping})

    @bp.get("/platforms/ebay/categories/search")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_categories_search():
        from app.services.ebay_categories import search_categories

        marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
        limit = request.args.get("limit", type=int) or 30
        with_translation = str(request.args.get("zh") or "").lower() in ("1", "true")
        scope = (request.args.get("scope") or "").strip() or None
        rows = search_categories(
            marketplace_id,
            request.args.get("q") or "",
            limit=limit,
            with_translation=with_translation,
            scope=scope,
        )
        return ok({"marketplace_id": marketplace_id, "items": rows})

    @bp.get("/platforms/ebay/categories/children")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_categories_children():
        from app.services.ebay_categories import child_categories

        marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
        parent = (request.args.get("parent_category_id") or "").strip() or None
        return ok({"marketplace_id": marketplace_id, "items": child_categories(marketplace_id, parent)})

    @bp.get("/platforms/ebay/categories/suggest")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_categories_suggest():
        from app.services.ebay_categories import EbayCategoryError, suggest_categories

        account = _ebay_enabled_account(request.args.get("account_id", type=int))
        if account is None:
            return fail("未找到已启用的 eBay 店铺", 40400, 404)
        try:
            rows = suggest_categories(
                account,
                request.args.get("q") or "",
                marketplace_id=request.args.get("marketplace_id"),
                limit=request.args.get("limit", type=int) or 10,
            )
        except EbayCategoryError as exc:
            return fail(str(exc), 42201, 422)
        return ok({"items": rows})

    @bp.get("/platforms/ebay/categories/aspects")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_category_aspects():
        from app.services.catalog_associations import _assign_dynamic_aspects
        from app.services.ebay_categories import (
            EbayCategoryError,
            cached_category_aspects,
            get_category_aspects,
        )

        def with_local_fields(items: list[dict]) -> list[dict]:
            """标记类目属性对应的本地商品字段（系列/货号/颜色等），挂售表单据此预填。"""
            if not items:
                return items
            try:
                assigned = _assign_dynamic_aspects(items)
            except Exception:  # noqa: BLE001 - 属性结构异常时不阻断属性加载
                return items
            fields = {str(aspect.get("name") or ""): field for field, aspect in assigned.items()}
            return [{**item, "local_field": fields.get(str(item.get("name") or ""))} for item in items]

        account = _ebay_enabled_account(request.args.get("account_id", type=int))
        category_id = (request.args.get("category_id") or "").strip()
        if not category_id:
            return fail("category_id 不能为空", 42201, 422)
        refresh = request.args.get("refresh") in ("1", "true")
        with_translation = str(request.args.get("zh") or "").lower() in ("1", "true")
        aspect_name = (request.args.get("aspect") or "").strip() or None
        if account is None:
            marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
            return ok(
                {
                    "marketplace_id": marketplace_id,
                    "category_id": category_id,
                    "items": with_local_fields(
                        cached_category_aspects(
                            marketplace_id,
                            category_id,
                            with_translation=with_translation,
                            aspect_name=aspect_name,
                        )
                    ),
                }
            )
        try:
            rows = with_local_fields(
                get_category_aspects(
                    account,
                    category_id,
                    marketplace_id=request.args.get("marketplace_id"),
                    refresh=refresh,
                    with_translation=with_translation,
                    aspect_name=aspect_name,
                )
            )
        except EbayCategoryError as exc:
            return fail(str(exc), 42201, 422)
        except Exception as exc:  # noqa: BLE001 - 包含 EbayOpenError
            return fail(str(exc), 50201, 502)
        from app.adapters.ebay import _marketplace_id

        marketplace_id = _marketplace_id(account, request.args.get("marketplace_id"))
        return ok({"marketplace_id": marketplace_id, "category_id": category_id, "items": rows})

    @bp.get("/platforms/ebay/category-mappings")
    @permission_required("menu.platforms", "publishing.publish", mode="any")
    def ebay_category_mappings_list():
        from app.services.ebay_categories import list_category_mappings

        marketplace_id = _ebay_marketplace_or_default(request.args.get("marketplace_id"))
        return ok({"marketplace_id": marketplace_id, "items": list_category_mappings(marketplace_id)})

    @bp.post("/platforms/ebay/category-mappings")
    @permission_required("publishing.publish")
    def ebay_category_mappings_upsert():
        from app.services.ebay_categories import EbayCategoryError, upsert_category_mapping

        body = request.get_json(silent=True) or {}
        try:
            mapping = upsert_category_mapping(
                int(body.get("local_category_id") or 0),
                _ebay_marketplace_or_default(body.get("marketplace_id")),
                str(body.get("ebay_category_id") or ""),
                is_default=body.get("is_default"),
                ebay_category_name=(str(body.get("ebay_category_name") or "").strip() or None),
                ebay_category_path=(str(body.get("ebay_category_path") or "").strip() or None),
            )
        except (TypeError, ValueError):
            return fail("local_category_id 无效", 42201, 422)
        except EbayCategoryError as exc:
            return fail(str(exc), 42201, 422)
        return ok(mapping, message="eBay 类目映射已保存")

    @bp.delete("/platforms/ebay/category-mappings/<int:mapping_id>")
    @permission_required("publishing.publish")
    def ebay_category_mappings_delete(mapping_id: int):
        from app.services.ebay_categories import EbayCategoryError, delete_category_mapping

        try:
            delete_category_mapping(mapping_id)
        except EbayCategoryError as exc:
            return fail(str(exc), 40400, 404)
        return ok({"id": mapping_id}, message="映射已删除")

    @bp.get("/platforms/ebay/oauth/authorize-url")
    @permission_required("account.authorize")
    def ebay_oauth_authorize_url():
        import secrets

        from flask import request

        from app.adapters.ebay import EbayOpenClient, EbayOpenError

        account_id = request.args.get("account_id", type=int)
        stmt = (
            select(PlatformAccount)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Platform.code == "ebay", PlatformAccount.status == "enabled")
        )
        if account_id:
            stmt = stmt.where(PlatformAccount.id == account_id)
        account = db.session.scalar(stmt.order_by(PlatformAccount.id))
        if account is None:
            return fail("未找到已启用的 eBay 店铺", 40400, 404)
        try:
            client = EbayOpenClient.from_account(account)
            state = secrets.token_urlsafe(24)
            config = dict(account.config or {})
            config["oauth_state"] = state
            account.config = config
            db.session.commit()
            url = client.build_user_authorize_url(state=state)
        except EbayOpenError as exc:
            return fail(str(exc), 42201, 422)
        return ok({"account_id": account.id, "authorize_url": url, "state": state, "ru_name": client.ru_name})

    @bp.post("/platforms/ebay/oauth/exchange")
    @permission_required("account.authorize")
    def ebay_oauth_exchange():
        from flask import request

        from app.services.ebay_oauth import EbayOAuthError, complete_ebay_user_oauth

        body = request.get_json(silent=True) or {}
        code = str(body.get("code") or "").strip()
        state = str(body.get("state") or "").strip()
        account_id = body.get("account_id")
        try:
            data = complete_ebay_user_oauth(
                code=code,
                state=state,
                account_id=int(account_id) if account_id is not None else None,
            )
        except EbayOAuthError as exc:
            return fail(str(exc), 42201 if "必填" in str(exc) or "不匹配" in str(exc) else 50201, 422 if "必填" in str(exc) or "不匹配" in str(exc) else 502)
        return ok(data, message="eBay 卖家授权成功")

    @bp.get("/platforms/ebay/oauth/callback")
    def ebay_oauth_callback():
        """eBay 授权后浏览器回调（无需登录）。RuName 的 Auth Accepted URL 指向此地址。"""
        from urllib.parse import quote

        from flask import current_app, redirect, request

        from app.services.ebay_oauth import EbayOAuthError, complete_ebay_user_oauth

        base = str(current_app.config.get("EBAY_OAUTH_SUCCESS_URL") or "http://localhost:3000/platforms").rstrip("/")
        success = f"{base}?ebay_oauth=success"
        failure = f"{base}?ebay_oauth=error"

        error = (request.args.get("error_description") or request.args.get("error") or "").strip()
        if error:
            return redirect(f"{failure}&message={quote(error[:200])}")

        code = (request.args.get("code") or "").strip()
        state = (request.args.get("state") or "").strip()
        if not code:
            return redirect(f"{failure}&message={quote('缺少授权码 code')}")

        try:
            data = complete_ebay_user_oauth(code=code, state=state)
        except EbayOAuthError as exc:
            return redirect(f"{failure}&message={quote(str(exc)[:200])}")

        return redirect(
            f"{success}&account_id={data['account_id']}&shop={quote(str(data.get('shop_name') or ''))}"
        )

    @bp.get("/platforms/ebay/oauth/setup")
    @permission_required("menu.platforms", "account.authorize", mode="any")
    def ebay_oauth_setup():
        from flask import current_app, request as flask_request

        from app.adapters.ebay import EbayOpenClient, EbayOpenError
        from app.services.ebay_policies import detect_ebay_listing_setup
        from app.services.order_sync import get_ebay_account

        account_id = flask_request.args.get("account_id", type=int)
        account = get_ebay_account(account_id or None)
        if account is None:
            return fail("未找到 eBay 店铺", 40400, 404)
        try:
            client = EbayOpenClient.from_account(account)
        except EbayOpenError as exc:
            return fail(str(exc), 42201, 422)
        public_base = str(current_app.config.get("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")
        if not public_base:
            public_base = (flask_request.host_url or "http://127.0.0.1:5000/").rstrip("/")
        account_config = account.config if isinstance(account.config, dict) else {}
        active_environment = str(account_config.get("environment") or client.environment or "sandbox").strip().lower()
        from app.common.credentials import CredentialError, decrypt_credentials

        creds: dict = {}
        if account.credentials_ciphertext:
            try:
                creds = decrypt_credentials(account.credentials_ciphertext) or {}
            except CredentialError:
                creds = {}
        snapshots = creds.get("environment_snapshots")
        snapshots = snapshots if isinstance(snapshots, dict) else {}

        def _environment_setup(env: str) -> dict:
            if env == active_environment:
                ru_name = str(account_config.get("ru_name") or client.ru_name or "")
                base = str(account_config.get("callback_base_url") or "").strip().rstrip("/") or public_base
                authorized = bool(creds.get("user_refresh_token"))
            else:
                snap = snapshots.get(env)
                snap = snap if isinstance(snap, dict) else {}
                ru_name = str(snap.get("ru_name") or "")
                base = str(snap.get("callback_base_url") or "").strip().rstrip("/") or public_base
                authorized = bool(snap.get("user_refresh_token"))
            return {
                "ru_name": ru_name,
                "callback_base_url": base,
                "callback_url": f"{base}/api/v1/platforms/ebay/oauth/callback",
                "user_authorized": authorized,
            }

        environments = {env: _environment_setup(env) for env in ("sandbox", "production")}
        payload = {
            "account_id": account.id,
            "ru_name": client.ru_name,
            "environment": client.environment,
            "callback_url": environments[active_environment]["callback_url"],
            "environments": environments,
            "oauth_success_redirect": current_app.config.get("EBAY_OAUTH_SUCCESS_URL"),
            "hint": "沙箱与生产环境的 RuName 和回调地址互相独立：在 eBay Developer → User Tokens 中将对应环境 RuName 的 Auth Accepted URL 设为该环境的回调地址。",
        }
        include_policies = (
            str(flask_request.args.get("policies") or "").lower() in {"1", "true", "yes"}
            or flask_request.headers.get("X-Ebay-Listing-Setup") == "1"
        )
        if include_policies:
            payload["ebay_listing_setup"] = detect_ebay_listing_setup(account)
        return ok(payload)

    def _publish_body():
        from flask import request

        return request.get_json(silent=True) or {}

    @bp.post("/platform-products/publish")
    @permission_required("publishing.publish")
    def publish_platform_product_route():
        from app.services.publishing import PublishingError, publish_platform_product

        body = _publish_body()
        try:
            account_id = int(body.get("account_id"))
            sku_id = int(body.get("sku_id"))
        except (TypeError, ValueError):
            return fail("account_id 与 sku_id 必填", 42201, 422)
        price = body.get("price")
        platform_payload = body.get("platform_payload") if isinstance(body.get("platform_payload"), dict) else body
        try:
            listing = publish_platform_product(
                account_id,
                sku_id,
                price=price or "0",
                platform_payload=platform_payload,
            )
        except PublishingError as exc:
            return fail(str(exc), 42202, 422)
        return ok({"listing_id": listing.id, "external_listing_id": listing.external_listing_id, "remote_status": listing.remote_status})

    @bp.post("/platform-products/unpublish")
    @permission_required("publishing.unpublish")
    def unpublish_platform_product_route():
        from app.services.publishing import PublishingError, unpublish_platform_product

        body = _publish_body()
        listing_id = body.get("listing_id")
        if listing_id is None:
            return fail("listing_id 必填", 42201, 422)
        try:
            listing = unpublish_platform_product(int(listing_id))
        except (PublishingError, ValueError, TypeError) as exc:
            return fail(str(exc), 42202, 422)
        return ok({"listing_id": listing.id, "remote_status": listing.remote_status})

    @bp.post("/platform-products/republish")
    @permission_required("publishing.publish")
    def republish_platform_product_route():
        from app.services.publishing import PublishingError, republish_platform_product

        body = _publish_body()
        listing_id = body.get("listing_id")
        if listing_id is None:
            return fail("listing_id 必填", 42201, 422)
        try:
            listing = republish_platform_product(int(listing_id))
        except (PublishingError, ValueError, TypeError) as exc:
            return fail(str(exc), 42202, 422)
        from app.models.entities import Platform, PlatformAccount

        account = db.session.get(PlatformAccount, listing.account_id)
        platform = db.session.get(Platform, account.platform_id) if account is not None else None
        message = "已提交重新上架审核" if platform is not None and platform.code == "fen95" else "已重新上架"
        return ok({"listing_id": listing.id, "remote_status": listing.remote_status}, message=message)

    @bp.post("/platform-products/update-info")
    @permission_required("publishing.publish")
    def update_platform_product_info_route():
        """修改商品信息：95分 updateOrderGoods / 微信小程序商品同步（仅可编辑状态）。"""
        from flask import g

        from app.extensions import db
        from app.models.entities import Platform, PlatformAccount
        from app.services.publishing import PublishingError, update_platform_product_info

        body = _publish_body()
        listing_id = body.get("listing_id")
        if listing_id is None:
            return fail("listing_id 必填", 42201, 422)
        fields: dict = {}
        for nested_key in ("fen95", "wechat_mp"):
            nested = body.get(nested_key)
            if isinstance(nested, dict):
                fields.update(nested)
        for key in (
            "title",
            "brand_id",
            "l1_category_id",
            "l2_category_id",
            "first_img",
            "general_imgs",
            "cover",
            "images",
            "quality",
            "price",
            "size",
            "parts",
            "code",
            "remark",
            "flaw_imgs",
            "flaw_desc",
            "fit_id",
            "support_bargain",
            "property_list",
            "condition",
            "specs",
            "accessories",
            "care_note",
            "careNote",
            "defects",
            "material",
            "size",
            "series_id",
            "series_name",
            "category_id",
            "category_name",
            "authenticated",
        ):
            if key in body:
                fields[key] = body[key]
        try:
            listing = update_platform_product_info(
                int(listing_id), fields, actor_id=getattr(g, "current_user_id", None)
            )
        except (PublishingError, ValueError, TypeError) as exc:
            return fail(str(exc), 42202, 422)
        account = db.session.get(PlatformAccount, listing.account_id)
        platform = db.session.get(Platform, account.platform_id) if account is not None else None
        message = (
            "小程序商品信息已修改并同步"
            if platform is not None and platform.code == "wechat_mp"
            else "商品信息已提交，等待平台处理"
        )
        data = {
            "listing_id": listing.id,
            "remote_status": listing.remote_status,
            "price": str(listing.price),
            "title": listing.title,
        }
        if platform is not None and platform.code == "wechat_mp":
            payload = listing.payload if isinstance(listing.payload, dict) else {}
            saved = payload.get("wechat_mp")
            data["wechat_mp_fields"] = saved if isinstance(saved, dict) else {}
        return ok(data, message=message)

    @bp.delete("/platform-products/<int:listing_id>")
    @permission_required("publishing.unpublish")
    def delete_platform_product_route(listing_id: int):
        from sqlalchemy import delete as sa_delete

        from app.models.entities import PlatformProduct, PlatformProductLog

        listing = db.session.get(PlatformProduct, listing_id)
        if listing is None:
            return fail("挂售任务不存在", 40400, 404)
        remote = (listing.remote_status or "").lower()
        desired = (listing.desired_status or "").lower()
        if desired != "inactive" and remote in {"active", "pending", "listed"}:
            return fail("该记录仍在售，请先下架再删除", 42201, 422)
        db.session.execute(
            sa_delete(PlatformProductLog).where(PlatformProductLog.platform_product_id == listing.id)
        )
        db.session.delete(listing)
        db.session.commit()
        return ok({"listing_id": listing_id}, message="挂售任务已删除")

    @bp.post("/platform-products/batch-publish")
    @permission_required("publishing.publish")
    def batch_publish_platform_products():
        from app.services.publishing import PublishingError, publish_platform_product

        body = _publish_body()
        items = body.get("items")
        if not isinstance(items, list) or not items:
            return fail("items 需为非空数组", 42201, 422)
        results = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                results.append({"index": index, "ok": False, "error": "无效条目"})
                continue
            try:
                listing = publish_platform_product(
                    int(item["account_id"]),
                    int(item["sku_id"]),
                    price=item.get("price") or "0",
                    platform_payload=item,
                )
                results.append({"index": index, "ok": True, "listing_id": listing.id, "external_listing_id": listing.external_listing_id})
            except (PublishingError, ValueError, TypeError, KeyError) as exc:
                results.append({"index": index, "ok": False, "error": str(exc)})
        succeeded = sum(1 for row in results if row.get("ok"))
        return ok({"results": results, "succeeded": succeeded, "failed": len(results) - succeeded})

    @bp.post("/platform-products/batch-unpublish")
    @permission_required("publishing.unpublish")
    def batch_unpublish_platform_products():
        from app.services.publishing import PublishingError, unpublish_platform_product

        body = _publish_body()
        listing_ids = body.get("listing_ids")
        if not isinstance(listing_ids, list) or not listing_ids:
            return fail("listing_ids 需为非空数组", 42201, 422)
        results = []
        for listing_id in listing_ids:
            try:
                listing = unpublish_platform_product(int(listing_id))
                results.append({"listing_id": listing.id, "ok": True})
            except (PublishingError, ValueError, TypeError) as exc:
                results.append({"listing_id": listing_id, "ok": False, "error": str(exc)})
        return ok({"results": results})

    @bp.post("/platform-products/publish-snapshots")
    @permission_required("publishing.publish")
    def publish_snapshots():
        """挂售表单回填：返回每个店铺+SKU 最近一次提交的 eBay 挂售内容。"""
        from app.models.entities import EbayCategory, PlatformProductLog

        body = _publish_body()
        items = body.get("items")
        if not isinstance(items, list) or not items:
            return fail("items 需为非空数组（含 account_id、sku_id）", 42201, 422)
        snapshots = []
        for item in items[:200]:
            if not isinstance(item, dict):
                continue
            try:
                account_id = int(item.get("account_id"))
                sku_id = int(item.get("sku_id"))
            except (TypeError, ValueError):
                continue
            listing = db.session.scalar(
                select(PlatformProduct).where(
                    PlatformProduct.account_id == account_id,
                    PlatformProduct.sku_id == sku_id,
                )
            )
            if listing is None:
                continue
            platform_code = db.session.scalar(
                select(Platform.code)
                .join(PlatformAccount, PlatformAccount.platform_id == Platform.id)
                .where(PlatformAccount.id == account_id)
            )
            if platform_code != "ebay":
                continue
            log = db.session.scalar(
                select(PlatformProductLog)
                .where(
                    PlatformProductLog.platform_product_id == listing.id,
                    PlatformProductLog.action == "publish",
                )
                .order_by(PlatformProductLog.id.desc())
            )
            snapshot = log.request_snapshot if log is not None and isinstance(log.request_snapshot, dict) else {}
            if not snapshot:
                continue
            category_id = str(snapshot.get("category_id") or "").strip()
            category = None
            if category_id:
                category = db.session.scalar(
                    select(EbayCategory)
                    .where(EbayCategory.category_id == category_id)
                    .order_by(EbayCategory.id.desc())
                )
            meta = listing.payload if isinstance(listing.payload, dict) else {}
            snapshots.append(
                {
                    "account_id": account_id,
                    "sku_id": sku_id,
                    "platform_product_id": listing.id,
                    "desired_status": listing.desired_status,
                    "remote_status": listing.remote_status,
                    "ebay_listing_id": meta.get("ebay_listing_id"),
                    "ebay_view_item_url": meta.get("ebay_view_item_url"),
                    "title_en": snapshot.get("title_en"),
                    "description_en": snapshot.get("description_en"),
                    "description_html": snapshot.get("description_html"),
                    "price": snapshot.get("price"),
                    "category_id": category_id or None,
                    "category_name": category.name if category is not None else None,
                    "category_name_zh": category.name_zh if category is not None else None,
                    "aspects": snapshot.get("aspects") if isinstance(snapshot.get("aspects"), dict) else None,
                    "image_urls": snapshot.get("image_urls") if isinstance(snapshot.get("image_urls"), list) else None,
                }
            )
        return ok({"items": snapshots})

    @bp.post("/platform-products/reconcile")
    @permission_required("publishing.publish")
    def reconcile_platform_product_route():
        from app.services.publishing import PublishingError, reconcile_platform_product

        body = _publish_body()
        listing_id = body.get("listing_id")
        if listing_id is None:
            return fail("listing_id 必填", 42201, 422)
        try:
            listing = reconcile_platform_product(int(listing_id))
        except (PublishingError, ValueError, TypeError) as exc:
            return fail(str(exc), 42202, 422)
        return ok({"listing_id": listing.id, "remote_status": listing.remote_status})

    @bp.post("/publishing/tasks")
    @permission_required("publishing.publish")
    def create_publishing_task():
        """创建上架任务：先写占位记录，再投递 Celery 异步执行，立即返回。"""
        from flask import current_app, g, request

        from app.services.publishing import PublishingError, create_pending_listings

        body = request.get_json(silent=True) or {}
        items = body.get("items")
        if not isinstance(items, list) or not items:
            return fail("items 需为非空数组（含 account_id、sku_id、price，95分需 fen95 字段）", 42201, 422)
        actor_id = getattr(g, "current_user_id", None)
        try:
            normalized = create_pending_listings(items, actor_id=actor_id)
        except PublishingError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        try:
            from app.tasks.publishing import publish_listings

            async_result = publish_listings.delay(normalized, actor_id)
        except Exception as exc:  # noqa: BLE001 - 队列不可用时明确提示
            current_app.logger.exception("failed to enqueue publishing task")
            return fail(f"挂售任务入队失败：{exc}", 50000, 500)
        return ok(
            {"queued": len(normalized), "task_id": async_result.id},
            message=f"已提交 {len(normalized)} 条挂售任务，正在后台处理",
        )


def _register_ai(bp: Blueprint) -> None:
    import json

    from flask import current_app, g, request, send_file
    from sqlalchemy import select

    from app.common.auth import permission_required
    from app.common.time import utcnow
    from app.extensions import db
    from app.models.entities import AiRecognitionField, AiRecognitionImage, AiRecognitionResult, AiRecognitionTask
    from app.services.recognition import (
        MAX_IMAGES,
        create_product_from_fields,
        create_task_with_job,
        recognition_media_root,
        run_recognition_task,
        serialize_result,
        store_task_images,
    )

    def load_result(result_id: int) -> AiRecognitionResult | None:
        return db.session.get(AiRecognitionResult, result_id)

    @bp.post("/ai/product-recognition")
    @permission_required("menu.ai.recognition", "procurement.create", mode="any")
    def start_product_recognition():
        files = request.files.getlist("images")
        if not files:
            return fail("请上传至少一张图片", 42201, 422)
        if len(files) > MAX_IMAGES:
            return fail("每组最多 20 张图片", 42201, 422)
        user_id = getattr(g, "current_user_id", None)
        # 前端按当前类目传入动态属性（eBay 属性名），让模型一并提取
        aspects: list[dict[str, str]] = []
        raw_aspects = request.form.get("aspects")
        if raw_aspects:
            try:
                parsed_aspects = json.loads(raw_aspects)
            except json.JSONDecodeError:
                parsed_aspects = None
            if isinstance(parsed_aspects, list):
                aspects = [item for item in parsed_aspects if isinstance(item, dict)]
        try:
            task = create_task_with_job(user_id)
            images = store_task_images(task.id, files)
            result = run_recognition_task(task, images, user_id, aspects)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        except Exception:
            current_app.logger.exception("product recognition failed")
            db.session.rollback()
            return fail("创建识别任务失败", 50000, 500)
        return ok(serialize_result(result))

    @bp.get("/ai/tasks/<int:task_id>")
    @permission_required("menu.ai.records", "menu.ai.recognition", mode="any")
    def get_recognition_task(task_id: int):
        task = db.session.get(AiRecognitionTask, task_id)
        if task is None:
            return fail("识别任务不存在", 40400, 404)
        result = db.session.scalar(
            select(AiRecognitionResult)
            .where(AiRecognitionResult.task_id == task_id)
            .order_by(AiRecognitionResult.attempt_no.desc())
        )
        return ok({
            "id": task.id,
            "status": task.status,
            "provider": task.provider,
            "model_version": task.model_version,
            "image_count": task.image_count,
            "error": task.error,
            "latest_result": serialize_result(result) if result else None,
        })

    @bp.get("/ai/results/<int:result_id>")
    @permission_required("menu.ai.records", "menu.ai.recognition", mode="any")
    def get_recognition_result(result_id: int):
        result = load_result(result_id)
        if result is None:
            return fail("识别结果不存在", 40400, 404)
        return ok(serialize_result(result))

    @bp.put("/ai/results/<int:result_id>")
    @permission_required("menu.ai.recognition")
    def update_recognition_result(result_id: int):
        result = load_result(result_id)
        if result is None:
            return fail("识别结果不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        fields = payload.get("fields") or {}
        if not isinstance(fields, dict):
            return fail("字段格式无效", 42201, 422)
        rows = db.session.scalars(
            select(AiRecognitionField).where(AiRecognitionField.result_id == result_id)
        ).all()
        row_map = {row.field_code: row for row in rows}
        user_id = getattr(g, "current_user_id", None)
        for code, value in fields.items():
            row = row_map.get(code)
            if row is None:
                continue
            row.confirmed_value = value
            row.reviewer_id = user_id
            row.confirmed_at = utcnow()
        db.session.commit()
        return ok(serialize_result(result))

    @bp.post("/ai/results/<int:result_id>/retry")
    @permission_required("menu.ai.recognition")
    def retry_recognition_result(result_id: int):
        result = load_result(result_id)
        if result is None:
            return fail("识别结果不存在", 40400, 404)
        task = db.session.get(AiRecognitionTask, result.task_id)
        if task is None:
            return fail("识别任务不存在", 40400, 404)
        images = db.session.scalars(
            select(AiRecognitionImage)
            .where(AiRecognitionImage.task_id == task.id)
            .order_by(AiRecognitionImage.sort_order, AiRecognitionImage.id)
        ).all()
        if not images:
            return fail("识别图片不存在", 40400, 404)
        user_id = getattr(g, "current_user_id", None)
        try:
            fresh = run_recognition_task(task, images, user_id)
            db.session.commit()
        except Exception:
            db.session.rollback()
            return fail("重新识别失败", 50000, 500)
        return ok(serialize_result(fresh))

    @bp.post("/ai/results/<int:result_id>/confirm")
    @permission_required("menu.ai.recognition")
    def confirm_recognition_result(result_id: int):
        result = load_result(result_id)
        if result is None:
            return fail("识别结果不存在", 40400, 404)
        if result.confirmed_product_id:
            return fail("识别结果已生成商品", 40900, 409)
        payload = request.get_json(silent=True) or {}
        fields = payload.get("fields") or {}
        if not isinstance(fields, dict):
            return fail("字段格式无效", 42201, 422)
        submit_review = bool(payload.get("submit_review"))
        user_id = getattr(g, "current_user_id", None)
        try:
            product = create_product_from_fields(
                fields,
                user_id=user_id,
                submit_review=submit_review,
                recognition_result_id=result.id,
            )
            result.confirmed_product_id = product.id
            rows = db.session.scalars(
                select(AiRecognitionField).where(AiRecognitionField.result_id == result_id)
            ).all()
            for row in rows:
                if row.field_code in fields:
                    row.confirmed_value = fields[row.field_code]
                    row.reviewer_id = user_id
                    row.confirmed_at = utcnow()
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        except Exception:
            db.session.rollback()
            return fail("生成商品草稿失败", 50000, 500)
        return ok({
            "product_id": product.id,
            "product_no": product.product_no,
            "title": product.title,
            "review_status": product.review_status,
            "result_id": result.id,
        })

    @bp.get("/ai/recognition-images/<int:image_id>")
    @permission_required("menu.ai.records", "menu.ai.recognition", mode="any")
    def get_recognition_image(image_id: int):
        image = db.session.get(AiRecognitionImage, image_id)
        if image is None:
            return fail("识别图片不存在", 40400, 404)
        root = recognition_media_root()
        file_path = (root / image.object_key).resolve()
        if not file_path.is_relative_to(root) or not file_path.is_file():
            return fail("识别图片文件不存在", 40400, 404)
        response = send_file(file_path, mimetype=image.mime_type, conditional=True)
        response.headers["Cache-Control"] = "private, max-age=300"
        return response


def _register_collection(bp: Blueprint) -> None:
    from typing import Any

    from flask import g, request
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import CollectionResult, CollectionSource, CollectionTask, Job, User
    from app.services.collection import (
        confirm_collection_result,
        create_collection_crawler_job,
        find_similar_products,
        run_demo_crawler_job,
        refresh_collection_job,
        run_collection_task,
        serialize_job_row,
        serialize_task_detail,
        serialize_task_row,
    )
    from app.services.crawler_adapters import adapter_meta

    @bp.get("/collection/sources")
    @permission_required("menu.collection", "menu.collection.records", mode="any")
    def list_collection_sources():
        sources = db.session.scalars(select(CollectionSource).order_by(CollectionSource.name)).all()
        return ok(
            {
                "items": [
                    {
                        "id": source.id,
                        "code": source.code,
                        "name": source.name,
                        "enabled": bool(source.enabled),
                        "allowed_domains": source.allowed_domains or [],
                        **adapter_meta(source),
                    }
                    for source in sources
                ]
            }
        )

    @bp.get("/collection/tasks")
    @permission_required("menu.collection.records", "menu.collection", mode="any")
    def list_collection_tasks():
        from sqlalchemy import func as sa_func

        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
        status = (request.args.get("status") or "all").strip()
        query_text = (request.args.get("q") or "").strip()
        pattern = f"%{query_text}%" if query_text else None

        job_id = request.args.get("job_id", type=int)

        filters = []
        if status != "all":
            filters.append(CollectionTask.status == status)
        if job_id:
            filters.append(CollectionTask.job_id == job_id)
        if pattern:
            filters.append(CollectionTask.url.ilike(pattern))

        count_stmt = select(sa_func.count(CollectionTask.id))
        stmt = select(CollectionTask).order_by(CollectionTask.id.desc())
        for clause in filters:
            count_stmt = count_stmt.where(clause)
            stmt = stmt.where(clause)
        total = db.session.scalar(count_stmt) or 0

        tasks = db.session.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
        items = []
        for task in tasks:
            source = db.session.get(CollectionSource, task.source_id)
            creator = db.session.get(User, task.created_by) if task.created_by else None
            result = db.session.scalar(
                select(CollectionResult).where(CollectionResult.task_id == task.id).order_by(CollectionResult.id.desc())
            )
            items.append(serialize_task_row(task, source=source, creator=creator, result=result))
        summary_rows = db.session.execute(
            select(CollectionTask.status, sa_func.count(CollectionTask.id)).group_by(CollectionTask.status)
        ).all()
        summary = {row[0]: row[1] for row in summary_rows}
        return ok({"items": items, "total": total, "page": page, "page_size": page_size, "summary": summary})

    @bp.get("/collection/jobs")
    @permission_required("menu.collection.records", "menu.collection", mode="any")
    def list_collection_jobs():
        from sqlalchemy import func as sa_func

        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
        status = (request.args.get("status") or "all").strip()

        stmt = select(Job).where(Job.job_type == "collection").order_by(Job.id.desc())
        count_stmt = select(sa_func.count(Job.id)).where(Job.job_type == "collection")
        if status != "all":
            stmt = stmt.where(Job.status == status)
            count_stmt = count_stmt.where(Job.status == status)
        total = db.session.scalar(count_stmt) or 0
        jobs = db.session.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
        items = []
        for job in jobs:
            creator = db.session.get(User, job.created_by) if job.created_by else None
            payload = job.payload if isinstance(job.payload, dict) else {}
            source = None
            if payload.get("source_id"):
                source = db.session.get(CollectionSource, int(payload["source_id"]))
            items.append(serialize_job_row(job, creator=creator, source=source))
        return ok({"items": items, "total": total, "page": page, "page_size": page_size})

    @bp.get("/collection/jobs/<int:job_id>")
    @permission_required("menu.collection.records", "menu.collection", mode="any")
    def get_collection_job(job_id: int):
        job = db.session.get(Job, job_id)
        if job is None or job.job_type != "collection":
            return fail("爬虫 Job 不存在", 40400, 404)
        creator = db.session.get(User, job.created_by) if job.created_by else None
        payload = job.payload if isinstance(job.payload, dict) else {}
        source = db.session.get(CollectionSource, int(payload["source_id"])) if payload.get("source_id") else None
        row = serialize_job_row(job, creator=creator, source=source)
        tasks = db.session.scalars(
            select(CollectionTask).where(CollectionTask.job_id == job_id).order_by(CollectionTask.id)
        ).all()
        task_rows = []
        for task in tasks:
            task_source = db.session.get(CollectionSource, task.source_id)
            task_creator = db.session.get(User, task.created_by) if task.created_by else None
            result = db.session.scalar(
                select(CollectionResult).where(CollectionResult.task_id == task.id).order_by(CollectionResult.id.desc())
            )
            task_rows.append(serialize_task_row(task, source=task_source, creator=task_creator, result=result))
        row["tasks"] = task_rows
        return ok(row)

    @bp.post("/collection/jobs/demo")
    @permission_required("menu.collection")
    def create_demo_collection_job():
        user_id = getattr(g, "current_user_id", None)
        try:
            job, tasks, errors = run_demo_crawler_job(user_id=user_id)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        except Exception:
            db.session.rollback()
            return fail("演示 Job 执行失败", 50000, 500)
        creator = db.session.get(User, user_id) if user_id else None
        payload = job.payload if isinstance(job.payload, dict) else {}
        source = db.session.get(CollectionSource, int(payload["source_id"])) if payload.get("source_id") else None
        return ok(
            {
                "job": serialize_job_row(job, creator=creator, source=source),
                "tasks_created": len(tasks),
                "errors": errors,
                "message": "演示 Job 已完成同步执行，可在 Job 列表查看 progress 3/3",
            }
        )

    @bp.post("/collection/jobs")
    @permission_required("menu.collection")
    def create_collection_job():
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name") or "").strip()
        source_id = payload.get("source_id")
        if source_id is None:
            return fail("请选择爬虫来源", 42201, 422)
        user_id = getattr(g, "current_user_id", None)
        try:
            job, tasks, errors = create_collection_crawler_job(
                name=name,
                source_id=int(source_id),
                user_id=user_id,
            )
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        except Exception:
            db.session.rollback()
            return fail("创建爬虫 Job 失败", 50000, 500)
        creator = db.session.get(User, user_id) if user_id else None
        source = db.session.get(CollectionSource, int(source_id))
        if not tasks and errors:
            return fail(errors[0]["message"], 42201, 422)
        return ok(
            {
                "job": serialize_job_row(job, creator=creator, source=source),
                "errors": errors,
                "created": len(tasks),
                "failed": len(errors),
            }
        )

    @bp.post("/collection/tasks")
    @permission_required("menu.collection")
    def create_collection_tasks():
        return create_collection_job()

    @bp.get("/collection/tasks/<int:task_id>")
    @permission_required("menu.collection.records", "menu.collection", mode="any")
    def get_collection_task(task_id: int):
        task = db.session.get(CollectionTask, task_id)
        if task is None:
            return fail("采集任务不存在", 40400, 404)
        data = serialize_task_detail(task)
        normalized = data.get("normalized_data") or {}
        data["similar_products"] = find_similar_products(normalized.get("title"))
        return ok(data)

    @bp.post("/collection/tasks/<int:task_id>/retry")
    @permission_required("menu.collection")
    def retry_collection_task(task_id: int):
        task = db.session.get(CollectionTask, task_id)
        if task is None:
            return fail("采集任务不存在", 40400, 404)
        if task.status not in ("failed", "cancelled"):
            return fail("当前状态不可重试", 40900, 409)
        task.status = "queued"
        task.error = None
        try:
            run_collection_task(task)
            if task.job_id:
                refresh_collection_job(task.job_id)
            db.session.commit()
        except ValueError as exc:
            if task.job_id:
                refresh_collection_job(task.job_id)
            db.session.commit()
            return fail(str(exc), 42201, 422)
        except Exception:
            db.session.rollback()
            return fail("重试爬取失败", 50000, 500)
        return ok(serialize_task_detail(task))

    @bp.post("/collection/results/<int:result_id>/confirm")
    @permission_required("menu.collection")
    def confirm_collection_result_route(result_id: int):
        result = db.session.get(CollectionResult, result_id)
        if result is None:
            return fail("采集结果不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        fields = payload.get("fields") or {}
        if not isinstance(fields, dict):
            return fail("字段格式无效", 42201, 422)
        normalized = result.normalized_data if isinstance(result.normalized_data, dict) else {}
        for key in ("title", "brand", "description", "article_no", "specification", "currency", "source_url"):
            if key not in fields and normalized.get(key) is not None:
                fields[key] = normalized[key]
        submit_review = bool(payload.get("submit_review"))
        user_id = getattr(g, "current_user_id", None)
        try:
            product = confirm_collection_result(result, fields, user_id=user_id, submit_review=submit_review)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc), 42201, 422)
        except Exception:
            db.session.rollback()
            return fail("生成商品失败", 50000, 500)
        return ok(
            {
                "product_id": product.id,
                "product_no": product.product_no,
                "title": product.title,
                "review_status": product.review_status,
                "result_id": result.id,
            }
        )


def _register_orders(bp: Blueprint) -> None:
    from sqlalchemy import func, or_, select

    from app.common.auth import permission_required
    from app.extensions import db
    from app.models.entities import (
        Order,
        OrderItem,
        OrderRefund,
        OrderShipment,
        Platform,
        PlatformAccount,
        Product,
        ProductImage,
        ProductSku,
    )

    def _order_view_filter(view: str):
        if view == "unpaid":
            return [Order.payment_status == "unpaid"]
        if view == "pending_shipment":
            return [
                Order.payment_status == "paid",
                Order.fulfillment_status.in_(("unfulfilled", "pending_shipment")),
            ]
        if view == "shipped":
            return [Order.fulfillment_status == "shipped"]
        if view == "completed":
            return [Order.fulfillment_status == "completed"]
        if view == "aftersales":
            return [Order.aftersale_status != "none"]
        if view == "conflicts":
            return [Order.fulfillment_status == "inventory_conflict"]
        if view == "cancelled":
            return [Order.payment_status == "cancelled"]
        return []

    def _order_line_cover_map(items: list[OrderItem]) -> dict[str, str]:
        """平台订单行缺图时，按 SKU 关联本地商品主图（鉴权接口相对路径）。"""
        sku_codes = set()
        for item in items:
            snap = item.snapshot if isinstance(item.snapshot, dict) else {}
            cover = snap.get("cover") or snap.get("image_url") or snap.get("image")
            if isinstance(cover, str) and cover.strip():
                continue
            code = str(snap.get("sku_code") or "").strip()
            if code:
                sku_codes.add(code)
        if not sku_codes:
            return {}
        product_by_sku = dict(
            db.session.execute(
                select(ProductSku.sku_code, ProductSku.product_id).where(ProductSku.sku_code.in_(sku_codes))
            ).all()
        )
        if not product_by_sku:
            return {}
        product_ids = set(product_by_sku.values())
        image_products = set(
            db.session.scalars(
                select(ProductImage.product_id).where(ProductImage.product_id.in_(product_ids)).distinct()
            ).all()
        )
        return {
            sku_code: f"/api/v1/products/{product_id}/image"
            for sku_code, product_id in product_by_sku.items()
            if product_id in image_products
        }

    def _serialize_order_row(
        order: Order,
        platform_name: str,
        shop_name: str,
        items: list[OrderItem],
        cover_by_sku: dict[str, str] | None = None,
        platform_code: str | None = None,
    ) -> dict:
        lines = []
        sku_codes: set[str] = set()
        buyer_remark = ""
        shipping_address = ""
        for item in items:
            snap = item.snapshot if isinstance(item.snapshot, dict) else {}
            title = snap.get("title") or snap.get("product_title") or snap.get("sku_code") or "商品行"
            sku_code = str(snap.get("sku_code") or snap.get("product_id") or "").strip()
            if sku_code:
                sku_codes.add(sku_code)
            remark = str(snap.get("order_remark") or "").strip()
            if remark and not buyer_remark:
                buyer_remark = remark
            address = str(snap.get("shipping_address") or "").strip()
            if address and not shipping_address:
                shipping_address = address
            cover = snap.get("cover") or snap.get("image_url") or snap.get("image")
            if not (isinstance(cover, str) and cover.strip()):
                cover = (cover_by_sku or {}).get(str(snap.get("sku_code") or "").strip())
            lines.append(
                {
                    "title": title,
                    "sku_code": sku_code or None,
                    "cover": cover if isinstance(cover, str) and cover.strip() else None,
                    "quantity": item.quantity,
                    "unit_price": str(item.unit_price),
                    "currency": item.currency,
                }
            )
        preview = lines[0]["title"] if lines else "—"
        if len(lines) > 1:
            preview = f"{preview} 等 {len(lines)} 件"
        item_count = sum(line["quantity"] for line in lines) if lines else 0
        return {
            "id": order.id,
            "order_no": order.order_no,
            "external_order_id": order.external_order_id,
            "platform": platform_name,
            "platform_code": platform_code or "",
            "shop": shop_name,
            "account_id": order.account_id,
            "buyer_name_masked": order.buyer_name_masked,
            "buyer_contact_masked": order.buyer_contact_masked,
            "buyer_remark": buyer_remark or None,
            "shipping_address": shipping_address or None,
            "payment_status": order.payment_status,
            "fulfillment_status": order.fulfillment_status,
            "aftersale_status": order.aftersale_status,
            "amount": str(order.amount),
            "currency": order.currency,
            "paid_at": order.paid_at.isoformat() if order.paid_at else None,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "updated_at": order.updated_at.isoformat() if order.updated_at else None,
            "item_count": item_count or len(items),
            "sku_count": len(sku_codes) if sku_codes else len(lines),
            "preview": preview,
            "lines": lines,
        }

    @bp.get("/orders")
    @permission_required("menu.orders")
    def list_orders():
        from flask import request

        try:
            page = max(1, int(request.args.get("page", "1")))
        except ValueError:
            return fail("页码无效", 42201, 422)
        from datetime import datetime, timedelta

        page = min(page, 100000)
        view = (request.args.get("view") or "all").strip()
        if view not in {"all", "unpaid", "pending_shipment", "shipped", "completed", "aftersales", "conflicts", "cancelled"}:
            return fail("订单视图无效", 42201, 422)
        try:
            page_size = int(request.args.get("page_size", "20"))
        except ValueError:
            return fail("分页大小无效", 42201, 422)
        if page_size not in {10, 20, 50}:
            page_size = 20
        platform_id = request.args.get("platform_id", type=int)
        platform_code = (request.args.get("platform_code") or "").strip().lower()
        if platform_code and platform_code not in {"fen95", "ebay", "wechat_mp"}:
            return fail("平台筛选无效", 42201, 422)
        keyword = (request.args.get("order_no") or request.args.get("q") or "").strip()[:100]
        order_status = (request.args.get("order_status") or "").strip()
        buyer_remark = (request.args.get("buyer_remark") or "all").strip()
        if buyer_remark not in {"all", "has", "none"}:
            return fail("买家备注筛选无效", 42201, 422)
        created_from = (request.args.get("created_from") or "").strip()[:10]
        created_to = (request.args.get("created_to") or "").strip()[:10]

        conditions = list(_order_view_filter(view))
        if platform_id is not None:
            conditions.append(Platform.id == platform_id)
        if platform_code:
            conditions.append(Platform.code == platform_code)
        if keyword:
            pattern = f"%{keyword}%"
            sku_order_ids = select(OrderItem.order_id).where(
                func.cast(OrderItem.snapshot, db.String).like(pattern)
            )
            conditions.append(
                or_(
                    Order.order_no.like(pattern),
                    Order.external_order_id.like(pattern),
                    Order.buyer_name_masked.like(pattern),
                    Order.buyer_contact_masked.like(pattern),
                    Order.id.in_(sku_order_ids),
                )
            )
        if buyer_remark == "has":
            remark_orders = select(OrderItem.order_id).where(
                func.coalesce(
                    func.nullif(func.trim(func.json_unquote(func.json_extract(OrderItem.snapshot, "$.order_remark"))), ""),
                    "",
                )
                != ""
            )
            conditions.append(Order.id.in_(remark_orders))
        elif buyer_remark == "none":
            remark_orders = select(OrderItem.order_id).where(
                func.coalesce(
                    func.nullif(func.trim(func.json_unquote(func.json_extract(OrderItem.snapshot, "$.order_remark"))), ""),
                    "",
                )
                != ""
            )
            conditions.append(~Order.id.in_(remark_orders))
        if order_status:
            kind, _, value = order_status.partition(":")
            if kind == "payment" and value:
                conditions.append(Order.payment_status == value)
            elif kind == "fulfillment" and value:
                conditions.append(Order.fulfillment_status == value)
            elif kind == "aftersale" and value == "active":
                conditions.append(Order.aftersale_status != "none")
            else:
                return fail("订单状态无效", 42201, 422)
        if created_from:
            try:
                start_at = datetime.strptime(created_from, "%Y-%m-%d")
            except ValueError:
                return fail("开始日期无效", 42201, 422)
            conditions.append(Order.created_at >= start_at)
        if created_to:
            try:
                end_at = datetime.strptime(created_to, "%Y-%m-%d") + timedelta(days=1)
            except ValueError:
                return fail("结束日期无效", 42201, 422)
            conditions.append(Order.created_at < end_at)

        join_clause = (
            select(Order, Platform.name, PlatformAccount.shop_name, Platform.code)
            .join(PlatformAccount, PlatformAccount.id == Order.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
        )
        join_from = Order.__table__.join(PlatformAccount).join(Platform)
        total = db.session.scalar(select(func.count(Order.id)).select_from(join_from).where(*conditions)) or 0
        amount_total = db.session.scalar(
            select(func.coalesce(func.sum(Order.amount), 0)).select_from(join_from).where(*conditions)
        ) or 0
        rows = db.session.execute(
            join_clause.where(*conditions)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()
        order_ids = [order.id for order, _, _, _ in rows]
        items_by_order: dict[int, list[OrderItem]] = {}
        if order_ids:
            for item in db.session.scalars(select(OrderItem).where(OrderItem.order_id.in_(order_ids)).order_by(OrderItem.id)):
                items_by_order.setdefault(item.order_id, []).append(item)
        cover_by_sku = _order_line_cover_map([item for order_items in items_by_order.values() for item in order_items])

        base = select(func.count(Order.id))
        summary = {
            "total": db.session.scalar(base) or 0,
            "unpaid": db.session.scalar(base.where(Order.payment_status == "unpaid")) or 0,
            "pending_shipment": db.session.scalar(
                base.where(
                    Order.payment_status == "paid",
                    Order.fulfillment_status.in_(("unfulfilled", "pending_shipment")),
                )
            )
            or 0,
            "shipped": db.session.scalar(base.where(Order.fulfillment_status == "shipped")) or 0,
            "completed": db.session.scalar(base.where(Order.fulfillment_status == "completed")) or 0,
            "aftersales": db.session.scalar(base.where(Order.aftersale_status != "none")) or 0,
            "conflicts": db.session.scalar(base.where(Order.fulfillment_status == "inventory_conflict")) or 0,
            "cancelled": db.session.scalar(base.where(Order.payment_status == "cancelled")) or 0,
        }
        platform_filters = [
            {"id": platform.id, "name": platform.name}
            for platform in db.session.scalars(select(Platform).order_by(Platform.name)).all()
        ]
        # 顶部平台卡片：按平台汇总订单数与金额（多币种分开累计），口径与 tabs 计数一致（全量）
        platform_stats: dict[str, dict] = {}
        for code, name, currency, count, amount in db.session.execute(
            select(
                Platform.code,
                Platform.name,
                func.coalesce(Order.currency, "CNY"),
                func.count(Order.id),
                func.coalesce(func.sum(Order.amount), 0),
            )
            .select_from(join_from)
            .group_by(Platform.id, Platform.code, Platform.name, func.coalesce(Order.currency, "CNY"))
        ).all():
            entry = platform_stats.setdefault(code, {"code": code, "name": name, "total": 0, "amounts": {}})
            entry["total"] += int(count or 0)
            entry["amounts"][currency] = float(entry["amounts"].get(currency, 0)) + float(amount or 0)
        platform_order = {"ebay": 0, "fen95": 1, "wechat_mp": 2, "hongbulin": 3}
        platform_summary = [
            {
                "code": entry["code"],
                "name": entry["name"],
                "total": entry["total"],
                "amounts": [
                    {"currency": currency, "total": f"{total:.2f}"}
                    for currency, total in sorted(entry["amounts"].items())
                ],
            }
            for entry in sorted(
                platform_stats.values(),
                key=lambda item: (platform_order.get(item["code"], 9), item["name"]),
            )
        ]
        return ok(
            {
                "items": [
                    _serialize_order_row(
                        order,
                        platform_name,
                        shop_name,
                        items_by_order.get(order.id, []),
                        cover_by_sku=cover_by_sku,
                        platform_code=platform_code,
                    )
                    for order, platform_name, shop_name, platform_code in rows
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
                "amount_total": str(amount_total),
                "summary": summary,
                "platform_summary": platform_summary,
                "filters": {"platforms": platform_filters},
            }
        )

    @bp.post("/orders/sync")
    @permission_required("menu.orders")
    def orders_sync():
        """同步平台订单：优先投递 Celery，队列不可用时同步执行。"""
        from flask import request

        from app.services.order_sync import (
            create_order_sync_job,
            get_ebay_account,
            get_fen95_account,
            get_platform_account,
            get_wechat_mp_account,
            sync_account_orders,
        )

        body = request.get_json(silent=True) or {}
        raw_account = body.get("account_id")
        platform_code = str(body.get("platform_code") or "wechat_mp").strip()
        try:
            account_id = int(raw_account) if raw_account not in (None, "") else None
        except (TypeError, ValueError):
            return fail("account_id 无效", 42201, 422)
        since = str(body.get("since") or "").strip() or None
        if account_id:
            account = get_platform_account(platform_code, account_id)
        elif platform_code == "fen95":
            account = get_fen95_account()
        elif platform_code == "ebay":
            account = get_ebay_account()
        else:
            account = get_wechat_mp_account(account_id)
        if account is None:
            return fail(f"未找到已启用的 {platform_code} 店铺，请先绑定凭据", 40901, 409)
        job = create_order_sync_job(account, since=since, trigger="manual")
        celery_task_by_platform = {
            "fen95": "app.tasks.sync_fen95_orders",
            "ebay": "app.tasks.sync_ebay_orders",
            "wechat_mp": "app.tasks.sync_miniprogram_orders",
        }
        celery_task = celery_task_by_platform.get(platform_code, "app.tasks.sync_miniprogram_orders")
        try:
            from app.celery_app import celery

            async_result = celery.send_task(celery_task, args=[job.id, account.id, since])
            return ok(
                {"job_id": job.id, "task_id": getattr(async_result, "id", None), "mode": "async", "platform": platform_code},
                message="已提交订单同步任务",
                status=202,
            )
        except Exception:  # noqa: BLE001 - broker 不可用时降级为同步执行
            try:
                stats = sync_account_orders(account, since=since, job=job)
            except Exception as exc:  # noqa: BLE001
                return fail(f"订单同步失败：{exc}", 50202, 502)
            return ok({"job_id": job.id, "mode": "inline", "stats": stats, "platform": platform_code})

    @bp.get("/orders/<int:order_id>")
    @permission_required("menu.orders")
    def order_detail(order_id: int):
        row = db.session.execute(
            select(Order, Platform.name, PlatformAccount.shop_name, Platform.code)
            .join(PlatformAccount, PlatformAccount.id == Order.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Order.id == order_id)
        ).first()
        if row is None:
            return fail("订单不存在", 40400, 404)
        order, platform_name, shop_name, platform_code = row
        items = list(db.session.scalars(select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)).all())
        cover_by_sku = _order_line_cover_map(items)
        line_rows = []
        for item in items:
            snap = item.snapshot if isinstance(item.snapshot, dict) else {}
            product_title = None
            if item.sku_id:
                product_row = db.session.execute(
                    select(Product.title, ProductSku.sku_code)
                    .join(ProductSku, ProductSku.product_id == Product.id)
                    .where(ProductSku.id == item.sku_id)
                ).first()
                if product_row:
                    product_title = product_row[0]
            cover = snap.get("cover") or snap.get("image_url") or snap.get("image")
            if not (isinstance(cover, str) and cover.strip()):
                cover = cover_by_sku.get(str(snap.get("sku_code") or "").strip())
            line_rows.append(
                {
                    "id": item.id,
                    "external_line_id": item.external_line_id,
                    "sku_id": item.sku_id,
                    "title": product_title or snap.get("title") or snap.get("product_title") or snap.get("sku_code"),
                    "cover": cover if isinstance(cover, str) and cover.strip() else None,
                    "quantity": item.quantity,
                    "unit_price": str(item.unit_price),
                    "currency": item.currency,
                    "snapshot": snap,
                }
            )
        shipments = [
            {
                "id": row.id,
                "carrier": row.carrier,
                "tracking_no": row.tracking_no,
                "external_reference": row.external_reference,
                "status": row.status,
                "shipped_at": row.shipped_at.isoformat() if row.shipped_at else None,
            }
            for row in db.session.scalars(select(OrderShipment).where(OrderShipment.order_id == order_id).order_by(OrderShipment.id)).all()
        ]
        refunds = [
            {
                "id": row.id,
                "amount": str(row.amount),
                "currency": row.currency,
                "status": row.status,
                "reason": row.reason,
            }
            for row in db.session.scalars(select(OrderRefund).where(OrderRefund.order_id == order_id).order_by(OrderRefund.id)).all()
        ]
        payload = _serialize_order_row(
            order, platform_name, shop_name, items, cover_by_sku=cover_by_sku, platform_code=platform_code
        )
        payload["items"] = line_rows
        payload["shipments"] = shipments
        payload["refunds"] = refunds
        from app.models.entities import BusinessEvent
        from app.services.tracing import serialize_event

        events = db.session.scalars(
            select(BusinessEvent)
            .where(BusinessEvent.entity_type == "order", BusinessEvent.entity_id == order_id)
            .order_by(BusinessEvent.id.desc())
            .limit(20)
        ).all()
        payload["events"] = [serialize_event(event) for event in events]
        return ok(payload)

    @bp.post("/orders/<int:order_id>/ship")
    @permission_required("order.ship")
    def ship_order(order_id: int):
        from flask import g, request

        from app.adapters import get_adapter
        from app.common.time import utcnow
        from app.models.entities import OrderItem, Platform, PlatformAccount, PlatformProduct
        from app.services.inventory import InventoryError, clear_pending_stock_push, push_pending_stock, ship_order_stock
        from app.services.tracing import record_event

        order = db.session.get(Order, order_id)
        if order is None:
            return fail("订单不存在", 40400, 404)
        if order.payment_status != "paid":
            return fail("订单未付款，不能发货", 42201, 422)
        if order.fulfillment_status not in {"unfulfilled", "pending_shipment", "inventory_conflict"}:
            return fail("订单当前状态不能发货", 42201, 422)
        body = request.get_json(silent=True) or {}
        carrier = str(body.get("carrier") or "").strip()[:64]
        tracking_no = str(body.get("tracking_no") or "").strip()[:128]
        platform_code = (
            db.session.scalar(
                select(Platform.code)
                .join(PlatformAccount, PlatformAccount.platform_id == Platform.id)
                .where(PlatformAccount.id == order.account_id)
            )
            or ""
        )
        is_fen95 = platform_code == "fen95"
        is_ebay = platform_code == "ebay"
        if is_fen95:
            carrier = carrier or "顺丰速运"
        if not carrier or not tracking_no:
            return fail("请填写承运商与运单号", 42201, 422)

        fen95_goods_sns: list[str] = []
        ebay_line_ids: list[str] = []
        account = None
        if is_fen95:
            account = db.session.get(PlatformAccount, order.account_id)
            if account is None:
                return fail("订单所属店铺不存在，无法发货到 95分平台", 42201, 422)
            items = db.session.scalars(
                select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)
            ).all()
            for item in items:
                snap = item.snapshot if isinstance(item.snapshot, dict) else {}
                goods_sn = str(snap.get("sku_code") or snap.get("product_id") or "").strip()
                if not goods_sn and item.sku_id:
                    goods_sn = str(
                        db.session.scalar(
                            select(PlatformProduct.external_listing_id)
                            .where(
                                PlatformProduct.account_id == order.account_id,
                                PlatformProduct.sku_id == item.sku_id,
                            )
                            .order_by(PlatformProduct.id)
                        )
                        or ""
                    ).strip()
                if goods_sn and goods_sn not in fen95_goods_sns:
                    fen95_goods_sns.append(goods_sn)
            if not fen95_goods_sns:
                return fail("订单缺少 95分商品编码 goods_sn，无法发货到平台", 42201, 422)
        if is_ebay:
            account = db.session.get(PlatformAccount, order.account_id)
            if account is None:
                return fail("订单所属 eBay 店铺不存在", 42201, 422)
            items = db.session.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
            for item in items:
                snap = item.snapshot if isinstance(item.snapshot, dict) else {}
                line_id = str(snap.get("product_id") or "").strip()
                if not line_id:
                    return fail("订单缺少 eBay 商品行 ID，请先同步订单", 42201, 422)
                ebay_line_ids.append(line_id)

        try:
            ship_order_stock(order, operator_id=getattr(g, "current_user_id", None))
        except InventoryError as exc:
            clear_pending_stock_push()
            db.session.rollback()
            conflict = db.session.get(Order, order_id)
            if conflict is not None and conflict.fulfillment_status in {"unfulfilled", "pending_shipment", "inventory_conflict"}:
                conflict.fulfillment_status = "inventory_conflict"
                db.session.commit()
            return fail(exc.message, 42201, 422)

        # 95分订单先调用平台 saveExpressNumber；失败则回滚本地库存与订单状态
        fen95_remote_rows: list[dict] = []
        ebay_remote: dict = {}
        if is_fen95:
            address = body.get("address") if isinstance(body.get("address"), dict) else None
            adapter = get_adapter("fen95")
            for goods_sn in fen95_goods_sns:
                result = adapter.ship_order(
                    account,
                    {
                        "goods_sn": goods_sn,
                        "carrier": carrier,
                        "tracking_no": tracking_no,
                        "express_type": 1,
                        "address": address,
                    },
                )
                if not result.get("success"):
                    clear_pending_stock_push()
                    db.session.rollback()
                    message = str(result.get("message") or "未知错误")
                    return fail(f"95分发货失败：{message}", 50202, 502)
                fen95_remote_rows.append({"goods_sn": goods_sn, "data": result.get("data")})
        if is_ebay:
            result = get_adapter("ebay").ship_order(account, {
                "order_id": order.external_order_id,
                "line_item_ids": ebay_line_ids,
                "carrier": carrier,
                "tracking_no": tracking_no,
            })
            if not result.get("success"):
                clear_pending_stock_push()
                db.session.rollback()
                return fail(f"eBay 发货失败：{result.get('message') or '未知错误'}", 50202, 502)
            ebay_remote = result.get("data") or {}

        shipment = OrderShipment(
            order_id=order.id,
            external_reference=str(ebay_remote.get("fulfillment_id") or "") or None,
            carrier=carrier,
            tracking_no=tracking_no,
            status="shipped",
            shipped_at=utcnow(),
            payload=(
                {"platform_code": "fen95", "goods_sns": fen95_goods_sns, "remote": fen95_remote_rows}
                if is_fen95
                else {"platform_code": "ebay", "line_item_ids": ebay_line_ids, "remote": ebay_remote} if is_ebay else None
            ),
        )
        db.session.add(shipment)
        order.fulfillment_status = "shipped"
        event_message = f"{('95分' if is_fen95 else 'eBay')}发货到平台：{carrier} {tracking_no}" if is_fen95 or is_ebay else f"订单发货：{carrier} {tracking_no}"
        event_detail: dict = {"carrier": carrier, "tracking_no": tracking_no, "fulfillment_status": "shipped"}
        if is_fen95:
            event_detail.update({"platform_code": "fen95", "goods_sns": fen95_goods_sns, "remote_submitted": True})
        if is_ebay:
            event_detail.update({"platform_code": "ebay", "line_item_ids": ebay_line_ids, "remote_submitted": True, **ebay_remote})
        record_event(
            "order",
            order.id,
            "order.shipped",
            entity_no=order.order_no,
            message=event_message,
            detail=event_detail,
        )
        db.session.commit()
        push_pending_stock()
        return ok(
            {
                "order_id": order.id,
                "platform_code": platform_code,
                "remote_submitted": is_fen95 or is_ebay,
                "fulfillment_status": order.fulfillment_status,
                "shipment": {
                    "id": shipment.id,
                    "carrier": shipment.carrier,
                    "tracking_no": shipment.tracking_no,
                    "status": shipment.status,
                    "shipped_at": shipment.shipped_at.isoformat() if shipment.shipped_at else None,
                },
            }
        )

    @bp.post("/orders/<int:order_id>/lock")
    @permission_required("order.ship")
    def lock_order_stock(order_id: int):
        from flask import g

        from app.services.inventory import clear_pending_stock_push, push_pending_stock, reconcile_order_stock

        order = db.session.scalar(select(Order).where(Order.id == order_id).with_for_update())
        if order is None:
            return fail("订单不存在", 40400, 404)
        if order.payment_status != "paid":
            return fail("未付款订单不锁定库存", 42201, 422)
        if order.fulfillment_status in {"shipped", "completed", "cancelled"}:
            return fail("订单当前状态不能锁定库存", 42201, 422)
        try:
            reason = reconcile_order_stock(order, operator_id=getattr(g, "current_user_id", None))
            db.session.commit()
        except Exception:
            clear_pending_stock_push()
            db.session.rollback()
            return fail("锁定库存失败", 50000, 500)
        push_pending_stock()
        locked = order.fulfillment_status != "inventory_conflict"
        return ok(
            {
                "order_id": order.id,
                "fulfillment_status": order.fulfillment_status,
                "locked": locked,
            },
            message="已锁定库存" if locked else (reason or "可售库存不足"),
        )

    @bp.post("/orders/<int:order_id>/refund")
    @permission_required("order.refund")
    def refund_order(order_id: int):
        from decimal import Decimal, InvalidOperation

        from flask import request

        from app.services.tracing import record_event

        order = db.session.get(Order, order_id)
        if order is None:
            return fail("订单不存在", 40400, 404)
        if order.payment_status != "paid":
            return fail("订单未付款，不能发起售后", 42201, 422)
        if order.aftersale_status not in {"none", "closed", "rejected"}:
            return fail("订单已有处理中的售后", 42201, 422)
        body = request.get_json(silent=True) or {}
        raw_amount = body.get("amount")
        try:
            amount = Decimal(str(raw_amount)) if raw_amount not in (None, "") else Decimal(order.amount)
        except (InvalidOperation, TypeError):
            return fail("售后金额无效", 42201, 422)
        if amount <= 0 or amount > Decimal(order.amount):
            return fail("售后金额需大于 0 且不超过订单金额", 42201, 422)
        reason = str(body.get("reason") or "").strip()[:500] or None
        refund = OrderRefund(
            order_id=order.id,
            amount=amount,
            currency=order.currency,
            status="requested",
            reason=reason,
        )
        db.session.add(refund)
        order.aftersale_status = "refunding"
        record_event(
            "order",
            order.id,
            "order.refund_requested",
            entity_no=order.order_no,
            message=f"售后申请：{amount} {order.currency}",
            detail={"amount": str(amount), "currency": order.currency, "reason": reason},
        )
        db.session.commit()
        return ok(
            {
                "order_id": order.id,
                "aftersale_status": order.aftersale_status,
                "refund": {
                    "id": refund.id,
                    "amount": str(refund.amount),
                    "currency": refund.currency,
                    "status": refund.status,
                    "reason": refund.reason,
                },
            }
        )


def _register_dashboard(bp: Blueprint) -> None:
    """工作台数据概览：经营指标、近 N 天趋势与最近业务动态。"""
    from datetime import datetime, timedelta
    from decimal import Decimal

    from flask import request
    from sqlalchemy import case, func, or_, select

    from app.common.time import utcnow
    from app.extensions import db
    from app.models.entities import BusinessEvent, Job, Order, Platform, PlatformAccount, PlatformProduct, Product
    from app.services.tracing import serialize_event

    def _day_start(offset_days: int = 0) -> datetime:
        now = utcnow()
        return datetime(now.year, now.month, now.day) - timedelta(days=offset_days)

    def _money(value) -> str:
        return f"{Decimal(value or 0):.2f}"

    def _daily_series(days: int) -> list[dict]:
        start = _day_start(days - 1)
        order_day = func.date(Order.created_at)
        sales_day = func.date(Order.paid_at)
        event_day = func.date(BusinessEvent.created_at)
        order_rows = {
            str(day): count
            for day, count in db.session.execute(
                select(order_day, func.count(Order.id))
                .where(Order.created_at >= start)
                .group_by(order_day)
            ).all()
        }
        sales_rows: dict[str, dict[str, str]] = {}
        for day, currency, amount in db.session.execute(
            select(sales_day, Order.currency, func.sum(Order.amount))
            .where(Order.payment_status == "paid", Order.paid_at >= start)
            .group_by(sales_day, Order.currency)
        ):
            sales_rows.setdefault(str(day), {})[currency] = _money(amount)
        event_rows = {
            (str(day), action): count
            for day, action, count in db.session.execute(
                select(event_day, BusinessEvent.action, func.count(BusinessEvent.id))
                .where(
                    BusinessEvent.created_at >= start,
                    BusinessEvent.action.in_(("product.shelf_up", "product.shelf_down", "order.sync")),
                )
                .group_by(event_day, BusinessEvent.action)
            ).all()
        }
        series = []
        for index in range(days):
            day = (start + timedelta(days=index)).strftime("%Y-%m-%d")
            sales = sales_rows.get(day, {})
            series.append(
                {
                    "date": day,
                    "orders": int(order_rows.get(day, 0)),
                    "sales": sales.get("CNY", "0.00"),
                    "sales_by_currency": sales,
                    "shelf_up": int(event_rows.get((day, "product.shelf_up"), 0)),
                    "shelf_down": int(event_rows.get((day, "product.shelf_down"), 0)),
                    "syncs": int(event_rows.get((day, "order.sync"), 0)),
                }
            )
        return series

    @bp.get("/dashboard/summary")
    @permission_required("menu.dashboard")
    def dashboard_summary():
        today = _day_start()
        order_count = select(func.count(Order.id))
        created_today = Order.created_at >= today
        paid_today = (Order.payment_status == "paid") & (Order.paid_at >= today)
        pending_shipment = (Order.payment_status == "paid") & Order.fulfillment_status.in_(
            ("unfulfilled", "pending_shipment")
        )
        sales_today = {
            currency: _money(amount)
            for currency, amount in db.session.execute(
                select(Order.currency, func.sum(Order.amount))
                .where(paid_today)
                .group_by(Order.currency)
                .order_by(Order.currency)
            )
        }
        channels = {}
        for code, name, currency, created, paid, amount, pending in db.session.execute(
            select(
                Platform.code,
                Platform.name,
                Order.currency,
                func.sum(case((created_today, 1), else_=0)),
                func.sum(case((paid_today, 1), else_=0)),
                func.sum(case((paid_today, Order.amount), else_=0)),
                func.sum(case((pending_shipment, 1), else_=0)),
            )
            .join_from(Order, PlatformAccount, PlatformAccount.id == Order.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(or_(created_today, paid_today, pending_shipment))
            .group_by(Platform.code, Platform.name, Order.currency)
            .order_by(Platform.name, Platform.code, Order.currency)
        ):
            channel = channels.setdefault(code, {
                "code": code, "name": name, "orders_today": 0, "pending_shipment": 0, "sales_by_currency": {},
            })
            channel["orders_today"] += int(created)
            channel["pending_shipment"] += int(pending)
            if paid:
                channel["sales_by_currency"][currency] = _money(amount)
        metrics = {
            "products_total": db.session.scalar(select(func.count(Product.id))) or 0,
            "products_available": db.session.scalar(
                select(func.count(Product.id)).where(Product.lifecycle_status == "available")
            )
            or 0,
            "listings_total": db.session.scalar(select(func.count(PlatformProduct.id))) or 0,
            "orders_total": db.session.scalar(order_count) or 0,
            "orders_today": db.session.scalar(order_count.where(created_today)) or 0,
            "sales_today": sales_today.get("CNY", "0.00"),
            "sales_today_by_currency": sales_today,
            "currency": "CNY",
            "pending_shipment": db.session.scalar(order_count.where(pending_shipment)) or 0,
            "aftersales": db.session.scalar(order_count.where(Order.aftersale_status != "none")) or 0,
            "failed_tasks": db.session.scalar(select(func.count(Job.id)).where(Job.status == "failed")) or 0,
            "running_tasks": db.session.scalar(
                select(func.count(Job.id)).where(Job.status.in_(("queued", "running", "retrying")))
            )
            or 0,
            "shelf_events_today": db.session.scalar(
                select(func.count(BusinessEvent.id)).where(
                    BusinessEvent.created_at >= today,
                    BusinessEvent.action.in_(("product.shelf_up", "product.shelf_down")),
                )
            )
            or 0,
        }
        recent = db.session.scalars(select(BusinessEvent).order_by(BusinessEvent.id.desc()).limit(8)).all()
        return ok(
            {
                "metrics": metrics,
                "channels": list(channels.values()),
                "sparkline": _daily_series(7),
                "recent_events": [serialize_event(event) for event in recent],
                "generated_at": utcnow().isoformat(),
            }
        )

    @bp.get("/dashboard/trends")
    @permission_required("menu.dashboard")
    def dashboard_trends():
        days = request.args.get("days", 14, type=int)
        days = min(max(days or 14, 7), 30)
        return ok({"days": days, "series": _daily_series(days)})


def _register_tasks(bp: Blueprint) -> None:
    """定时任务调度与后台任务失败记录。"""
    from flask import g, request
    from sqlalchemy import func, or_, select

    from app.extensions import db
    from app.models.entities import Job, ScheduledJob, ScheduledJobLog
    from app.services.scheduler import (
        JOB_STATUSES,
        LOG_STATUSES,
        MISFIRE_POLICIES,
        cron_presets,
        job_summary,
        next_fire_or_none,
        normalize_job_payload,
        serialize_job,
        serialize_log,
        task_definitions,
        trigger_job,
    )

    @bp.get("/tasks/failed")
    @permission_required("menu.tasks")
    def list_failed_jobs():
        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
        job_type = (request.args.get("type") or "").strip()[:32]
        failed = Job.status == "failed"
        filters = [failed]
        if job_type:
            filters.append(Job.job_type == job_type)
        total = db.session.scalar(select(func.count(Job.id)).where(*filters)) or 0
        page = min(page, max(1, (total + page_size - 1) // page_size))
        jobs = db.session.scalars(
            select(Job).where(*filters).order_by(Job.id.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        types = db.session.scalars(select(Job.job_type).where(failed).distinct().order_by(Job.job_type)).all()
        items = []
        for job in jobs:
            payload = job.payload if isinstance(job.payload, dict) else {}
            platform = payload.get("platform") if job.job_type == "order_sync" else None
            account_id = payload.get("account_id")
            error = job.error or ""
            is_transient = bool(re.search(
                r"HTTP\s+(?:429|50[234])\b|timed?\s*out|timeout|connection reset|无法连接|连接超时|请求超时",
                error,
                re.IGNORECASE,
            ))
            retry = None
            if (
                platform in ("wechat_mp", "fen95", "ebay")
                and type(account_id) is int and account_id > 0
                and is_transient
            ):
                retry = {"platform_code": platform, "account_id": account_id, "since": str(payload.get("since") or "")}
            items.append({
                "id": job.id,
                "type": job.job_type,
                "platform": platform,
                "error": job.error,
                "failed_at": (job.finished_at or job.updated_at or job.created_at).isoformat(),
                "retry": retry,
            })
        return ok({"items": items, "total": total, "page": page, "page_size": page_size, "types": types})

    @bp.get("/tasks/meta")
    @permission_required("menu.tasks")
    def tasks_meta():
        return ok(
            {
                "tasks": task_definitions(),
                "groups": sorted({item["group"] for item in task_definitions()}),
                "misfire_policies": list(MISFIRE_POLICIES),
                "cron_presets": cron_presets(),
                "summary": job_summary(),
            }
        )

    @bp.get("/tasks/scheduled")
    @permission_required("menu.tasks")
    def list_scheduled_jobs():
        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
        status = (request.args.get("status") or "").strip()
        group = (request.args.get("group") or "").strip()[:32]
        keyword = (request.args.get("q") or "").strip()[:100]

        conditions = []
        if status:
            if status not in JOB_STATUSES:
                return fail("任务状态无效", 42201, 422)
            conditions.append(ScheduledJob.status == status)
        if group:
            conditions.append(ScheduledJob.job_group == group)
        if keyword:
            pattern = f"%{keyword}%"
            conditions.append(
                or_(
                    ScheduledJob.name.like(pattern),
                    ScheduledJob.task_key.like(pattern),
                    ScheduledJob.remark.like(pattern),
                )
            )

        total = db.session.scalar(select(func.count(ScheduledJob.id)).where(*conditions)) or 0
        rows = db.session.scalars(
            select(ScheduledJob)
            .where(*conditions)
            .order_by(ScheduledJob.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()
        return ok(
            {
                "items": [serialize_job(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    @bp.post("/tasks/scheduled")
    @permission_required("task.manage")
    def create_scheduled_job():
        payload = request.get_json(silent=True) or {}
        try:
            fields = normalize_job_payload(payload)
        except ValueError as exc:
            return fail(str(exc), 42201, 422)
        duplicated = db.session.scalar(
            select(ScheduledJob.id).where(ScheduledJob.name == fields["name"])
        )
        if duplicated is not None:
            return fail("任务名称已存在", 40901, 409)
        job = ScheduledJob(**fields, created_by=getattr(g, "current_user_id", None))
        if job.status == "running":
            job.next_run_at = next_fire_or_none(job.cron_expression)
        db.session.add(job)
        db.session.commit()
        return ok(serialize_job(job), message="任务已创建", status=201)

    @bp.put("/tasks/scheduled/<int:job_id>")
    @permission_required("task.manage")
    def update_scheduled_job(job_id: int):
        job = db.session.get(ScheduledJob, job_id)
        if job is None:
            return fail("任务不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        try:
            fields = normalize_job_payload(payload, current=job)
        except ValueError as exc:
            return fail(str(exc), 42201, 422)
        duplicated = db.session.scalar(
            select(ScheduledJob.id).where(
                ScheduledJob.name == fields["name"], ScheduledJob.id != job.id
            )
        )
        if duplicated is not None:
            return fail("任务名称已存在", 40901, 409)
        for key, value in fields.items():
            setattr(job, key, value)
        job.next_run_at = (
            next_fire_or_none(job.cron_expression) if job.status == "running" else None
        )
        db.session.commit()
        return ok(serialize_job(job), message="任务已保存")

    @bp.delete("/tasks/scheduled/<int:job_id>")
    @permission_required("task.manage")
    def delete_scheduled_job(job_id: int):
        job = db.session.get(ScheduledJob, job_id)
        if job is None:
            return fail("任务不存在", 40400, 404)
        db.session.delete(job)
        db.session.commit()
        return ok({"id": job_id}, message="任务已删除")

    @bp.post("/tasks/scheduled/<int:job_id>/status")
    @permission_required("task.manage")
    def change_scheduled_job_status(job_id: int):
        job = db.session.get(ScheduledJob, job_id)
        if job is None:
            return fail("任务不存在", 40400, 404)
        status = str((request.get_json(silent=True) or {}).get("status") or "").strip()
        if status not in JOB_STATUSES:
            return fail("任务状态无效", 42201, 422)
        job.status = status
        job.next_run_at = (
            next_fire_or_none(job.cron_expression) if status == "running" else None
        )
        db.session.commit()
        return ok(
            serialize_job(job), message="已恢复调度" if status == "running" else "已暂停调度"
        )

    @bp.post("/tasks/scheduled/<int:job_id>/run")
    @permission_required("task.manage")
    def run_scheduled_job_now(job_id: int):
        job = db.session.get(ScheduledJob, job_id)
        if job is None:
            return fail("任务不存在", 40400, 404)
        try:
            log = trigger_job(job, trigger_type="manual", sync=True)
        except RuntimeError as exc:
            return fail(str(exc), 40901, 409)
        except Exception as exc:  # noqa: BLE001 - broker 与同步兜底都失败时反馈给前端
            return fail(f"触发失败：{exc}", 50001, 500)
        completed = log.status != "running"
        db.session.refresh(job)
        return ok(
            {"job": serialize_job(job), "log": serialize_log(log)},
            message="执行完成" if completed else "已提交执行",
            status=200 if completed else 202,
        )

    @bp.get("/tasks/logs")
    @permission_required("menu.tasks")
    def list_scheduled_job_logs():
        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
        job_id = request.args.get("job_id", type=int)
        status = (request.args.get("status") or "").strip()
        keyword = (request.args.get("q") or "").strip()[:100]

        conditions = []
        if job_id is not None:
            conditions.append(ScheduledJobLog.scheduled_job_id == job_id)
        if status:
            if status not in LOG_STATUSES:
                return fail("执行状态无效", 42201, 422)
            conditions.append(ScheduledJobLog.status == status)
        if keyword:
            pattern = f"%{keyword}%"
            conditions.append(
                or_(
                    ScheduledJobLog.job_name.like(pattern),
                    ScheduledJobLog.task_key.like(pattern),
                    ScheduledJobLog.message.like(pattern),
                )
            )

        total = (
            db.session.scalar(select(func.count(ScheduledJobLog.id)).where(*conditions)) or 0
        )
        rows = db.session.scalars(
            select(ScheduledJobLog)
            .where(*conditions)
            .order_by(ScheduledJobLog.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()
        return ok(
            {
                "items": [serialize_log(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )


def _guard(permission: str):
    if permission == "*":
        return login_required
    if "|" in permission:
        return permission_required(*permission.split("|"), mode="any")
    return permission_required(permission)


def _register_stubs(bp: Blueprint) -> None:
    for index, (method, rule, permission) in enumerate(STUBS):

        def view(_rule=rule, **_kwargs):
            return fail(f"{_rule} 尚未实现", 50101, 501)

        bp.add_url_rule(
            rule,
            endpoint=f"stub_{index}",
            view_func=_guard(permission)(view),
            methods=[method],
        )


def _fen95_callback_request():
    """读取 95分回调请求：文档要求 application/x-www-form-urlencoded（PHP 风格嵌套键），
    兼容 JSON 请求体；请求头统一小写便于匹配 erp/商家标识。"""
    from flask import request

    from app.services.fen95_webhook import parse_callback_body

    flat: dict = {}
    if request.form:
        flat.update(request.form.to_dict(flat=True))
    json_body = request.get_json(silent=True)
    if isinstance(json_body, dict):
        flat.update(json_body)
    headers = {str(key).lower(): value for key, value in request.headers.items()}
    query = request.args.to_dict(flat=True)
    return headers, query, parse_callback_body(flat)


def _register_webhooks(bp: Blueprint) -> None:
    @bp.post("/webhooks/<string:platform>")
    def webhook(platform: str):
        if re.fullmatch(r"[a-z0-9_]{1,32}", platform) is None:
            return fail("未知平台", 40400, 404)
        from flask import request

        if platform == "fen95":
            from app.services.fen95_webhook import handle_fen95_webhook

            headers, query, body = _fen95_callback_request()
            response, status = handle_fen95_webhook(headers=headers, query=query, body=body)
            return response, status
        if platform == "wechat_mp":
            from app.services.miniprogram_webhook import handle_miniprogram_webhook

            response, status = handle_miniprogram_webhook(
                headers={k.lower(): v for k, v in request.headers.items()},
                raw_body=request.get_data(cache=True),
            )
            return response, status
        return fail("平台回调未启用", 40100, 401)

    @bp.post("/platforms/fen95/callback/order/create")
    def fen95_order_create_callback():
        """95分 4.1 买家下单回调：锁库存（按订单幂等，95分多人下单会重复回调）。"""
        from app.services.fen95_webhook import handle_fen95_order_create_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_order_create_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/order/paid")
    def fen95_order_paid_callback():
        """95分 4.2 买家支付成功回调：同步订单状态（支付后 30 分钟可发货，需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_order_paid_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_order_paid_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/order/cancel")
    def fen95_order_cancel_callback():
        """95分 4.3 买家取消订单回调：未支付订单全部取消时释放锁定库存（需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_order_cancel_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_order_cancel_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/order/refund")
    def fen95_order_refund_callback():
        """95分 4.4 买家退款回调：已支付订单全部取消时释放库存并补退款记录（需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_order_refund_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_order_refund_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/seller/ship")
    def fen95_seller_ship_callback():
        """95分 4.7 卖家发货通知回调：同步订单履约状态为已发货（需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_seller_ship_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_seller_ship_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/platform/ship")
    def fen95_platform_ship_callback():
        """95分 4.8 平台发货通知回调：平台出仓发货给买家，同步订单履约状态（需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_platform_ship_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_platform_ship_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/aftersale/push")
    def fen95_aftersale_push_callback():
        """95分 4.9 通知售后订单推送：买家退货退回卖家，释放库存锁并同步售后状态（需幂等）。"""
        from app.services.fen95_webhook import handle_fen95_aftersale_push_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_aftersale_push_callback(headers=headers, query=query, body=body)
        return response, status

    @bp.post("/platforms/fen95/callback/audit/result")
    def fen95_audit_result_callback():
        """95分 4.6 审核结果通知：form-urlencoded 提交，retrieve_info 为 PHP 风格嵌套参数。"""
        from app.services.fen95_webhook import handle_fen95_audit_result_callback

        headers, query, body = _fen95_callback_request()
        response, status = handle_fen95_audit_result_callback(headers=headers, query=query, body=body)
        return response, status
