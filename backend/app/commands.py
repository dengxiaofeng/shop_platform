import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models.entities import Role, User, UserRole


def register_commands(app) -> None:
    app.cli.add_command(seed_admin)
    app.cli.add_command(demo_crawler_job)
    app.cli.add_command(seed_demo_orders_cmd)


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
