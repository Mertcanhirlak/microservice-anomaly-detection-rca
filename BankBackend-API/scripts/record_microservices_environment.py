"""Record local provenance without exporting container environment variables or JWTs."""
import hashlib
import json
import subprocess
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

repo = Path(__file__).resolve().parents[1]
output = repo.parent / 'validation/service-split/environment.json'

def command(*args):
    return subprocess.run(['rtk', 'proxy', *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

container_ids = command('docker', 'compose', '-f', 'compose.microservices.yml', 'ps', '-q').splitlines()
containers = json.loads(command('docker', 'inspect', *container_ids))
files = command('git', 'ls-files', '--cached', '--others', '--exclude-standard').splitlines()
selected = {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in files
            if (repo / name).is_file() and (Path(name).suffix in {'.cs', '.csproj', '.sln', '.sql', '.yml', '.json', '.ps1', '.py', '.html'}
                                         or Path(name).name in {'Dockerfile', '.dockerignore'})}
images = json.loads(command('docker', 'image', 'inspect', *sorted({container['Config']['Image'] for container in containers})))
def sql(service, database, statement):
    return json.loads(command('docker', 'compose', '-f', 'compose.microservices.yml', 'exec', '-T', service,
                 'psql', '-U', 'postgres', '-d', database, '-Atc', statement))

counts = {
    'account': sql('account-db', 'bank_accounts', "SELECT json_build_object('accounts',(SELECT COUNT(*) FROM hesaplar),'movements',(SELECT COUNT(*) FROM islem_hareketleri),'receipts',(SELECT COUNT(*) FROM transfer_requests),'outbox',(SELECT COUNT(*) FROM risk_outbox),'pending_outbox',(SELECT COUNT(*) FROM risk_outbox WHERE delivered_at IS NULL),'test_schemas',(SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name LIKE 'baseline_test_%'))"),
    'customer': sql('customer-db', 'bank_customers', "SELECT json_build_object('customers',COUNT(*),'active_customers',COUNT(*) FILTER(WHERE aktif_mi)) FROM musteriler"),
    'risk': sql('risk-db', 'bank_risk', "SELECT json_build_object('alerts',(SELECT COUNT(*) FROM risk_masasi),'processed_events',(SELECT COUNT(*) FROM processed_events))"),
}
runtime_targets = {}
for container in containers:
    targets = {}
    for entry in container['Config'].get('Env', []):
        if entry.startswith('ConnectionStrings__') and 'Connection=' in entry:
            key, value = entry.split('=', 1)
            parts = dict(part.split('=', 1) for part in value.split(';') if '=' in part)
            targets[key] = {name: parts[name] for name in ['Host', 'Database', 'Username'] if name in parts}
    if targets:
        runtime_targets[container['Name']] = targets
backups = {str(path.relative_to(repo.parent)): hashlib.sha256(path.read_bytes()).hexdigest()
           for path in (repo.parent / 'validation/service-split/backups').glob('*.dump')}
trace_services = []
ownership_report = output.parent / 'service-ownership-acceptance.json'
if ownership_report.exists():
    trace_id = json.loads(ownership_report.read_text(encoding='utf-8'))['five_service_trace_id']
    if not re.fullmatch(r'[a-f0-9]{32}', trace_id):
        raise ValueError('Unexpected trace ID')
    with urlopen('http://127.0.0.1:16686/api/traces/' + trace_id, timeout=10) as response:
        trace = json.load(response)
    trace_services = sorted({process['serviceName'] for process in trace['data'][0]['processes'].values()})
    if not set(trace_services) >= {'bank-gateway','bank-transfer','bank-account','bank-customer','bank-risk'}:
        raise ValueError('Incomplete five-service trace')
    (output.parent / 'five-service-transfer-trace.json').write_text(json.dumps(trace, indent=2), encoding='utf-8')
record = {
    'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
    'source_commit': command('git', 'rev-parse', 'HEAD'),
    'source_has_local_changes': bool(command('git', 'status', '--porcelain')),
    'source_sha256': selected,
    'containers': [{'name': c['Name'], 'image_id': c['Image'], 'image_tag': c['Config']['Image'],
                    'status': c['State']['Status'], 'ports': c['NetworkSettings']['Ports']} for c in containers],
    'images': [{'id': image['Id'], 'digests': image.get('RepoDigests', []), 'tags': image.get('RepoTags', [])} for image in images],
    'image_note': 'containers.image_id records the running container reference; images records configured tag resolutions at capture time (BuildKit attestations can change manifest IDs).',
    'database_after_cleanup': counts,
    'runtime_database_targets': runtime_targets,
    'migration_backup_sha256': backups,
    'verified_trace_services': trace_services,
    'sampling': 'always-on', 'metric_export_seconds': 5, 'prometheus_scrape_seconds': 5,
    'trace_storage': 'Jaeger in-memory; selected raw traces exported as JSON',
}
output.write_text(json.dumps(record, indent=2), encoding='utf-8')
print(json.dumps({'containers': len(containers), 'source_files_hashed': len(selected), 'database': record['database_after_cleanup']}))
