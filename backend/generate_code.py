"""本地生成微信订阅激活码（管理员在站长电脑上运行，绝不部署到线上）。

码格式 YYYYMMDD-XXXX-XXXX：到期日期 + 4 位随机号 + 防伪签名。
签名 = SHA256(到期日期 + 随机号 + SECRET_KEY) 前 4 位大写。
随机号参与签名 → 每个码都独一无二（同一天生成多个码也各不相同）。
后端 /api/activate 按同一算法无状态校验：不建库、不登记，到期日与签名都在码里。

用法：
    python generate_code.py               # 交互模式：跟着提示输入天数/数量（最省心）
    python generate_code.py 30            # 生成 1 个 30 天后到期的码
    python generate_code.py 30 5          # 生成 5 个
    python generate_code.py 2026-09-10    # 指定到期日期
    python generate_code.py 20260910 5    # 指定到期日期（YYYYMMDD 形式）

SECRET_KEY 从 .env 读取（与后端同一份），保证生成码与后端验证一致；
正式发码前务必先在 .env 里设置自己的强随机 SECRET_KEY，否则谁拿到本仓库谁就能伪造码。

发码流程：顾客微信扫码支付 1 元 → 站长运行本脚本按需生成码 → 私聊把码发给顾客。
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sys
from datetime import date, datetime, timedelta

from dotenv import load_dotenv

load_dotenv()  # 读取与后端同一份 .env，保证 SECRET_KEY 一致
SECRET_KEY = os.getenv("SECRET_KEY", "MySuperSecretSimulatorKey_123")


def signature(date_part: str, nonce: str) -> str:
    """与 backend/main.py 的 _code_signature 保持一致（到期日 + 随机号 + 密钥）。"""
    return hashlib.sha256(f"{date_part}{nonce}{SECRET_KEY}".encode()).hexdigest()[:4].upper()


def make_code(expiry_date: date) -> str:
    d = expiry_date.strftime("%Y%m%d")
    nonce = f"{secrets.randbelow(0x10000):04X}"  # 4 位随机号 → 每码唯一
    return f"{d}-{nonce}-{signature(d, nonce)}"


def parse_expiry(arg: str) -> date:
    arg = arg.strip()
    # 优先 YYYYMMDD，其次 YYYY-MM-DD / YYYY/M/D 等常见形式
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(arg, fmt).date()
        except ValueError:
            continue
    raise SystemExit(f"无法解析日期：{arg!r}（支持 YYYYMMDD、YYYY-MM-DD、YYYY/M/D）")


def _print_codes(expiry: date, count: int) -> None:
    codes = [make_code(expiry) for _ in range(count)]
    print(f"\n到期日期：{expiry.strftime('%Y-%m-%d')}（当天 23:59 前有效）")
    print("激活码：")
    for c in codes:
        print("  " + c)
    if SECRET_KEY == "MySuperSecretSimulatorKey_123":
        print("\n[!] 正在使用默认 SECRET_KEY（仅限本机测试）。正式发码前请在 backend/.env 设置强随机 SECRET_KEY。")
    print("\n发给顾客后提醒：付款后把码输入游戏内「订阅 / 激活码」，任意设备输入同一码即可。")


def interactive() -> int:
    """无参数运行：一步步提问，输入即生成，最适合站长手动发码。"""
    print("═ 微信订阅激活码生成器 ═")
    days_s = input("\n有效期几天？(回车默认 30 天 = 1 个月) > ").strip()
    try:
        days = int(days_s) if days_s else 30
    except ValueError:
        print("[!] 输入不是数字，按 30 天处理。")
        days = 30
    if days <= 0:
        print("[!] 天数需 > 0，按 30 天处理。")
        days = 30

    count_s = input(f"生成几个？(回车默认 1 个) > ").strip()
    try:
        count = int(count_s) if count_s else 1
    except ValueError:
        count = 1
    count = max(1, min(count, 50))

    expiry = date.today() + timedelta(days=days)
    _print_codes(expiry, count)
    return 0


def main(argv: list[str]) -> int:
    args = [a for a in argv if a]
    if not args:
        return interactive()                    # 交互模式：最省心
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

    _print_codes(expiry, count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
