"""ORM mapping for sql/init.sql. Schema changes belong in a new migration, not here alone."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Computed, DateTime, ForeignKey, Integer, JSON, LargeBinary, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.base import CreatedAtMixin, TimestampMixin


def _pk():
    return mapped_column(BigInteger, primary_key=True, autoincrement=True)


class User(TimestampMixin, db.Model):
    __tablename__ = "ssj_users"

    id: Mapped[int] = _pk()
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class Role(TimestampMixin, db.Model):
    __tablename__ = "ssj_roles"

    id: Mapped[int] = _pk()
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")


class Permission(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_permissions"

    id: Mapped[int] = _pk()
    code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    perm_type: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_permissions.id"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    visible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1")
    path: Mapped[str | None] = mapped_column(String(255))
    icon: Mapped[str | None] = mapped_column(String(64))


class UserRole(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_user_roles"

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_users.id"), primary_key=True)
    role_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_roles.id"), primary_key=True)


class RolePermission(db.Model):
    __tablename__ = "ssj_role_permissions"

    role_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_roles.id"), primary_key=True)
    permission_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ssj_permissions.id"), primary_key=True
    )


class Platform(TimestampMixin, db.Model):
    __tablename__ = "ssj_platforms"

    id: Mapped[int] = _pk()
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    capabilities: Mapped[Any] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1")


class PlatformAccount(TimestampMixin, db.Model):
    __tablename__ = "ssj_platform_accounts"

    id: Mapped[int] = _pk()
    platform_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platforms.id"), nullable=False)
    external_shop_id: Mapped[str] = mapped_column(String(128), nullable=False)
    shop_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="disabled")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    market: Mapped[str | None] = mapped_column(String(64))
    credentials_ciphertext: Mapped[str | None] = mapped_column(Text)
    credentials_hint: Mapped[str | None] = mapped_column(String(128))
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unknown")
    config: Mapped[Any | None] = mapped_column(JSON)


class UserShopScope(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_user_shop_scopes"

    id: Mapped[int] = _pk()
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_users.id"), nullable=False)
    platform_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False
    )


class UserSession(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_user_sessions"

    id: Mapped[int] = _pk()
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip: Mapped[str | None] = mapped_column(String(64))


class ProductCategory(TimestampMixin, db.Model):
    __tablename__ = "ssj_product_categories"

    id: Mapped[int] = _pk()
    parent_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_categories.id"))
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="enabled")


class ProductBrand(TimestampMixin, db.Model):
    __tablename__ = "ssj_product_brands"

    id: Mapped[int] = _pk()
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    # 小程序商城品牌 ID（brands.id，slug 形式如 chanel），用于同步小程序品牌数据
    miniprogram_brand_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    fen95_brand_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="enabled")
    logo_object_key: Mapped[str | None] = mapped_column(String(512))
    logo_mime_type: Mapped[str | None] = mapped_column(String(64))
    logo_sha256: Mapped[str | None] = mapped_column(String(64))
    logo_size_bytes: Mapped[int | None] = mapped_column(Integer)


class Product(TimestampMixin, db.Model):
    __tablename__ = "ssj_products"

    id: Mapped[int] = _pk()
    product_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    brand_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_brands.id"))
    category_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_categories.id"))
    series: Mapped[str | None] = mapped_column(String(128))
    article_no: Mapped[str | None] = mapped_column(String(128))
    model_name: Mapped[str | None] = mapped_column(String(128))
    color: Mapped[str | None] = mapped_column(String(64))
    material: Mapped[str | None] = mapped_column(String(128))
    specification: Mapped[str | None] = mapped_column(String(255))
    condition_grade: Mapped[str | None] = mapped_column(String(32))
    defects: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="draft")
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="available")
    description: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[Any | None] = mapped_column(JSON)
    source_type: Mapped[str | None] = mapped_column(String(32))
    source_ref: Mapped[str | None] = mapped_column(String(512))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    updated_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)


class ProductSku(TimestampMixin, db.Model):
    __tablename__ = "ssj_product_skus"

    id: Mapped[int] = _pk()
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_products.id"), nullable=False)
    sku_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    attributes: Mapped[Any | None] = mapped_column(JSON)
    cost_price: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    sale_price: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")


class ProductImage(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_product_images"

    id: Mapped[int] = _pk()
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_products.id"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    image_role: Mapped[str] = mapped_column(String(32), nullable=False, server_default="detail")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")


class ProductReview(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_product_reviews"

    id: Mapped[int] = _pk()
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_products.id"), nullable=False)
    product_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reviewer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(1000))
    diff: Mapped[Any | None] = mapped_column(JSON)


class Warehouse(TimestampMixin, db.Model):
    __tablename__ = "ssj_warehouses"

    id: Mapped[int] = _pk()
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="enabled")


class Job(TimestampMixin, db.Model):
    __tablename__ = "ssj_jobs"

    id: Mapped[int] = _pk()
    job_type: Mapped[str] = mapped_column("type", String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    progress: Mapped[Any | None] = mapped_column(JSON)
    payload: Mapped[Any | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(1000))


class AiRecognitionTask(TimestampMixin, db.Model):
    __tablename__ = "ssj_ai_recognition_tasks"

    id: Mapped[int] = _pk()
    job_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_jobs.id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    provider: Mapped[str | None] = mapped_column(String(64))
    model_version: Mapped[str | None] = mapped_column(String(64))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    input_hash: Mapped[str | None] = mapped_column(String(64))
    image_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    error: Mapped[str | None] = mapped_column(String(1000))


class AiRecognitionImage(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_ai_recognition_images"

    id: Mapped[int] = _pk()
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_ai_recognition_tasks.id"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class AiRecognitionResult(TimestampMixin, db.Model):
    __tablename__ = "ssj_ai_recognition_results"

    id: Mapped[int] = _pk()
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_ai_recognition_tasks.id"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    raw_result: Mapped[Any | None] = mapped_column(JSON)
    normalized_result: Mapped[Any | None] = mapped_column(JSON)
    image_quality: Mapped[str | None] = mapped_column(String(32))
    cost: Mapped[Any | None] = mapped_column(Numeric(18, 4))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    confirmed_product_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_products.id"))


class AiRecognitionField(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_ai_recognition_fields"

    id: Mapped[int] = _pk()
    result_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_ai_recognition_results.id"), nullable=False)
    field_code: Mapped[str] = mapped_column(String(64), nullable=False)
    suggested_value: Mapped[Any | None] = mapped_column(JSON)
    confidence: Mapped[Any | None] = mapped_column(Numeric(6, 4))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1")
    confirmed_value: Mapped[Any | None] = mapped_column(JSON)
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)


class ProductImageEmbedding(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_product_image_embeddings"

    id: Mapped[int] = _pk()
    image_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_images.id"))
    recognition_image_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ssj_ai_recognition_images.id")
    )
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding_format: Mapped[str] = mapped_column(String(32), nullable=False, server_default="float32")
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class CollectionSource(TimestampMixin, db.Model):
    __tablename__ = "ssj_collection_sources"

    id: Mapped[int] = _pk()
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    allowed_domains: Mapped[Any] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")


class CollectionTask(TimestampMixin, db.Model):
    __tablename__ = "ssj_collection_tasks"

    id: Mapped[int] = _pk()
    job_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_jobs.id"))
    source_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_collection_sources.id"), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    normalized_url: Mapped[str | None] = mapped_column(String(768))
    url_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    error: Mapped[str | None] = mapped_column(String(1000))


class CollectionResult(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_collection_results"

    id: Mapped[int] = _pk()
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_collection_tasks.id"), nullable=False)
    external_product_id: Mapped[str | None] = mapped_column(String(128))
    raw_data: Mapped[Any | None] = mapped_column(JSON)
    normalized_data: Mapped[Any | None] = mapped_column(JSON)
    confirmed_product_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_products.id"))
    collected_at: Mapped[datetime | None] = mapped_column(DateTime)


class CollectionImage(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_collection_images"

    id: Mapped[int] = _pk()
    result_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_collection_results.id"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048))
    sha256: Mapped[str | None] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class PlatformCategoryMapping(TimestampMixin, db.Model):
    __tablename__ = "ssj_platform_category_mappings"

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    local_key: Mapped[str] = mapped_column(String(128), nullable=False)
    remote_key: Mapped[str] = mapped_column(String(128), nullable=False)
    mapping_rule: Mapped[Any | None] = mapped_column(JSON)


class PlatformFieldMapping(TimestampMixin, db.Model):
    __tablename__ = "ssj_platform_field_mappings"

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    local_key: Mapped[str] = mapped_column(String(128), nullable=False)
    remote_key: Mapped[str] = mapped_column(String(128), nullable=False)
    mapping_rule: Mapped[Any | None] = mapped_column(JSON)


class EbayCategory(TimestampMixin, db.Model):
    """eBay Taxonomy 类目树缓存（按站点存储，支持本地搜索与类目映射）。"""

    __tablename__ = "ssj_ebay_categories"
    __table_args__ = (UniqueConstraint("marketplace_id", "category_id", name="uq_ebay_categories"),)

    id: Mapped[int] = _pk()
    marketplace_id: Mapped[str] = mapped_column(String(16), nullable=False)
    category_tree_id: Mapped[str] = mapped_column(String(32), nullable=False)
    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_category_id: Mapped[str | None] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(String(768), nullable=False, server_default="")
    name_zh: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    path_zh: Mapped[str] = mapped_column(String(768), nullable=False, server_default="")
    level: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_leaf: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    tree_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")


class EbayCategoryAspect(TimestampMixin, db.Model):
    """eBay 类目属性缓存（get_item_aspects_for_category 结果）。"""

    __tablename__ = "ssj_ebay_category_aspects"
    __table_args__ = (
        UniqueConstraint("marketplace_id", "category_id", "aspect_name", name="uq_ebay_category_aspects"),
    )

    id: Mapped[int] = _pk()
    marketplace_id: Mapped[str] = mapped_column(String(16), nullable=False)
    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    aspect_name: Mapped[str] = mapped_column(String(128), nullable=False)
    aspect_name_zh: Mapped[str] = mapped_column(String(128), nullable=False, server_default="")
    aspect_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    aspect_usage: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    aspect_data_type: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    aspect_mode: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    aspect_values: Mapped[Any | None] = mapped_column(JSON)
    aspect_values_zh: Mapped[Any | None] = mapped_column(JSON)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime)


class EbayCategoryMapping(TimestampMixin, db.Model):
    """本地商品类目 -> eBay 类目映射（按站点，挂售时自动带出）。"""

    __tablename__ = "ssj_ebay_category_mappings"
    __table_args__ = (
        UniqueConstraint("local_category_id", "marketplace_id", name="uq_ebay_category_mappings"),
    )

    id: Mapped[int] = _pk()
    local_category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ssj_product_categories.id"), nullable=False
    )
    marketplace_id: Mapped[str] = mapped_column(String(16), nullable=False)
    ebay_category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    ebay_category_name: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    ebay_category_path: Mapped[str] = mapped_column(String(768), nullable=False, server_default="")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")


class Fen95BaseData(TimestampMixin, db.Model):
    """95分开放平台基础数据：成色 / 品牌 / 类目（远端 ID 与名称）。

    成色按业务线（鞋服潮玩美妆 / 包表配 / 3c）区分，同一 ID 在不同业务线含义不同，
    因此唯一键包含 biz_line；品牌与类目的 biz_line 为空字符串。
    """

    __tablename__ = "ssj_fen95_base_data"
    __table_args__ = (
        UniqueConstraint("account_id", "data_type", "remote_id", "biz_line", name="uq_fen95_base_data"),
    )

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    remote_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    biz_line: Mapped[str] = mapped_column(String(16), nullable=False, server_default="")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_remote_id: Mapped[int | None] = mapped_column(BigInteger)
    level: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    extra: Mapped[Any | None] = mapped_column(JSON)


class PlatformProduct(TimestampMixin, db.Model):
    __tablename__ = "ssj_platform_products"

    id: Mapped[int] = _pk()
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_product_skus.id"), nullable=False)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    external_listing_id: Mapped[str | None] = mapped_column(String(128))
    external_sku: Mapped[str | None] = mapped_column(String(128))
    desired_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="draft")
    remote_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unknown")
    title: Mapped[str | None] = mapped_column(String(255))
    price: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    remote_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    payload: Mapped[Any | None] = mapped_column(JSON)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)


class PlatformProductLog(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_platform_product_logs"

    id: Mapped[int] = _pk()
    platform_product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ssj_platform_products.id"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    error_category: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(String(1000))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    request_snapshot: Mapped[Any | None] = mapped_column(JSON)
    response_snapshot: Mapped[Any | None] = mapped_column(JSON)


class Order(TimestampMixin, db.Model):
    __tablename__ = "ssj_orders"

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    external_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    buyer_name_masked: Mapped[str | None] = mapped_column(String(128))
    buyer_contact_masked: Mapped[str | None] = mapped_column(String(128))
    payment_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unpaid")
    fulfillment_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unfulfilled")
    aftersale_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="none")
    amount: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)


class OrderItem(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_order_items"

    id: Mapped[int] = _pk()
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_orders.id"), nullable=False)
    external_line_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_skus.id"))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    snapshot: Mapped[Any] = mapped_column(JSON, nullable=False)


class OrderShipment(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_order_shipments"

    id: Mapped[int] = _pk()
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_orders.id"), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(128))
    carrier: Mapped[str | None] = mapped_column(String(64))
    tracking_no: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime)
    payload: Mapped[Any | None] = mapped_column(JSON)


class OrderRefund(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_order_refunds"

    id: Mapped[int] = _pk()
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_orders.id"), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(128))
    amount: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="requested")
    reason: Mapped[str | None] = mapped_column(String(500))
    payload: Mapped[Any | None] = mapped_column(JSON)


class OrderSyncLog(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_order_sync_logs"

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    job_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_jobs.id"))
    sync_cursor: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Inventory(db.Model):
    __tablename__ = "ssj_inventories"

    id: Mapped[int] = _pk()
    sku_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_product_skus.id"), nullable=False)
    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_warehouses.id"), nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    available: Mapped[int] = mapped_column(
        Integer,
        Computed("CAST(on_hand AS SIGNED) - CAST(reserved AS SIGNED)", persisted=False),
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP(6)")
    )


class InventoryLock(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_inventory_locks"

    id: Mapped[int] = _pk()
    order_item_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_order_items.id"), nullable=False)
    inventory_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_inventories.id"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="locked")
    released_at: Mapped[datetime | None] = mapped_column(DateTime)


class InventoryLog(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_inventory_logs"

    id: Mapped[int] = _pk()
    inventory_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_inventories.id"), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    log_type: Mapped[str] = mapped_column("type", String(32), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    before_on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    after_on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    before_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    after_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    operator_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    remark: Mapped[str | None] = mapped_column(String(500))


class Supplier(TimestampMixin, db.Model):
    """供应商档案：采购单选择时快照名称并带出联系人。"""

    __tablename__ = "ssj_suppliers"

    id: Mapped[int] = _pk()
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    contact: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")
    remark: Mapped[str | None] = mapped_column(String(500))


class ProcurementOrder(TimestampMixin, db.Model):
    """采购单：登记商品采购、跟踪到货并入库。"""

    __tablename__ = "ssj_procurement_orders"

    id: Mapped[int] = _pk()
    procurement_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_products.id"), nullable=False)
    sku_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_product_skus.id"))
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_suppliers.id"))
    supplier_name: Mapped[str] = mapped_column(String(128), nullable=False)
    supplier_contact: Mapped[str | None] = mapped_column(String(128))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    unit_cost: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    total_cost: Mapped[Any] = mapped_column(Numeric(18, 4), nullable=False, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="draft")
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_warehouses.id"))
    expected_at: Mapped[datetime | None] = mapped_column(DateTime)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    remark: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    updated_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))


class JobItem(TimestampMixin, db.Model):
    __tablename__ = "ssj_job_items"

    id: Mapped[int] = _pk()
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_jobs.id"), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    account_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(String(1000))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[Any | None] = mapped_column(JSON)


class TaskExecutionLog(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_task_execution_logs"

    id: Mapped[int] = _pk()
    job_item_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_job_items.id"), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    error: Mapped[str | None] = mapped_column(String(1000))
    payload: Mapped[Any | None] = mapped_column(JSON)


class ScheduledJob(TimestampMixin, db.Model):
    """定时任务定义，参考 mars-admin 的 sys_job。"""

    __tablename__ = "ssj_scheduled_jobs"

    id: Mapped[int] = _pk()
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    job_group: Mapped[str] = mapped_column(String(32), nullable=False, server_default="default")
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    parameters: Mapped[Any | None] = mapped_column(JSON)
    cron_expression: Mapped[str] = mapped_column(String(64), nullable=False)
    misfire_policy: Mapped[str] = mapped_column(String(16), nullable=False, server_default="immediate")
    concurrent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="paused")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_status: Mapped[str | None] = mapped_column(String(16))
    remark: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))


class ScheduledJobLog(CreatedAtMixin, db.Model):
    """定时任务执行日志，参考 mars-admin 的 sys_job_log。"""

    __tablename__ = "ssj_scheduled_job_logs"

    id: Mapped[int] = _pk()
    scheduled_job_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ssj_scheduled_jobs.id", ondelete="SET NULL")
    )
    job_name: Mapped[str] = mapped_column(String(64), nullable=False)
    job_group: Mapped[str] = mapped_column(String(32), nullable=False, server_default="default")
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="cron")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="running")
    message: Mapped[str | None] = mapped_column(String(2000))
    error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class WebhookEvent(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_webhook_events"

    id: Mapped[int] = _pk()
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_platform_accounts.id"), nullable=False)
    external_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[Any] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="received")
    error: Mapped[str | None] = mapped_column(String(1000))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime)


class OutboxEvent(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_outbox_events"

    id: Mapped[int] = _pk()
    event_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[Any] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(1000))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)


class OperationLog(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_operation_logs"

    id: Mapped[int] = _pk()
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[str | None] = mapped_column(String(64))
    changes: Mapped[Any | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(32), nullable=False)


class SystemConfig(db.Model):
    __tablename__ = "ssj_system_configs"

    id: Mapped[int] = _pk()
    config_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    config_value: Mapped[Any] = mapped_column("value", JSON, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    updated_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("ssj_users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP(6)")
    )


class NotificationRecord(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_notification_records"

    id: Mapped[int] = _pk()
    recipient_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ssj_users.id"), nullable=False)
    level: Mapped[str] = mapped_column(String(32), nullable=False, server_default="info")
    notice_type: Mapped[str] = mapped_column("type", String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    payload: Mapped[Any | None] = mapped_column(JSON)


class ExchangeRate(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_exchange_rates"

    id: Mapped[int] = _pk()
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="CNY")
    rate: Mapped[Any] = mapped_column(Numeric(18, 8), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ApiTrace(db.Model):
    __tablename__ = "ssj_api_traces"

    id: Mapped[int] = _pk()
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(64))
    client_ip: Mapped[str | None] = mapped_column(String(64))
    request_query: Mapped[str | None] = mapped_column(Text)
    request_body: Mapped[str | None] = mapped_column(Text)
    response_body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP(6)")
    )


class BusinessEvent(CreatedAtMixin, db.Model):
    __tablename__ = "ssj_business_events"

    id: Mapped[int] = _pk()
    trace_id: Mapped[str | None] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(BigInteger)
    entity_no: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="succeeded")
    message: Mapped[str | None] = mapped_column(String(255))
    detail: Mapped[Any | None] = mapped_column(JSON)
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
