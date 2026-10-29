"""Record local baseline provenance without printing credentials."""
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "BankBackend-API"
output = root.parent / "validation" / "baseline"


def run(arguments):
    result = subprocess.run(
        ["rtk", "proxy", *arguments], cwd=root, capture_output=True,
        text=True, encoding="utf-8", errors="replace", check=True,
    )
    return result.stdout.strip()


raw = run(["docker", "compose", "-f", "compose.baseline.yml", "ps", "--format", "json"])
services = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines() if line.strip()]
sql = """SELECT json_build_object(
    'customers', (SELECT count(*) FROM musteriler),
    'accounts', (SELECT count(*) FROM hesaplar),
    'movements', (SELECT count(*) FROM islem_hareketleri),
    'test_schemas', (SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'baseline_test_%')
);"""
database = json.loads(run([
    "docker", "compose", "-f", "compose.baseline.yml", "exec", "-T", "bank-db",
    "psql", "-U", "postgres", "-d", "bank_db", "-tAc", sql,
]))
runtime = run(["docker", "compose", "-f", "compose.baseline.yml", "exec", "-T", "bank-api", "dotnet", "--list-runtimes"])
images = {}
for image in ["postgres:15-alpine", "redis:7.4.11-alpine", "mikroservis-ml/bank-baseline:local"]:
    images[image] = json.loads(run([
        "docker", "image", "inspect", "--format", '{"id":{{json .Id}},"digests":{{json .RepoDigests}}}', image,
    ]))
data = {
    "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
    "source_commit": "1a2f10afc2b421c68d552fb05a2bd403d29e52c9",
    "hardware": {"ram_gb": 15.9, "cpu": "Intel Core i5-8300H", "cores": 4, "threads": 8, "free_disk_gb_at_start": 258.4},
    "services": [{key: item.get(key) for key in ["Service", "State", "Health", "Image", "Publishers"]} for item in services],
    "database": database,
    "container_runtimes": runtime,
    "images": images,
    "source_file_sha256": {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [root / "BankBackend/Program.cs", root / "BankBackend/Services/TransferService.cs", root / "BankBackend/Services/CacheService.cs", root / "compose.baseline.yml"]
    },
}
output.mkdir(parents=True, exist_ok=True)
(output / "environment.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"database": database, "container_runtimes": runtime, "services": data["services"]}, ensure_ascii=False))
