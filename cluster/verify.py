"""Start the lab and run the real acceptance test. Requires Docker + psycopg."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def run(*args, timeout=900):
    print('$', *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True, timeout=timeout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--victim', choices=('roach1', 'roach2', 'roach3'), default='roach1')
    args = parser.parse_args()
    try:
        run(sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-v')
        run('docker', 'info', timeout=30)
        run(sys.executable, '-c', 'import psycopg')
        run('docker', 'compose', 'config', '-q', timeout=30)
        run('docker', 'compose', 'up', '-d')
        run('docker', 'compose', 'exec', '-T', 'haproxy', 'haproxy', '-c', '-f', '/usr/local/etc/haproxy/haproxy.cfg', timeout=30)
        run('docker', 'compose', 'ps', '-a', timeout=30)
        run(sys.executable, 'tests/failover_test.py', '--victim', args.victim)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f'ACCEPTANCE NOT PASSED: {exc}', file=sys.stderr)
        print('Check Docker, dependencies, and results/; run docker compose logs for diagnostics.', file=sys.stderr)
        return 1
    print('ACCEPTANCE PASSED: real cluster and failover checks passed.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
