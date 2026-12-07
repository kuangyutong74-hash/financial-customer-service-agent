"""备份并扩展本地已存在的演示库；不重建数据、不覆盖已有业务状态。"""

from datetime import datetime

from app.db import PROJECT_ROOT, get_connection, initialize_database


def main():
    runtime = PROJECT_ROOT / "runtime"
    backup_dir = runtime / "backups" / ("membership-v2-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    for name in ("service.db", "integration.db", "web.db"):
        target = runtime / name
        if not target.exists():
            continue
        backup_dir.mkdir(parents=True, exist_ok=True)
        source = get_connection(target)
        backup = get_connection(backup_dir / name)
        try:
            source.backup(backup)
        finally:
            backup.close()
            source.close()
        initialize_database(target, seed=False)
        print("已备份并扩展会员字段：", target)
    print("备份目录：", backup_dir)


if __name__ == "__main__":
    main()
