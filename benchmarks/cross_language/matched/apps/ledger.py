"""Independent reference for ledger.mn."""

balances = {account * 7: 1000 for account in range(500)}
seed, rejected = 23, 0
for _ in range(200000):
    seed = (seed * 1103515245 + 12345) % 2**31
    source = seed // 128 % 4000
    seed = (seed * 1103515245 + 12345) % 2**31
    target, amount = seed // 128 % 4000, seed % 700
    if source == target or balances.get(source, -1) < amount:
        rejected += 1
        continue
    balances[source] -= amount
    balances[target] = balances.get(target, 0) + amount
digest = 0
for account in sorted(balances):
    digest = (digest * 31 + account * balances[account]) % 1000000007
print(f"{len(balances)} accounts, {rejected} rejected")
print(sum(balances.values()), digest)
