import click
from datetime import datetime

from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models.entities import Platform, PlatformAccount, Role, User, UserRole


def _wechat_mp_account() -> PlatformAccount | None:
    """取已启用的微信小程序店铺账号（按 ID 取第一个）。"""
    from app.services.order_sync import get_wechat_mp_account

    return get_wechat_mp_account()


def register_commands(app) -> None:
    app.cli.add_command(seed_admin)
    app.cli.add_command(demo_crawler_job)
    app.cli.add_command(seed_demo_orders_cmd)
    app.cli.add_command(miniprogram_check)
    app.cli.add_command(miniprogram_orders)
    app.cli.add_command(miniprogram_sync_orders)
    app.cli.add_command(miniprogram_bind_shop)
    app.cli.add_command(miniprogram_bind_webhook)
    app.cli.add_command(fen95_check)
    app.cli.add_command(fen95_sync_orders)
    app.cli.add_command(fen95_bind_shop)
    app.cli.add_command(fen95_import_base_data)
    app.cli.add_command(ebay_check)
    app.cli.add_command(ebay_bind_shop)
    app.cli.add_command(ebay_oauth_url)
    app.cli.add_command(ebay_oauth_exchange)
    app.cli.add_command(ebay_test_publish)
    app.cli.add_command(ebay_bootstrap_policies)
    app.cli.add_command(ebay_sync_orders)
    app.cli.add_command(ebay_orders)
    app.cli.add_command(product_media_sync_cos)


@click.command("product-media-sync-cos")
@click.option("--dry-run", is_flag=True, help="只统计，不实际上传")
@with_appcontext
def product_media_sync_cos(dry_run: bool):
    """把仍是本地路径的商品图片上传到 COS，并更新 object_key。"""
    from app.services.product_media_storage import sync_local_product_images_to_cos

    stats = sync_local_product_images_to_cos(dry_run=dry_run)
    click.echo(
        "扫描 {scanned} 条，上传 {uploaded} 条，已是 COS {skipped} 条，本地文件缺失 {missing_file} 条".format(
            **stats
        )
    )


@click.command("seed-admin")
@click.option("--username", default=None, help="管理员用户名，默认读取 config.yml 中的 admin.username")
@click.option("--password", default=None, help="初始密码，默认读取 config.yml 中的 admin.initial_password")
@click.option("--display-name", default="超级管理员")
@click.option("--reset-password", is_flag=True, help="用户已存在时重置密码")
@with_appcontext
def seed_admin(username, password, display_name, reset_password):
    """创建超级管理员并绑定 super_admin 角色。"""
    username = (username or current_app.config.get("ADMIN_USERNAME") or "admin").strip()
    password = password or current_app.config.get("ADMIN_INITIAL_PASSWORD") or "Admin@123456"
    if len(password) < 8:
        raise click.ClickException("密码至少 8 位")

    role = db.session.scalar(select(Role).where(Role.code == "super_admin"))
    if role is None:
        raise click.ClickException("未找到 super_admin 角色，请先导入 sql/init.sql")

    user = db.session.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(
            username=username,
            password_hash=generate_password_hash(password),
            display_name=display_name,
            status="active",
            must_change_password=True,
        )
        db.session.add(user)
        db.session.flush()
        click.echo(f"已创建管理员 {username}，首次登录后请修改密码")
    elif reset_password:
        user.password_hash = generate_password_hash(password)
        user.must_change_password = True
        user.status = "active"
        user.deleted_at = None
        click.echo(f"已重置 {username} 的密码")
    else:
        click.echo(f"用户 {username} 已存在，未修改密码")

    linked = db.session.scalar(
        select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role.id)
    )
    if linked is None:
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
    db.session.commit()
    click.echo("已绑定超级管理员角色")


@click.command("demo-crawler-job")
@with_appcontext
def demo_crawler_job():
    """创建并同步执行一条演示 collection Job，用于验证 jobs / job_items / collection_tasks。"""
    from app.services.collection import run_demo_crawler_job

    job, tasks, errors = run_demo_crawler_job(user_id=None)
    db.session.commit()
    progress = job.progress if isinstance(job.progress, dict) else {}
    click.echo(f"Job #{job.id} status={job.status}")
    click.echo(
        f"progress total={progress.get('total')} succeeded={progress.get('succeeded')} "
        f"needs_review={progress.get('needs_review')} failed={progress.get('failed')}"
    )
    click.echo(f"tasks={len(tasks)} errors={len(errors)}")
    if errors:
        for item in errors:
            click.echo(f"  - {item.get('message')}")


@click.command("seed-demo-orders")
@with_appcontext
def seed_demo_orders_cmd():
    """在订单表为空时写入演示订单（含店铺与明细）。"""
    from app.services.orders_demo import seed_demo_orders

    created = seed_demo_orders()
    db.session.commit()
    if created:
        click.echo(f"已创建 {created} 条演示订单")
    else:
        click.echo("订单表已有数据，跳过演示写入")


@click.command("miniprogram-check")
@with_appcontext
def miniprogram_check():
    """校验小程序开放接口连通性、令牌权限与元数据（优先使用店铺凭据）。"""
    from app.adapters import get_adapter
    from app.adapters.miniprogram import MiniProgramOpenError

    account = _wechat_mp_account()
    adapter = get_adapter("wechat_mp")
    result = adapter.authorize(account)
    if not result.get("success"):
        raise click.ClickException(str(result.get("message")))
    profile = result.get("data") or {}
    source = f"店铺 #{account.id} {account.shop_name}" if account else "全局配置令牌"
    click.echo(f"连接正常：{profile.get('name') or '小程序商城'}（凭据来源：{source}）")
    click.echo(f"令牌权限：{result.get('message')}")
    try:
        meta = adapter.client_for(account).catalog_meta()
    except MiniProgramOpenError as exc:
        raise click.ClickException(f"元数据读取失败：{exc.message}")
    click.echo(
        f"品牌 {len(meta.get('brands') or [])} 个，类目 {len(meta.get('categories') or [])} 个"
    )


@click.command("miniprogram-orders")
@click.option("--since", default="", help="增量游标：ISO8601 或秒/毫秒时间戳，留空拉全量")
@click.option("--limit", default=20, type=int, help="展示条数（最大 200）")
@with_appcontext
def miniprogram_orders(since, limit):
    """拉取小程序订单预览（只读，不写入本地订单表）。"""
    from app.adapters import get_adapter

    adapter = get_adapter("wechat_mp")
    params = {"page": 1, "pageSize": max(1, min(limit, 200))}
    if since:
        params["updatedSince"] = since
    result = adapter.get_orders(_wechat_mp_account(), **params)
    if not result.get("success"):
        raise click.ClickException(str(result.get("message")))
    data = result.get("data") or {}
    rows = data.get("list") or []
    click.echo(f"订单 {len(rows)} / {data.get('total', 0)}，serverTime={data.get('serverTime') or '-'}")
    for order in rows:
        items = order.get("items") or []
        click.echo(
            f"  {order.get('no')}  {order.get('status')}  {order.get('total')}分  {len(items)} 行  "
            f"买家={order.get('buyer') or '-'}"
        )


@click.command("miniprogram-sync-orders")
@click.option("--since", default="", help="起始游标（ISO8601 或时间戳），留空从上次成功同步的 serverTime 续拉")
@click.option("--max-pages", default=20, type=int, help="最多翻页数（每页 200 条）")
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的微信小程序店铺")
@with_appcontext
def miniprogram_sync_orders(since, max_pages, account_id):
    """同步小程序订单到本地 orders / order_items（幂等，记录任务与同步日志）。"""
    from app.services.order_sync import (
        create_order_sync_job,
        get_wechat_mp_account,
        sync_account_orders,
    )

    account = get_wechat_mp_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的微信小程序店铺，请先绑定令牌")
    job = create_order_sync_job(account, since=since or None, trigger="cli")
    try:
        stats = sync_account_orders(
            account, since=since or None, max_pages=max(1, max_pages), job=job
        )
    except Exception as exc:  # noqa: BLE001
        raise click.ClickException(f"订单同步失败（任务 #{job.id}）：{exc}")
    click.echo(
        f"任务 #{job.id} {stats['status']}：拉取 {stats['fetched']} 单，"
        f"新建 {stats['created']}，更新 {stats['updated']}，失败 {stats['failed']}，"
        f"游标 {stats['cursor'] or '-'}"
    )


@click.command("miniprogram-bind-shop")
@click.option(
    "--token",
    default="",
    envvar="MINIPROGRAM_TOKEN",
    help="小程序开放接口 PAT（pat_ 开头）；留空读取环境变量 MINIPROGRAM_TOKEN",
)
@click.option("--shop-name", default="甄选商城小程序", help="店铺名称")
@click.option("--external-shop-id", default="main", help="店铺唯一编码（同一平台下唯一）")
@click.option("--base-url", default="", help="该店铺的接口根地址，留空读取 config.yml miniprogram.base_url")
@click.option(
    "--webhook-secret",
    default="",
    envvar="MINIPROGRAM_WEBHOOK_SECRET",
    help="回调签名密钥（whsec_ 开头）；留空保留已保存的密钥",
)
@click.option("--verify/--no-verify", default=True, help="绑定后立即校验令牌并更新健康状态")
@with_appcontext
def miniprogram_bind_shop(token, shop_name, external_shop_id, base_url, webhook_secret, verify):
    """把小程序开放接口令牌绑定到 wechat_mp 店铺账号（加密存储，列表仅显示掩码）。"""
    from app.adapters import get_adapter
    from app.common.credentials import (
        CredentialError,
        decrypt_credentials,
        encrypt_credentials,
        mask_secret,
    )

    token = (token or "").strip()
    if not token.startswith("pat_"):
        raise click.ClickException("令牌格式无效：应以 pat_ 开头")
    platform = db.session.scalar(select(Platform).where(Platform.code == "wechat_mp"))
    if platform is None:
        raise click.ClickException("未找到 wechat_mp 平台，请先导入 sql/init.sql")

    external_shop_id = (external_shop_id or "").strip() or "main"
    account = db.session.scalar(
        select(PlatformAccount).where(
            PlatformAccount.platform_id == platform.id,
            PlatformAccount.external_shop_id == external_shop_id,
        )
    )
    created = account is None
    if created:
        account = PlatformAccount(
            platform_id=platform.id,
            external_shop_id=external_shop_id,
            shop_name=shop_name,
            status="enabled",
            currency="CNY",
            health_status="unknown",
        )
        db.session.add(account)
    account.shop_name = shop_name
    account.status = "enabled"
    config = dict(account.config or {})
    if base_url.strip():
        config["base_url"] = base_url.strip()
    account.config = config or None
    # 保留已保存的回调密钥，避免仅轮换令牌时丢失回调验签配置
    creds: dict = {}
    if account.credentials_ciphertext:
        try:
            creds = decrypt_credentials(account.credentials_ciphertext) or {}
        except CredentialError:
            creds = {}
    creds["token"] = token
    webhook_secret = (webhook_secret or "").strip()
    if webhook_secret:
        creds["webhook_secret"] = webhook_secret
    account.credentials_ciphertext = encrypt_credentials(creds)
    account.credentials_hint = mask_secret(token)
    db.session.flush()

    click.echo(f"{'已创建' if created else '已更新'}店铺 #{account.id}「{account.shop_name}」")
    click.echo("事件回调地址：POST {本系统公网}/api/v1/webhooks/wechat_mp（密钥可执行 miniprogram-bind-webhook 保存）")
    if verify:
        result = get_adapter("wechat_mp").authorize(account)
        account.health_status = "healthy" if result.get("success") else "down"
        if result.get("success"):
            account.last_synced_at = datetime.now()
        click.echo(f"令牌校验：{result.get('message')}")
        db.session.commit()
        if not result.get("success"):
            raise click.ClickException("令牌校验失败：店铺已保存，健康状态标记为 down")
    else:
        db.session.commit()
    click.echo(f"凭据掩码：{account.credentials_hint}  健康状态：{account.health_status}")


@click.command("miniprogram-bind-webhook")
@click.option(
    "--secret",
    required=True,
    envvar="MINIPROGRAM_WEBHOOK_SECRET",
    help="回调签名密钥（whsec_ 开头），在小程序后台配置回调时生成",
)
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的微信小程序店铺")
@with_appcontext
def miniprogram_bind_webhook(secret, account_id):
    """保存小程序开放接口回调签名密钥（加密存储到店铺凭据，用于回调验签）。"""
    from app.common.credentials import (
        CredentialError,
        decrypt_credentials,
        encrypt_credentials,
        mask_secret,
    )
    from app.services.order_sync import get_wechat_mp_account

    secret = (secret or "").strip()
    if not secret:
        raise click.ClickException("请提供回调签名密钥（--secret 或环境变量 MINIPROGRAM_WEBHOOK_SECRET）")
    if not secret.startswith("whsec_"):
        click.echo("提示：小程序后台生成的密钥通常以 whsec_ 开头，请确认未复制错误")
    account = get_wechat_mp_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的微信小程序店铺，请先执行 miniprogram-bind-shop")

    creds: dict = {}
    if account.credentials_ciphertext:
        try:
            creds = decrypt_credentials(account.credentials_ciphertext) or {}
        except CredentialError as exc:
            raise click.ClickException(str(exc))
    creds["webhook_secret"] = secret
    account.credentials_ciphertext = encrypt_credentials(creds)
    if not account.credentials_hint and creds.get("token"):
        account.credentials_hint = mask_secret(str(creds["token"]))
    db.session.commit()
    click.echo(f"店铺 #{account.id}「{account.shop_name}」已保存回调密钥：{mask_secret(secret)}")
    click.echo("请在小程序后台「系统管理 → 开放接口」配置回调地址：POST {本系统公网}/api/v1/webhooks/wechat_mp")


@click.command("fen95-check")
@with_appcontext
def fen95_check():
    """校验 95 分开放平台连通性（tokenCheck）。"""
    from app.adapters import get_adapter
    from app.services.order_sync import get_fen95_account

    account = get_fen95_account()
    result = get_adapter("fen95").authorize(account)
    if not result.get("success"):
        raise click.ClickException(str(result.get("message")))
    source = f"店铺 #{account.id} {account.shop_name}" if account else "全局/店铺配置"
    click.echo(f"95分连接正常（凭据来源：{source}）")


@click.command("ebay-orders")
@click.option("--since", default="", help="增量游标（ISO 或 Unix 秒），留空表示全量或沿用上次游标")
@click.option("--page", default=1, type=int)
@click.option("--page-size", default=20, type=int)
@click.option("--account-id", default=0, type=int, help="店铺 ID")
@with_appcontext
def ebay_orders(since, page, page_size, account_id):
    """预览 eBay Fulfillment 订单（不落库）。"""
    from app.adapters import get_adapter

    from app.services.order_sync import get_ebay_account

    account = get_ebay_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的 eBay 店铺")
    params: dict = {"page": page, "pageSize": page_size}
    if since:
        params["updatedSince"] = since
    result = get_adapter("ebay").get_orders(account, **params)
    if not result.get("success"):
        raise click.ClickException(str(result.get("message") or "拉取失败"))
    data = result.get("data") or {}
    click.echo(
        f"page={data.get('page')} hasMore={data.get('hasMore')} total={data.get('total')} cursor={data.get('serverTime')}"
    )
    for row in data.get("list") or []:
        click.echo(f"- {row.get('no')} paid={row.get('payment_status')} ship={row.get('fulfillment_status')} {row.get('total')}")


@click.command("ebay-sync-orders")
@click.option("--since", default="", help="增量游标，留空则使用 order_sync_logs 中上次游标")
@click.option("--max-pages", default=20, type=int, help="最多分页次数")
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的 eBay 店铺")
@with_appcontext
def ebay_sync_orders(since, max_pages, account_id):
    """同步 eBay Fulfillment 订单（需卖家 OAuth 含 fulfillment 权限）。"""
    from app.services.order_sync import create_order_sync_job, get_ebay_account, sync_account_orders

    account = get_ebay_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的 eBay 店铺")
    job = create_order_sync_job(account, since=since or None, trigger="cli")
    try:
        stats = sync_account_orders(account, since=since or None, max_pages=max_pages, job=job)
    except Exception as exc:  # noqa: BLE001
        raise click.ClickException(f"订单同步失败：{exc}")
    click.echo(
        f"任务 #{job.id} {stats['status']}：拉取 {stats['fetched']} 单，"
        f"新增 {stats['created']}，更新 {stats['updated']}，失败 {stats['failed']}，游标 {stats.get('cursor')}"
    )


@click.command("fen95-sync-orders")
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的 95 分店铺")
@with_appcontext
def fen95_sync_orders(account_id):
    """同步 95 分挂售订单（按已上架 goods_sn 批量查询）。"""
    from app.services.order_sync import create_order_sync_job, get_fen95_account, sync_account_orders

    account = get_fen95_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的 95 分店铺")
    job = create_order_sync_job(account, trigger="cli")
    try:
        stats = sync_account_orders(account, job=job)
    except Exception as exc:  # noqa: BLE001
        raise click.ClickException(f"订单同步失败：{exc}")
    click.echo(
        f"任务 #{job.id} {stats['status']}：拉取 {stats['fetched']} 单，"
        f"新增 {stats['created']}，更新 {stats['updated']}，失败 {stats['failed']}"
    )


@click.command("fen95-bind-shop")
@click.option("--erp-secret", default="", envvar="FEN95_ERP_SECRET")
@click.option("--merchant-secret", default="", envvar="FEN95_MERCHANT_SECRET")
@click.option("--erp-header-name", default="", envvar="FEN95_ERP_HEADER_NAME")
@click.option("--merchant-header-name", default="", envvar="FEN95_MERCHANT_HEADER_NAME")
@click.option("--shop-name", default="95分店铺")
@click.option("--external-shop-id", default="main")
@click.option("--base-url", default="", help="留空则使用 config.yml fen95.base_url")
@click.option("--verify/--no-verify", default=True)
@with_appcontext
def fen95_bind_shop(
    erp_secret,
    merchant_secret,
    erp_header_name,
    merchant_header_name,
    shop_name,
    external_shop_id,
    base_url,
    verify,
):
    """绑定 95 分商家挂售凭据到 fen95 店铺账号。"""
    from app.adapters import get_adapter
    from app.common.credentials import encrypt_credentials, mask_secret

    erp_secret = (erp_secret or "").strip()
    merchant_secret = (merchant_secret or "").strip()
    erp_header_name = (erp_header_name or "").strip()
    merchant_header_name = (merchant_header_name or "").strip()
    if not erp_secret or not merchant_secret or not erp_header_name or not merchant_header_name:
        raise click.ClickException("需提供 erp/商家密钥及对应 header_name（可用环境变量 FEN95_*）")

    platform = db.session.scalar(select(Platform).where(Platform.code == "fen95"))
    if platform is None:
        raise click.ClickException("未找到 fen95 平台")

    external_shop_id = (external_shop_id or "main").strip()
    account = db.session.scalar(
        select(PlatformAccount).where(
            PlatformAccount.platform_id == platform.id,
            PlatformAccount.external_shop_id == external_shop_id,
        )
    )
    created = account is None
    if created:
        account = PlatformAccount(
            platform_id=platform.id,
            external_shop_id=external_shop_id,
            shop_name=shop_name,
            status="enabled",
            currency="CNY",
            health_status="unknown",
        )
        db.session.add(account)
    account.shop_name = shop_name
    account.status = "enabled"
    config = dict(account.config or {})
    if base_url.strip():
        config["base_url"] = base_url.strip()
    config["erp_header_name"] = erp_header_name
    config["merchant_header_name"] = merchant_header_name
    account.config = config
    account.credentials_ciphertext = encrypt_credentials(
        {
            "erp_secret": erp_secret,
            "merchant_secret": merchant_secret,
            "erp_header_name": erp_header_name,
            "merchant_header_name": merchant_header_name,
        }
    )
    account.credentials_hint = mask_secret(merchant_header_name)
    db.session.flush()
    click.echo(f"{'已创建' if created else '已更新'}店铺 #{account.id}「{account.shop_name}」")
    if verify:
        result = get_adapter("fen95").authorize(account)
        account.health_status = "healthy" if result.get("success") else "down"
        click.echo(f"连通性：{result.get('message')}")
        db.session.commit()
        if not result.get("success"):
            raise click.ClickException("校验失败")
    else:
        db.session.commit()


@click.command("fen95-import-base-data")
@click.option("--type", "data_type", required=True, type=click.Choice(["category", "brand", "quality"]))
@click.option("--file", "file_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的 95分 店铺")
@click.option("--replace", is_flag=True, help="导入前清空该类型现有数据")
@with_appcontext
def fen95_import_base_data(data_type, file_path, account_id, replace):
    """导入 95分 成色 / 品牌 / 类目清单（CSV 或 JSON）。"""
    from pathlib import Path

    from app.services.fen95_base_data import BaseDataError, import_rows, parse_rows
    from app.services.order_sync import get_fen95_account

    account = get_fen95_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到已启用的 95分 店铺")
    raw = Path(file_path).read_text(encoding="utf-8-sig")
    try:
        rows = parse_rows(data_type, raw)
        stats = import_rows(account.id, data_type, rows, replace=replace)
    except BaseDataError as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(
        f"已导入店铺 #{account.id}「{account.shop_name}」{data_type}："
        f"新增 {stats['created']}，更新 {stats['updated']}，共 {stats['total']} 条"
    )


@click.command("ebay-check")
@click.option("--account-id", default=0, type=int, help="店铺 ID，默认第一个已启用的 eBay 店铺")
@with_appcontext
def ebay_check(account_id):
    """校验 eBay 应用凭据（Sandbox/Production OAuth client_credentials）。"""
    from app.adapters import get_adapter
    from app.services.order_sync import get_ebay_account

    account = get_ebay_account(account_id or None)
    result = get_adapter("ebay").authorize(account)
    if not result.get("success"):
        raise click.ClickException(str(result.get("message")))
    source = f"店铺 #{account.id} {account.shop_name}" if account else "config.yml 全局配置"
    click.echo(f"eBay 凭据有效（来源：{source}）")


@click.command("ebay-bind-shop")
@click.option("--app-id", default="", envvar="EBAY_APP_ID")
@click.option("--dev-id", default="", envvar="EBAY_DEV_ID")
@click.option("--cert-id", default="", envvar="EBAY_CERT_ID")
@click.option("--shop-name", default="eBay 沙箱店铺")
@click.option("--external-shop-id", default="sandbox-main")
@click.option("--environment", default="sandbox", type=click.Choice(["sandbox", "production"]))
@click.option("--ru-name", default="", envvar="EBAY_RU_NAME")
@click.option("--verify/--no-verify", default=True)
@with_appcontext
def ebay_bind_shop(app_id, dev_id, cert_id, shop_name, external_shop_id, environment, ru_name, verify):
    """绑定 eBay Developer 凭据到 ebay 平台店铺（加密存储）。"""
    from app.adapters import get_adapter
    from app.common.credentials import encrypt_credentials, mask_secret

    app_id = (app_id or "").strip()
    dev_id = (dev_id or "").strip()
    cert_id = (cert_id or "").strip()
    if not app_id or not cert_id:
        raise click.ClickException("需提供 app_id 与 cert_id（可用环境变量 EBAY_APP_ID / EBAY_CERT_ID）")

    platform = db.session.scalar(select(Platform).where(Platform.code == "ebay"))
    if platform is None:
        raise click.ClickException("未找到 ebay 平台")

    external_shop_id = (external_shop_id or "sandbox-main").strip()
    account = db.session.scalar(
        select(PlatformAccount).where(
            PlatformAccount.platform_id == platform.id,
            PlatformAccount.external_shop_id == external_shop_id,
        )
    )
    created = account is None
    if created:
        account = PlatformAccount(
            platform_id=platform.id,
            external_shop_id=external_shop_id,
            shop_name=shop_name,
            status="enabled",
            currency="USD",
            market="US",
            health_status="unknown",
        )
        db.session.add(account)
    account.shop_name = shop_name
    account.status = "enabled"
    config = dict(account.config or {})
    config["environment"] = environment
    if dev_id:
        config["dev_id"] = dev_id
    if ru_name.strip():
        config["ru_name"] = ru_name.strip()
    account.config = config
    account.credentials_ciphertext = encrypt_credentials(
        {"app_id": app_id, "cert_id": cert_id, "dev_id": dev_id}
    )
    account.credentials_hint = mask_secret(app_id)
    db.session.flush()
    click.echo(f"{'已创建' if created else '已更新'} eBay 店铺 #{account.id}「{account.shop_name}」({environment})")
    if verify:
        result = get_adapter("ebay").authorize(account)
        account.health_status = "healthy" if result.get("success") else "down"
        click.echo(f"连通性：{result.get('message')}")
        db.session.commit()
        if not result.get("success"):
            raise click.ClickException("校验失败")
    else:
        db.session.commit()


@click.command("ebay-oauth-url")
@click.option("--account-id", default=0, type=int)
@with_appcontext
def ebay_oauth_url(account_id):
    """输出卖家 OAuth 登录链接（需已配置 ru_name）。"""
    import secrets

    from app.adapters.ebay import EbayOpenClient, EbayOpenError
    from app.services.order_sync import get_ebay_account

    account = get_ebay_account(account_id or None)
    if account is None:
        raise click.ClickException("未找到 eBay 店铺")
    try:
        client = EbayOpenClient.from_account(account)
        state = secrets.token_urlsafe(24)
        config = dict(account.config or {})
        config["oauth_state"] = state
        account.config = config
        db.session.commit()
        url = client.build_user_authorize_url(state=state)
    except EbayOpenError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(url)
    click.echo(f"state={state}")


@click.command("ebay-oauth-exchange")
@click.option("--code", required=True)
@click.option("--state", default="")
@click.option("--account-id", default=0, type=int)
@with_appcontext
def ebay_oauth_exchange(code, state, account_id):
    """用授权码换取卖家 refresh_token。"""
    from app.services.ebay_oauth import EbayOAuthError, complete_ebay_user_oauth

    try:
        data = complete_ebay_user_oauth(
            code=code,
            state=state,
            account_id=account_id or None,
        )
    except EbayOAuthError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"卖家授权完成，account #{data['account_id']}，expires_in={data['expires_in']}")


@click.command("ebay-test-publish")
@click.option("--account-id", default=2, type=int, show_default=True)
@click.option("--sku-id", required=True, type=int)
@click.option("--price", default="99.99", show_default=True)
@click.option("--title-en", required=True)
@click.option("--description-en", required=True)
@click.option("--image-url", multiple=True, help="公网 https 商品图，可多次传入")
@click.option("--dry-run", is_flag=True, help="仅校验载荷，不调用 eBay API")
@with_appcontext
def ebay_test_publish(account_id, sku_id, price, title_en, description_en, image_url, dry_run):
    """端到端测试 eBay 挂售（沙箱）。"""
    from app.services.publishing import PublishingError, build_ebay_listing_payload, publish_platform_product
    from app.models.entities import PlatformAccount, Product, ProductSku

    account = db.session.get(PlatformAccount, account_id)
    if account is None:
        raise click.ClickException(f"店铺 #{account_id} 不存在")
    sku = db.session.get(ProductSku, sku_id)
    if sku is None:
        raise click.ClickException(f"SKU #{sku_id} 不存在")
    product = db.session.get(Product, sku.product_id)
    if product is None:
        raise click.ClickException("商品不存在")
    images = [str(url).strip() for url in image_url if str(url).strip().startswith("https://")]
    account_config = account.config if isinstance(account.config, dict) else {}
    try:
        payload = build_ebay_listing_payload(
            sku,
            product,
            price=price,
            fields={"title_en": title_en, "description_en": description_en, "image_urls": images or None},
            quantity=1,
            account_config=account_config,
        )
    except PublishingError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo("载荷校验通过：")
    click.echo(f"  sku={payload.get('sku')} category_id={payload.get('category_id')}")
    click.echo(f"  policies={payload.get('fulfillment_policy_id')}/{payload.get('payment_policy_id')}/{payload.get('return_policy_id')}")
    click.echo(f"  images={len(payload.get('image_urls') or [])}")
    if dry_run:
        return
    try:
        listing = publish_platform_product(
            account_id,
            sku_id,
            price=price,
            platform_payload={"ebay": {"title_en": title_en, "description_en": description_en, "image_urls": payload.get("image_urls")}},
        )
    except PublishingError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"挂售完成：listing #{listing.id} offer={listing.external_listing_id} remote={listing.remote_status}")


@click.command("ebay-bootstrap-policies")
@click.option("--account-id", default=2, type=int, show_default=True)
@with_appcontext
def ebay_bootstrap_policies(account_id):
    """创建（或复用）eBay Business Policies 并保存 policy ID 到店铺 config。"""
    from app.models.entities import PlatformAccount
    from app.services.ebay_policies import EbayPolicyError, bootstrap_ebay_business_policies

    account = db.session.get(PlatformAccount, account_id)
    if account is None:
        raise click.ClickException(f"店铺 #{account_id} 不存在")
    try:
        data = bootstrap_ebay_business_policies(account, persist=True)
    except EbayPolicyError as exc:
        raise click.ClickException(str(exc)) from exc
    cfg = data.get("config") or {}
    click.echo(f"marketplace={data.get('marketplace_id')}")
    click.echo(
        "policies: "
        f"payment={cfg.get('payment_policy_id')} "
        f"fulfillment={cfg.get('fulfillment_policy_id')} "
        f"return={cfg.get('return_policy_id')}"
    )
    for kind, row in (data.get("policies") or {}).items():
        created = "新建" if row.get("created") else "复用"
        click.echo(f"  {kind}: {created} {row.get('name')} ({row.get('id')})")
