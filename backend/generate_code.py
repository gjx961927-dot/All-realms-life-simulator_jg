"""本地生成微信订阅激活码（管理员在站长电脑上运行，绝不部署到线上）。

码格式 YYYYMMDD-XXXXXXXXXX：生成日期 + e^(2.日期) 的前 10 位数字。
y = e^x，横坐标 x = 2.日期（2026-08-10 → 2.0260810，避免 e^2026 溢出），
纵坐标前 10 位数字为校验段；到期 = 生成日起 30 天。
后端 /api/activate 按同一算法无状态校验：不建库、不登记，生成日与函数值都在码里。

⚠️ 无防伪：e^x 是公开公式，任何人能自行算出有效码，仅适合信任型小圈子；
   要防白嫖请改用带 SECRET_KEY 的签名方案（见 git 历史里的 generate_code.py / README）。

用法：
    python generate_code.py               # 交互模式：跟着提示输入数量（最省心）
    python generate_code.py 5             # 生成 5 个（生成日 = 今天，到期 = 今天 + 30 天）
    python generate_code.py 2026-09-10    # 指定生成日期
    python generate_code.py 20260910 5    # 指定生成日期（YYYYMMDD 形式）+ 数量
    python generate_code.py --days 100    # 一次性生成未来 100 天、每天一个码（按天发码）

按天发码（推荐）：某一天生成的码只有一个，当天所有顾客用同一个码即可。想"每天发
不同的码"，就提前 `--days N` 备好未来 N 天、每天一个：今天发第 1 个，明天发第 2 个，
后天发第 3 个……每个码从各自生成日起 30 天有效。

发码流程：顾客微信扫码支付 1 元 → 站长运行本脚本按需生成码 → 私聊把码发给顾客。
"""
from __future__ import annotations

import math
import sys
from datetime import date, datetime, timedelta

SUB_DAYS = 30   # 与 backend/main.py 的 SUB_DAYS 保持一致


def code_digits(gen_date: date) -> str:
    """与 backend/main.py 的 _code_digits 保持一致（纯 e^x，无密钥）。"""
    d = gen_date.strftime("%Y%m%d")
    x = float(f"2.{d}")
    return "".join(ch for ch in f"{math.exp(x):.15f}" if ch.isdigit())[:10]


def make_code(gen_date: date) -> str:
    d = gen_date.strftime("%Y%m%d")
    return f"{d}-{code_digits(gen_date)}"


def parse_gen_date(arg: str) -> date:
    arg = arg.strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(arg, fmt).date()
        except ValueError:
            continue
    raise SystemExit(f"无法解析日期：{arg!r}（支持 YYYYMMDD、YYYY-MM-DD、YYYY/M/D）")


def _print_codes(gen_date: date, count: int) -> None:
    codes = [make_code(gen_date) for _ in range(count)]
    expiry = gen_date + timedelta(days=SUB_DAYS)
    print(f"\n生成日期：{gen_date.strftime('%Y-%m-%d')}，到期：{expiry.strftime('%Y-%m-%d')}（当天 23:59 前有效）")
    print("激活码：")
    for c in codes:
        print("  " + c)
    print("\n[!] 本方案无防伪：e^x 是公开公式，任何人都能自行算出有效码，仅适合信任型小圈子。")
    print("    要防白嫖请改用带 SECRET_KEY 的签名方案（README / git 历史里有说明）。")
    print("\n发给顾客后提醒：付款后把码输入游戏内「订阅 / 激活码」，任意设备输入同一码即可。")


def _print_daily_codes(start: date, days: int) -> None:
    """一次性生成接下来 N 天、每天一个码：按天发放，每个码从自己生成日起 30 天有效。"""
    print(f"\n═ 接下来 {days} 天，每天一个激活码（按天发放）═")
    print("今天发第 1 行，明天发第 2 行……每个码从各自生成日起 30 天有效；")
    print("同一天有多个顾客 → 用同一行那个码即可。")
    print("\n  #   生成日期      到期日期      激活码")
    for i in range(days):
        d = start + timedelta(days=i)
        code = make_code(d)
        expiry = d + timedelta(days=SUB_DAYS)
        marker = " [今天]" if i == 0 else ""
        print(f"  {i+1:<3} {d.strftime('%Y-%m-%d')}  {expiry.strftime('%Y-%m-%d')}  {code}{marker}")
    print("\n发码流程：顾客微信扫码支付 1 元 → 按当天对应的行把码发给顾客。")


def interactive() -> int:
    """无参数运行：一步步提问，输入即生成，最适合站长手动发码。"""
    print("═ 微信订阅激活码生成器（y=e^x）═")
    print("[1] 生成今天的码（发给今天付款的顾客）")
    print("[2] 批量生成：接下来 N 天，每天一个码（按天发码，提前备货）")
    mode = input("\n请选择 (回车默认 1) > ").strip()
    if mode == "2":
        days_s = input("要生成多少天？(回车默认 30 天) > ").strip()
        try:
            days = int(days_s) if days_s else 30
        except ValueError:
            days = 30
        _print_daily_codes(date.today(), max(1, min(days, 366)))
        return 0

    count_s = input("\n生成今天的码几个？(回车默认 1 个) > ").strip()
    try:
        count = int(count_s) if count_s else 1
    except ValueError:
        count = 1
    count = max(1, min(count, 50))
    _print_codes(date.today(), count)
    return 0


def main(argv: list[str]) -> int:
    args = [a for a in argv if a]
    if not args:
        return interactive()                    # 交互模式：最省心
    if args[0] == "--days":                     # 按天批量：--days 100
        try:
            days = int(args[1]) if len(args) > 1 else 30
        except ValueError:
            raise SystemExit("--days 后需跟数字，如：python generate_code.py --days 100")
        _print_daily_codes(date.today(), max(1, min(days, 366)))
        return 0
    try:
        if args[0].isdigit() and len(args[0]) == 8:
            gen = parse_gen_date(args[0])       # 第一个参数是生成日期
            count = int(args[1]) if len(args) > 1 else 1
        elif "-" in args[0] or "/" in args[0]:
            gen = parse_gen_date(args[0])       # 第一个参数是生成日期
            count = int(args[1]) if len(args) > 1 else 1
        else:
            count = int(args[0])                # 第一个参数是数量（生成日 = 今天）
            gen = date.today()
        if count <= 0 or count > 50:
            raise SystemExit("数量需在 1~50 之间")
    except ValueError:
        raise SystemExit("参数需为数字/日期：python generate_code.py [YYYYMMDD|YYYY-MM-DD] [数量]")

    _print_codes(gen, count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
