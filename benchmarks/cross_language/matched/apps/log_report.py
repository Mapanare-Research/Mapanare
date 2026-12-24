"""Independent reference for log_report.mn."""

from collections import Counter

seed, lines = 17, []
for number in range(60000):
    seed = (seed * 1103515245 + 12345) % 2**31
    level, user = ["info", "warn", "error", "debug"][seed // 64 % 4], f"user{seed // 512 % 97}"
    lines.append(
        {
            0: f"2026-12-24 {level} {user}",
            1: f"2026-12-24 fatal {user} 12",
            2: f"2026-12-24 {level} {user} 1x{number}",
            3: "",
        }.get(seed // 65536 % 20, f"2026-12-24 {level} {user} {seed % 5000}")
    )
totals, seen, errors = Counter(), Counter(), Counter()
for line in "".join(line + "\n" for line in lines).split("\n"):
    match line.split(" "):
        case [_, ("info" | "warn" | "error" | "debug") as level, user, amount] if amount.isdigit():
            totals[level] += int(amount)
            seen[f"{level}/{user}"] += 1
        case [_, "info" | "warn" | "error" | "debug", _, _]:
            errors["amount"] += 1
        case [_, _, _, _]:
            errors["level"] += 1
        case _:
            errors["short"] += 1
for level in sorted(totals):
    print(level, totals[level])
print(f"{len(seen)} pairs, {seen['info/user7']} for info/user7")
print(f"{errors['short']} short, {errors['level']} unknown, {errors['amount']} unreadable")
