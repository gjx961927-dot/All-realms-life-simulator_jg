"""本地生成微信订阅激活码（管理员在站长电脑上运行，绝不部署到线上）。

码格式 YYYYMMDD-XXXX：前半为到期日期，后半为防伪签名 = SHA256(到期日期 + SECRET_KEY) 前 4 位大写。
后端 /api/activate 按同一算法无状态校验：不建库、不登记，到期日与签名都在码里。

用法：
    python generate_code.py 30               # 生成 1 个 30 天后到期的码
    python generate_code.py 30 5             # 生成 5 个
    python generate_code.py 2026-09-10       # 指定到期日期
    python generate_code.py 20260910 5       # 指定到期日期（YYYYMMDD 形式）

SECRET_KEY 从环境变量读取（默认值与后端一致，仅限本机开发）；
正式发码前务必先在 .env 里设置自己的强随机 SECRET_KEY，否则谁拿到本仓库谁就能伪造码。

发码流程：顾客微信扫码支付 1 元 → 站长运行本脚本按需生成码 → 私聊把码发给顾客。
"""
from __future__ import annotations

import hashlib
import os
import sys
from datetime import date, datetime, timedelta

from dotenv import load_dotenv

load_dotenv()  # 读取与后端同一份 .env，保证 SECRET_KEY 一致
SECRET_KEY = os.getenv("SECRET_KEY", "MySuperSecretSimulatorKey_123")


def signature(date_part: str) -> str:
    """与 backend/main.py 的 _code_signature 保持完全一致。"""
    return hashlib.sha256(f"{date_part}{SECRET_KEY}".encode()).hexdigest()[:4].upper()


def make_code(expiry_date: date) -> str:
    d = expiry_date.strftime("%Y%m%d")
    return f"{d}-{signature(d)}"


def parse_expiry(arg: str) -> date:
    arg = arg.strip()
    # 优先 YYYYMMDD，其次 YYYY-MM-DD / YYYY/M/D 等常见形式
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(arg, fmt).date()
        except ValueError:
            continue
    raise SystemExit(f"无法解析日期：{arg!r}（支持 YYYYMMDD、YYYY-MM-DD、YYYY/M/D）")


def main(argv: list[str]) -> int:
    args = [a for a in argv if a]
    if not args:
        print(__doc__)
        return 0
    try:
        if args[0].isdigit() and len(args[0]) == 8:
            expiry = parse_expiry(args[0])          # 第一个参数是到期日期
            count = int(args[1]) if len(args) > 1 else 1
        elif "-" in args[0] or "/" in args[0]:
            expiry = parse_expiry(args[0])          # 第一个参数是到期日期
            count = int(args[1]) if len(args) > 1 else 1
        else:
            days = int(args[0])                     # 第一个参数是天数
            count = int(args[1]) if len(args) > 1 else 1
            if days <= 0:
                raise SystemExit("天数必须 > 0")
            expiry = date.today() + timedelta(days=days)
        if count <= 0 or count > 50:
            raise SystemExit("数量需在 1~50 之间")
    except ValueError:
        raise SystemExit("参数需为数字：python generate_code.py [天数|到期日] [数量]")

    codes = [make_code(expiry) for _ in range(count)]
    print(f"到期日期：{expiry.strftime('%Y-%m-%d')}（当天 23:59 前有效）")
    print("激活码：")
    for c in codes:
        print("  " + c)
    if SECRET_KEY == "MySuperSecretSimulatorKey_123":
        print("\n[!] 正在使用默认 SECRET_KEY（仅限本机测试）。正式发码前请在 backend/.env 设置强随机 SECRET_KEY。")
    print("\n发给顾客后提醒：付款后把码输入游戏内「订阅 / 激活码」，任意设备输入同一码即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
