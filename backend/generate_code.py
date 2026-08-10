"""本地生成微信订阅激活码（管理员在站长电脑上运行，绝不部署到线上）。

码池方案：一次性生成 N 个随机英文码（默认 365 个），每天一个，写入服务器
data/activation_codes.json。每个码只对应一个日期，只有该日期当天能激活；
激活后从该日期起 SUB_DAYS 天有效。码随机生成、存服务器，不可伪造、无需人算。

用法：
    python generate_code.py               # 交互模式：跟提示选择（最省心）
    python generate_code.py 365           # 从今天起，生成 365 天、每天一个码
    python generate_code.py 2026-08-10    # 从指定日期起，生成 365 天
    python generate_code.py 20260810 100  # 从指定日期起，生成 100 天

按天发码：每天一个码，当天所有顾客用同一个码即可。今天发今天的码，明天发明天的码
（明天的是另一个码）。重复运行不会改掉已发出的码（已有日期的码保持不变）。

发码流程：顾客微信扫码支付 1 元 → 站长按当天日期把对应码发给顾客 → 顾客当天输入激活。
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta

from game import activation_codes
from game.activation_codes import gen_code

SUB_DAYS = 30   # 与 backend/main.py 的 SUB_DAYS 保持一致


def parse_date_arg(arg: str) -> date:
    arg = arg.strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(arg, fmt).date()
        except ValueError:
            continue
    raise SystemExit(f"无法解析日期：{arg!r}（支持 YYYYMMDD、YYYY-MM-DD、YYYY/M/D）")


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def generate_daily_codes(start: date, days: int) -> int:
    """为 start 起连续 days 天各补一个码（已有日期的码保持不变）。返回新增数量。"""
    mapping = activation_codes.load_codes()
    added = 0
    for i in range(days):
        key = _fmt(start + timedelta(days=i))
        if key not in mapping:
            mapping[key] = gen_code()
            added += 1
    activation_codes.save_codes(mapping)
    return added


def _print_codes(start: date, days: int, added: int) -> None:
    mapping = activation_codes.load_codes()
    offset = (date.today() - start).days
    print(f"\n═ 激活码池（共 {len(mapping)} 天）═")
    print(f"本次从 {_fmt(start)} 起生成 {days} 天，新增 {added} 个码；已有日期的码保持不变。")
    print("每个码只有它对应的那天能激活，激活后 30 天有效。按天发放：")
    print("\n  #   日期          到期日期      激活码")
    for i in range(days):
        d = start + timedelta(days=i)
        code = mapping.get(_fmt(d))
        if not code:
            continue
        expiry = d + timedelta(days=SUB_DAYS)
        marker = " [今天]" if i == offset else ""
        print(f"  {i+1:<3} {_fmt(d)}  {_fmt(expiry)}  {code}{marker}")
    print("\n发码流程：顾客微信扫码支付 1 元 → 按当天日期把对应码发给顾客 → 顾客当天输入激活。")
    print("同一天有多个顾客 → 用同一天的同一个码即可。")


def interactive() -> int:
    print("═ 微信订阅激活码生成器（服务器端码池）═")
    print("每个码对应一个日期，只有当天能激活；激活后 30 天有效。")
    start_s = input(f"\n从哪天开始？(回车默认今天 {_fmt(date.today())}) > ").strip()
    start = parse_date_arg(start_s) if start_s else date.today()
    days_s = input("生成多少天？(回车默认 365 天) > ").strip()
    try:
        days = int(days_s) if days_s else 365
    except ValueError:
        days = 365
    days = max(1, min(days, 3650))
    added = generate_daily_codes(start, days)
    _print_codes(start, days, added)
    return 0


def main(argv: list[str]) -> int:
    args = [a for a in argv if a]
    if not args:
        return interactive()
    try:
        if args[0].isdigit() and len(args[0]) == 8:
            start = parse_date_arg(args[0])
            days = int(args[1]) if len(args) > 1 else 365
        elif "-" in args[0] or "/" in args[0]:
            start = parse_date_arg(args[0])
            days = int(args[1]) if len(args) > 1 else 365
        else:
            start = date.today()
            days = int(args[0])
        if days <= 0 or days > 3650:
            raise SystemExit("天数需在 1~3650 之间")
    except ValueError:
        raise SystemExit("参数需为数字/日期：python generate_code.py [YYYYMMDD|YYYY-MM-DD] [天数]")

    added = generate_daily_codes(start, days)
    _print_codes(start, days, added)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
