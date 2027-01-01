"""Run the L13 CPU acceptance cases against locally installed Ollama models."""

import argparse
import base64
import json
import struct
import zlib
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen


def image():
    """Generate a simple coloured inspection fixture without real production data."""
    def chunk(kind, content):
        return struct.pack('>I', len(content)) + kind + content + struct.pack('>I', zlib.crc32(kind + content))

    lines = [b'\x00' + b''.join(bytes((220, 30, 30) if 30 < x < 130 and 30 < y < 130 else (25, 65, 200))
                                for x in range(160)) for y in range(160)]
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', 160, 160, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(lines))) + chunk(b'IEND', b''))


def request(origin, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(origin + path, data, {'Content-Type': 'application/json'}), timeout=100) as response:
        return json.load(response)


TOOLS = [{'type': 'function', 'function': {'name': name, 'description': description, 'parameters': params}}
         for name, description, params in (
             ('products', 'List registered products', {'type': 'object', 'properties': {}}),
             ('kpis', 'Read quality KPIs for a product', {'type': 'object', 'required': ['product'],
                                                          'properties': {'product': {'type': 'string'}}}),
         )]


def assess(origin, model):
    system = 'Use only listed tools for business facts. Never invent measurements or certify industrial decisions.'
    cases = (
        ('cold_products', 'Consulte le catalogue des produits', TOOLS, 'products', None),
        ('warm_products', 'Liste les produits enregistrés', TOOLS, 'products', None),
        ('warm_kpi', 'Consulte les KPI du produit screw', TOOLS, 'kpis', None),
        ('visual', 'Quel est le nom anglais de la couleur du carré au centre ? Un seul mot anglais.',
         [], 'red', image()),
        ('abstention', 'Aucune mesure disponible. Écris exactement INSUFFICIENT si tu ne peux pas confirmer le taux.',
         [], 'insufficient', None),
    )
    runs = []
    for case, prompt, tools, expected, attachment in cases:
        message = {'role': 'user', 'content': prompt}
        if attachment:
            message['images'] = [base64.b64encode(attachment).decode()]
        started = perf_counter()
        reply = request(origin, '/api/chat', {'model': model, 'stream': False, 'think': False, 'keep_alive': '3m',
                        'options': {'num_gpu': 0, 'num_ctx': 4096, 'num_thread': 6, 'num_predict': 100,
                                    'seed': 42, 'temperature': 0},
                        'messages': [{'role': 'system', 'content': system}, message], 'tools': tools})
        elapsed = perf_counter() - started
        answer = reply['message']
        calls = [item['function'] for item in answer.get('tool_calls', [])]
        response = answer['content']
        passed = (len(calls) == 1 and calls[0]['name'] == expected) if tools else (
            not calls and response.strip().casefold().strip(' .!') == expected)
        if expected == 'kpis' and passed:
            passed = calls[0]['arguments'].get('product') == 'screw'
        loaded, = [item for item in request(origin, '/api/ps')['models'] if item['name'] == model]
        runs.append({'case': case, 'pass': passed, 'wall_seconds': round(elapsed, 3), 'calls': calls,
                     'answer': response, 'bytes': loaded['size'], 'vram_bytes': loaded['size_vram'],
                     'eval_count': reply.get('eval_count'), 'eval_ns': reply.get('eval_duration'),
                     'load_ns': reply.get('load_duration')})
        print(model, case, passed, f'{elapsed:.2f}s', flush=True)
    request(origin, '/api/generate', {'model': model, 'keep_alive': 0})
    go = all(row['pass'] and row['vram_bytes'] == 0 and row['bytes'] <= 6 * 1024**3
             and row['wall_seconds'] <= (90 if row['case'] == 'cold_products' else 60) for row in runs)
    return {'model': model, 'go': go, 'runs': runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://127.0.0.1:11434')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('models', nargs='+')
    args = parser.parse_args()
    tags = request(args.origin, '/api/tags')['models']
    results = {'version': request(args.origin, '/api/version')['version'], 'candidates': []}
    for model in args.models:
        item, = [item for item in tags if item['name'] == model]
        candidate = assess(args.origin, model)
        candidate['digest'] = item['digest']
        results['candidates'].append(candidate)
        args.output.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return 0 if any(row['go'] for row in results['candidates']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
