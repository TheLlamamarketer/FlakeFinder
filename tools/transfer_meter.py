"""Sample counters on named physical adapters. Includes all local applications."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import psutil


def sample(path, names):
    counters = psutil.net_io_counters(pernic=True, nowrap=False)
    stats = psutil.net_if_stats()
    current = {name: [counters[name].bytes_recv, counters[name].bytes_sent]
               for name in names if name in counters}
    now = datetime.now(timezone.utc).isoformat()
    if path.exists():
        record = json.loads(path.read_text())
    else:
        record = dict(started=now, initial=current, last=current.copy(), rx=0, tx=0,
                      events=[], adapters=list(names), boot=psutil.boot_time())
    if list(names) != record['adapters']:
        raise ValueError("Keep the original adapter selection for this ledger")
    # Windows estimates boot time from wall clock and uptime; it can jitter.
    reboot = abs(record['boot'] - psutil.boot_time()) > 10
    for name, pair in current.items():
        previous = record['last'].get(name, [0, 0])
        reset = reboot or any(a < b for a, b in zip(pair, previous))
        if reset:
            record['events'].append([now, name, 'counter reset; intervening traffic unknown'])
        for key, a, b in zip(('rx', 'tx'), pair, previous):
            record[key] += a if reset else a - b
    record['last'].update(current)
    record.update(updated=now, boot=psutil.boot_time(), missing=sorted(set(names)-current.keys()),
                  other_active=[n for n, s in stats.items() if s.isup and n not in names
                                and 'loopback' not in n.lower()])
    total = record['rx'] + record['tx']
    record.update(total_bytes=total, remaining_bytes=max(0,2_000_000_000-total),
                  remaining_is_upper_bound=bool(record['events'] or record['other_active'] or record['missing']),
                  status='checkpoint' if total >= 1_800_000_000 else
                         'warn' if total >= 1_500_000_000 else 'monitoring')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(record, indent=2))
    temp.replace(path)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger', type=Path)
    parser.add_argument('adapters', nargs='+')
    parser.add_argument('--watch', action='store_true')
    args = parser.parse_args()
    while True:
        record = sample(args.ledger, args.adapters)
        if not args.watch or record['status'] != 'monitoring':
            print(record['status'], record['total_bytes'], flush=True)
        if not args.watch or record['status'] == 'checkpoint' or args.ledger.with_suffix('.stop').exists():
            break
        time.sleep(10)
